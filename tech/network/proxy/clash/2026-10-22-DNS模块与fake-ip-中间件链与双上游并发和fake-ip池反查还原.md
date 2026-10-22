---
title: DNS 模块与 fake-ip：四路 resolver 全局注入、中间件链新解、双上游并发实测、fake-ip 池递增回收与反查还原
date: 2026-10-22
category: tech/network/proxy/clash
tags: [mihomo, 源码阅读, DNS, fake-ip, DoH]
status: resolved
---

## 问题

阶段 2 的 `resolveMetadata` 和阶段 3 的 `helper.ResolveIP` 都把 DNS 查询交给了 `resolver.DefaultResolver`——但这个全局变量是什么、查询具体经过哪些代码、fake-ip 在哪一步把域名换成了 198.18.x.x、上游又有几路，都还没拆开：

1. DNS 模块由哪几块组成？`updateDNS` 往全局注入了几个 resolver / mapper？
2. 一个 DNS 请求从 11053 端口进来，到上游查询，中间经什么顺序的处理？
3. fake-ip 模式的查询**根本不走上游**吗？怎么证明？哪些域名才走上游？
4. DoH 上游自己的域名怎么解析（先有鸡还是先有蛋）？和 [ShellCrash DNS 覆写排错](../2026-10-22-ShellCrash-DNS覆写覆盖订阅DNS-节点全部超时的排查与修复.md) 里的案例是什么关系？

## 结论

**DNS 模块 = resolver（真实解析）+ enhancer（fake-ip/mapping 增强）+ service（11053 端口服务）三件套**，`updateDNS` 把它们分别注入 `resolver.DefaultResolver / DefaultHostMapper / ProxyServerHostResolver / DirectHostResolver` 四个全局变量（`hub/executor/executor.go:238-298`），tunnel 与出站层一律只认这四个全局变量，不直接持有 dns 包对象。

**入站域名查询走一条中间件链**（`dns/middleware.go:233` `newHandler`）：`withHosts`（hosts 直答）→ `withFakeIP`（fake-ip 模式：池子里拿 IP **立即返回，不查上游**）→ `withMapping`（redir-host 模式：真解析后记域名↔IP 映射）→ `withResolver`（最终到 resolver）。所以 **fake-ip 模式下普通域名一行 `[DNS]` debug 都没有**——因为压根没调上游；只有 `fake-ip-filter` 命中的域名会穿透链路做真解析。

**实验五条铁证**：① dig 进来只从池子拿 IP，`[DNS]` 日志为零；② 加 `fake-ip-filter` 后看到**双上游并发**（`udp://223.5.5.5` 与 `https://dns.alidns.com:443/dns-query` 同时 resolve）+ **DoH 域名用 default-nameserver 引导**；③ 重复查询打 `[DNS] cache hit`；④ fake-ip 按 198.18.0.4→5→6 递增、同域名重复查询回收同一个 IP；⑤ curl 直连旧 fake-ip，tunnel 反查池子把 `198.18.0.4` 还原成 `example.com` 后再走规则。

## 详细分析

### 一、模块三件套与四个全局变量

`updateDNS`（executor.go:238）按配置造三样东西：

```go
r := dns.NewResolver(dns.Config{
    Main: c.NameServer, Fallback: c.Fallback, Policy: c.NameServerPolicy,
    Default: c.DefaultNameserver,          // 引导用（见下）
    ProxyServer: c.ProxyServerNameserver,   // 专管节点服务器域名
    DirectServer: c.DirectNameServer, ...
})
m := dns.NewEnhancer(dns.EnhancerConfig{ EnhancedMode: c.EnhancedMode, FakeIPPool: c.FakeIPPool, ... })
s := dns.NewService(r, m)                  // DNS 服务: listen 端口 + compose 后的 handler

resolver.DefaultResolver = r               // ① 默认（阶段 2 resolveMetadata 用）
resolver.DefaultHostMapper = m             // ② fake-ip/mapping 反查（阶段 2 preHandleMetadata 用）
resolver.ProxyServerHostResolver = r.ProxyResolver   // ③ 节点服务器域名专用
resolver.DirectHostResolver     = r.DirectResolver   // ④ DIRECT 直连解析（阶段 6 出站用）
```

阶段 6 里 `dialer.WithResolver(resolver.DirectHostResolver)` 注入的就是④——**`dns: direct-nameserver` 配置项直接决定 trojan/direct 出站的解析路径**，这正是 ShellCrash 覆写排错那篇里的字段位。

### 二、中间件链：一个 DNS 请求的完整路径

`dns/middleware.go:233`：

```text
ServeDNS (server.go:34) → Service.ServeMsg → newHandler 串出的链
  ├─ useHosts            → withHosts     : hosts 直答 + CNAME 改写（改写后继续查）
  ├─ mode==FakeIP        → withFakeIP    : Skipper 命中 filter → next；否则池子 Lookup 直接回包
  ├─ mode!=Normal        → withMapping   : 真解析后写 mapping（LRU 4096，enhancer.go:188）
  └─ endpoint            → withResolver  : r.ExchangeContext(ctx, msg) → 上游
```

`withFakeIP`（middleware.go:149）的核心两行：`skipper.ShouldSkipped(host) → next`（穿透）与 `fakePool.Lookup(host) →` 伪造 A 记录、TTL=配置值、`ctx.SetType(DNSTypeFakeIP)`。**AAAA 在有 fakePool6 时也返回 fake-ip，SVCB/HTTPS 返回空**——阶段 5 的坑「fake-ip 下 IP-CIDR 不会真触发 DNS」的完整解释就是这条链。

### 三、fake-ip 池：递增分配、按需回收、默认不持久化

`component/fakeip/pool.go:43/59`：

```go
Lookup(host)   // 域名→IP：缓存命中直接回；否则 p.offset = p.offset.Next() 分配
LookBack(ip)   // IP→域名：store.GetByIP —— 阶段 2 preHandleMetadata 反查入口
Exist(ip)  IPNet() / Gateway() / Broadcast()   // IsFakeIP 判断的三个边界
```

分配语义（pool.go `get`）：offset 沿链递增到 `last` 就 `cycle=true` 回绕到 `first`——**递增 + 回收复用**。实测（重复 dig 同域名回同一 IP）：

```text
example.com   → 198.18.0.4      ← 首次查询，池子分配 4
www.baidu.com → 198.18.0.5      ← 递增
github.com    → 198.18.0.6      ← 再递增
example.com   → 198.18.0.4      ← 同域名回收同一个 IP（按 host 为键存取，不是纯计数器）
```

**池子默认不持久化，但有一个开关**（pool.go:187-194）：`profile.store-fake-ip: false`（默认）时用纯内存 store，域名↔映射随进程消失——重启后客户端手里还捏着旧 fake-ip，连接进 tunnel → `FindHostByIP/Exist` 落空 → 嗅探 → give up；不经 DNS 服务器直接拿假 IP 去 tunnel 的话，`tunnel.go:307` 直接 `fake DNS record 198.18.0.4 missing`。这是「重启后浏览器打不开旧页面」的内核级答案。而 `store-fake-ip: true` 时换成 bbolt 的 cachefileStore（`component/profile/cachefile/fakeip.go`，cache.db 的 `fakeip` bucket 双向存 host→ip / ip→host），重启经 `restoreState()` 复原——同一个「missing」在开了这个开关后就不再出现。cache.db 总共有五个 bucket：`selected`（策略组选择）/ `fakeip` / `etag` / `subscriptioninfo` / `storage`。

### 四、resolver：缓存、singleflight、双上游并发

`dns/resolver.go:148` `ExchangeContext`：

```text
① 缓存检查 getMsgFromCache → hit？
    未过期 → 直接返回并打 [DNS] cache hit       （resolver.go:171）
    过期   → 先回旧的，后台 goroutine 异步回填   （「先响应快、再更新」策略）
② miss → singleflight.Group 合并同 key 并发查询 → exchangeWithoutCache → ipExchange
③ ipExchange（resolver.go:299）：
    matchPolicy 命中？→ 只查 policy 组
    shouldOnlyQueryFallback？→ 只查 fallback
    否则 main 组并发查（多个 nameserver 同时发！），fallback 视 lazy 开关
    main 返回后过 shouldIPFallback 过滤：全是可信 IP → 不等 fallback
```

实验三段日志和这份代码逐行对上：

```text
[DNS] resolve example.com A from udp://223.5.5.5:53                        ← main 组成员①
[DNS] resolve example.com A from https://dns.alidns.com:443/dns-query      ← main 组成员②（并发）
[DNS] example.com --> [172.66.147.243 104.20.23.154] A from udp://223.5.5.5:53   ← udp 先回、采信它
```

**DoH 引导鸡生蛋**（第三行之后的重点）：

```text
[DNS] resolve dns.alidns.com A from udp://223.5.5.5:53                     ← DoH 自己的域名
[DNS] dns.alidns.com --> [223.5.5.5 223.6.6.6] A from udp://223.5.5.5:53
```

DoH 上游 `https://dns.alidns.com/dns-query` 的域名**必须先用「纯 IP 的 default-nameserver」解析出地址**才能建 TLS——这就是 `default-nameserver` 字段的存在意义。ShellCrash 排错笔记里「`default-nameserver` 若写入域名/被订阅覆写，所有 DoH 上游一起失效」的内核根因就在这一步。

**缓存命中**（第三次 dig 实测）：

```text
[DNS] cache hit example.com --> [172.66.147.243 104.20.23.154] A, expire at 2026-10-22 15:04:42
```

（过期后 TTL 置 1 继续 fetch、异步回填，即上节①的 continueFetch 分支。）

### 五、双通道实测：fake-ip 域名 vs filter 域名

配置 `/tmp/lab-dns.yaml`（fake-ip + `fake-ip-filter: [example.com]`）：

| 操作 | 返回 | 日志 |
| --- | --- | --- |
| dig example.com（未加 filter 前） | 198.18.0.4 | **零条 [DNS]** —— 压根没查上游 |
| dig example.com（加 filter 后） | 172.66.147.243 / 104.20.23.154 真实 IP | resolve 双上游并发 |
| dig www.baidu.com（不在 filter） | 198.18.0.4（fake-ip） | 零条 [DNS] |
| 再 dig example.com | 真实 IP（缓存） | `[DNS] cache hit` |
| curl -x mixed 到 198.18.0.4:80 | 200 | `[TCP] ... --> example.com:80 match Match using DIRECT`（域名被反查还原！） |

第五条是 fake-ip 从「DNS 应答」到「路由决策」的完整闭环：**客户端拿的是假 IP，tunnel 在 `preHandleMetadata` 里 `DefaultHostMapper.FindHostByIP → pool.LookBack` 还原域名，之后规则匹配用域名、直连时经 DirectHostResolver 真解析**——DNS 应答（假 IP）与连接意图（域名）分走两条通道，最后在 tunnel 反查处会合。

### 六、顺手挖出的配置坑：`rules` 行内数组被 YAML 逗号切碎

同一实验里 `rules: [ MATCH,DIRECT ]` 启动报 `Parse config error: rules[0] [MATCH] error: format invalid`。根因不在内核校验，而在 **YAML 流序列的语法本身**：流序列里逗号是元素分隔符，`[ MATCH,DIRECT ]` 被解析成**两个元素** `MATCH` 和 `DIRECT`——`rules[0]` 只剩类型、丢了 target，格式校验自然打回。但我们要的「一条规则字符串」恰恰**必须含逗号**。

两种正确写法（第二种实测 `-t` 通过）：

```yaml
rules:            # ① 块状列表：每行一项，逗号安全地躺在字符串里
  - MATCH,DIRECT

rules: [ "MATCH,DIRECT" ]   # ② 行内数组 + 引号：引号防止逗号被当分隔符
```

「内核不收行内数组」「mihomo 的 rules 拒绝 flow style」这类说法都不对，坑在 YAML 语法和「规则字符串自带逗号」这对矛盾上。这和知识库 frontmatter 解析器的取舍恰好是同一问题的两种答案：自研解析器手动拆分号所以**不认块状列表**，mihomo 吃标准 YAML 所以**裸逗号行内数组会碎**。

## 数据流小结

```text
              ①入站 DNS 查询链（dns listen 11053）
dig → UDP server → newHandler (middleware.go:233)
   ├─ withHosts     : hosts 命中？直答
   ├─ withFakeIP    : mode=fake-ip 且未命中 filter → pool.Lookup → 立即回假 IP（不查上游！）
   └─ withResolver  → ExchangeContext (resolver.go:148)
                        ├─ 缓存 hit → 直接回（过期异步回填）
                        └─ singleflight → ipExchange
                             ├─ policy 命中 → 查 policy
                             ├─ main 并发（多个 nameserver 同时查）
                             └─ shouldIPFallback 过滤 → 不合格等 fallback

       ⚠ 注意：nameserver 若是 DoH 域名，要先经 default-nameserver（纯 IP）解析出自家域名才能发起查询（见第四节鸡生蛋）

              ②代理连接链里的 fake-ip 反查
curl(拿到假 IP) → mixed 入站 → tunnel.HandleTCPConn
   → preHandleMetadata: DefaultHostMapper.FindHostByIP(198.18.0.4)
        → enhancer.fakeIPPool.Exist 命中(IsFakeIP) → pool.LookBack → "example.com"
        → Host=example.com, DstIP 清空   ← 客户端的 DNS 应答与真实连接意图分两路
   → match() 用域名匹配 → DIRECT → dial 直接拨号（带 DirectHostResolver 走真实 DNS）
```

## 参考资料

- 前置：[配置如何变成内核状态](../2026-10-22-配置如何变成内核状态-main.go到executor.ApplyConfig的启动链.md)（updateDNS 在启动链里的位置：NTP 前一环、updateNTP 依赖 DNS）、[一条 TCP 连接在 tunnel 里的生命周期](../2026-10-22-一条TCP连接在tunnel里的生命周期-插桩验证handleTCPConn九步.md)（preHandleMetadata 反查、resolveMetadata 惰性 DNS 的配合方）、[规则引擎](../2026-10-22-规则引擎从YAML字符串到Rule对象-parse拆包Match命中与no-resolve静默失效的坑.md)（IP-CIDR helper.ResolveIP 何时触发）
- 相互：[ShellCrash DNS 覆写导致节点全部超时](../2026-10-22-ShellCrash-DNS覆写覆盖订阅DNS-节点全部超时的排查与修复.md)（default-nameserver 引导机制的实战对照——为什么必须写纯 IP）、[出站与协议精读](../2026-10-22-出站与协议精读-本机双实例打通trojan全链路-direct与trojan与anytls逐层对照.md)（`dialer.WithResolver(resolver.DirectHostResolver)` 的真身）
- 源码：`hub/executor/executor.go:238-298`（四路全局注入）、`dns/middleware.go:233-248`（中间件链编排）、`dns/middleware.go:149`（withFakeIP 内含 Skipper）、`dns/resolver.go:148/171`（缓存 + singleflight）、`dns/resolver.go:299-335`（ipExchange 三路）、`component/fakeip/pool.go:43-72`（Lookup/LookBack/get 递增语义）、`dns/enhancer.go:188`（mapping LRU 4096）

## 自测题

1. fake-ip 模式下 dig 一个域名，`[DNS]` debug 日志为什么一条都没有？什么条件下才会有？
2. `default-nameserver` 与 `nameserver` 中 DoH 地址各是怎么被用的？删掉 default-nameserver 会发生什么？
3. 阶段 2 的 `preHandleMetadata` 反查走的是本篇哪个函数（IP→域名）？实测里 curl 直连 198.18.0.4 能 200、日志打 `example.com:80`，靠的就是这一步。
4. ExchangeContext 里缓存过期后的返回和未过期的返回有什么区别？「先回旧值」靠哪几行为实现？
5. `rules: [ MATCH,DIRECT ]` 为什么会失败而 `rules:\n - MATCH,DIRECT` 能过？语义上这两种 YAML 子表述其实完全不同在哪里？
