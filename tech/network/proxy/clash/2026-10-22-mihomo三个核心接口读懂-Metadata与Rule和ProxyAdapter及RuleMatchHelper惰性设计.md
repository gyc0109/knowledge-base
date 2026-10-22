---
title: mihomo 三个核心接口验证：Metadata 全字段、RuleMatchHelper 的惰性 DNS、ProxyAdapter 的 Unwrap 组解包
date: 2026-10-22
category: tech/network/proxy/clash
tags: [mihomo, 源码阅读, 接口设计, fake-ip, Go]
status: resolved
---

## 问题

阶段 2 从 tunnel 的视角看完一条连接，所有步骤都在操作三个东西：`*C.Metadata`、`C.Proxy`、`C.Rule`。它们都在 `constant/` 里定义。要回答：

1. `Metadata` 到底有哪些字段、哪些方法被全流程依赖？不同入站进来的**同一个 Metadata 实例**长什么样？
2. `Rule` 接口为什么长成 `Match(metadata, helper)` 两个参数，而不是只给 metadata？`RuleMatchHelper` 存在的意义？
3. 策略组嵌套（组套组）在接口层怎么表示？`Unwrap(t, touch)` 的语义？

## 结论

**`constant/` 是全内核的「单词表」**：tunnel、listener、adapter、rules、dns 各模块共享的类型全在这。三个接口的设计动机都指向同一件事——**把「什么时候做昂贵操作」的决定权交给规则引擎**：

- `Metadata` 是贯穿全流程的单据（28 个字段；`String()` 先域名后 IP，决定了日志、协议 payload 里看到什么）；
- `Rule.Match(metadata, helper)` 的 `helper.ResolveIP/FindProcess/CheckPassRule` 是**回调钩子**，只有规则真需要 IP 时才触发 DNS 查询——`DOMAIN` 类规则永远不查 DNS，`IP-CIDR` 类才查；
- `ProxyAdapter` 只定义「怎么拨号」（`DialContext`/`ListenPacketContext`）+「是什么」（`Name`/`Type`/`SupportUDP`），组嵌套靠 `Unwrap()` 逐层展开，tunnel 的 for 循环（阶段 2 的 `match()`）就是用它在组链里找 DIRECT/REJECT 类叶子。

**插桩实测 5 个事实**：HTTP 入站 `type=HTTP`、SOCKS5 `type=Socks5`；带域名入过 socks5h 时 `dnsMode=normal`；给 fake-ip 时 miss 报 `fake DNS record 198.18.0.4 missing` 然后靠嗅探"+"放弃；**先 dig 分配 fake-ip 再连它**则 `dnsMode=fake-ip host="example.com"`——反查命中即 Host 恢复+DstIP 清空。

## 详细分析

### 一、Metadata：一张 28 字段的「连接单据」

```go
// constant/metadata.go:190-220（字段分组整理）
type Metadata struct {
    NetWork      NetWork    // TCP / UDP / ALLNet
    Type         Type       // HTTP / SOCKS5 / REDIR / TPROXY / TUN / INNER / ... 20 种
    SrcIP, SrcPort           // 来源（谁发起的）
    DstIP, DstPort           // 目标
    InIP, InPort, InName, InUser   // 入站自身信息（哪个监听器、哪个用户）
    Host         string     // ⭐ 域名——规则引擎最关心的字段
    DNSMode      DNSMode    // normal / mapping / fake-ip / hosts，填 Host 的方式
    SniffHost    string     // 仅域名规则生效的嗅探结果（区别于真实 Host）
    // 扩展：进程识别
    Uid, Process, ProcessPath, DSCP
    // 扩展：GeoIP/ASN 缓存（Src/Dst 两个方向都有）
    SrcGeoIP, DstGeoIP, SrcIPASN, DstIPASN
    // 特殊调度
    SpecialProxy, SpecialRules, RematchName    // dns_dialer.go 和 Rematch 机制用它
    RemoteDst                                  // 远端真实目标（透明代理重定向后）
}
```

最常被引用的几个方法（都值得背下来）：

| 方法 | 行为 | 为什么重要 |
| --- | --- | --- |
| `String()` | `Host != "" ? Host : DstIP` | **日志里打的就是它**。fake-ip 反查成功后日志显示 `example.com` 而非 `198.18.0.4` 的源码出处 |
| `Valid()` | `Host != "" \|\| DstIP.IsValid()` | handleTCPConn 第一道防线（`tunnel.go:513`） |
| `Resolved()` | `DstIP.IsValid()` | helper 的 `ResolveIP` 是否该跳过 |
| `Pure()` | DNSMapping/Hosts 且有 DstIP 时返 Host="" 的副本 | 给 L3 协议（trojan）拨号防止「双解析」 |
| `SwapSrcDst()` | 交换 src/dst | 透明代理读写方向对调 |
| `SetRemoteAddress()` | `host:port` 字符串自动拆分域名 vs IP | 所有入站的统一入口 |

**`Type` 枚举里有 `INNER`**：DNS 模块、NTP 这些「内核自己发起的连接」也用同一张单据跑 tunnel（阶段 2 dns_dialer.go 的 `Type=C.INNER`），日志里 `SourceDetail()` 对这类连接显示 `mihomo` 而非 IP——面板里看到 "Inner" 类型连接就是这个来源。

### 二、Rule + RuleMatchHelper：把昂贵操作做成回调

```go
// constant/rule.go:126
type Rule interface {
    RuleType() RuleType                         // Domain / IPCIDR / GEOIP / AND / OR / NOT / MATCH ...35 种
    Match(metadata *Metadata, helper RuleMatchHelper) (bool, string)  // ⭐
    Adapter() string                            // 命中时该走哪个 proxy/组名
    Payload() string                            // 规则的参数（域名、网段、GeoSite 名…）
    ProviderNames() []string                    // 规则引用了哪些 rule-provider（parse 校验用，config.go:1121）
}

type RuleMatchHelper struct {                    // rule.go:155
    ResolveIP     func()                        // 需要目标 IP 时调用（内部发 DNS 查询）
    FindProcess   func()                        // 需要进程名时调用（读 /proc，较贵）
    CheckPassRule func(adapterName string) bool // AND/OR/NOT 子规则校验目标组是否 Pass
}
```

**为什么要 helper**：如果接口只有 metadata，每个规则实现要自己决定「发现没有 IP 就现场发 DNS 查询」——35 种规则实现各写一遍解析逻辑，还容易漏缓存。改成回调注入后：

- `DomainSuffix` 这类规则**用不到 ResolveIP**，连接进来只需字符串比对，零 DNS 开销；
- `IPCIDR` 在匹配前先 `helper.ResolveIP()`，DNS 结果还能被多个 IP 类规则共享；
- **factory（tunnel）替换 helper 实现即可改变行为**，例如测试时用假 resolver——Firebend 一时的解耦点。

`AND`/`OR`/`NOT`（logic.go 阶段 5 展开）正是复合规则的实现，`CheckPassRule` 是它们判断「目标组是不是 Pass 类型」的钩子。

### 三、ProxyAdapter / Proxy：统一拨号语义 + 组解包

```go
// constant/adapters.go:126
type ProxyAdapter interface {
    Name() string
    Type() AdapterType            // Direct / Reject / Trojan / Selector / URLTest ...33 种
    SupportUDP() bool
    DialContext(ctx, *Metadata) (Conn, error)          // TCP 拨号（返回协议隧道 Conn）
    ListenPacketContext(ctx, *Metadata) (PacketConn, error)  // UDP
    IsL3Protocol(*Metadata) bool   // 直传 IP 才可靠 —— dns_dialer 的回环规避用
    Unwrap(metadata *Metadata, touch bool) Proxy      // ⭐ 组→成员
    ProxyInfo() ProxyInfo           // 面板 JSON 序列化的辅助信息
    Close() error
}

type Proxy interface {              // adapters.go:166
    ProxyAdapter
    Adapter() ProxyAdapter          // 从 Proxy 接口往回拿具体 adapter
    AliveForTestUrl(url string) bool
    DelayHistory() []DelayHistory
    URLTest(ctx, url, expectedStatus) (uint16, error)
}
```

**`Unwrap` 是组语义的核心**：`Selector`/`URLTest` 它返回当前选中的 ProxyAdapter（`touch=true` 表示记一次选择，供面板显示），普通出站返回 nil。tunnel 的 `match()` 里的 for 循环就是「一行 Unwrap 直到找到叶子或遇见 Pass/Rematch 特殊类型」，不需要在 tunnel 里关心策略组的实现——**组、规则、tunnel 三者各退一步，接口是和平协议**。

`Chain` 类型（`adapters.go:77-97`）负责一层包装：`String()` 格式为 `组名[成员名]`，这就是面板和日志里的链路显示。新建 Conn 时 AppendToChains 一路把经过的组名记进去。

**UDP 三件套**同样在 adapters.go：`UDPPacket`（Data/WriteBack/Drop 生命周期记忆还有 LocalAddr）、`PacketAdapter`(UDPPacket+Metadata+SNAT Key)、`NatTable`/`PacketSender`（阶段 2 里 tunnel/conduit 用的接口集合）。

### 四、context/：给单据配出「协议交互」的包装

```text
context/conn.go      WrapConn：net.Conn + 隧道元数据（moonconn 的 ReadBuffer 能 peek）
context/packetconn.go
context/dns.go       DNS_QUERiestyper 等
```

细节在阶段 6 协议精读时补。目前只需要记住：**Net-level 的 `Conn`/`PacketConn` 拓展「协议报文还需要 peek 首字节给嗅探/写回」的能力**，tunnel 的握手写回（peekBytes 补写）就是靠它。

### 五、插桩实测：四种 metadata 形态

用阶段 2 的 `[LAB] step1/step2` 日志（打印 Type / DNSMode / Host / DstIP），四种连接对照：

| # | 操作 | step1 显示 | step2 显示 | 结论 |
| --- | --- | --- | --- | --- |
| A | socks5h 连 example.com（域名入站） | `type=Socks5 dnsMode=normal dst=example.com:80` | 匹配成功，_dstIP=invalid_ | 域名形态——最常见 |
| B | socks5 连 `198.18.0.4`，**未先 dig** | `dst=198.18.0.4:80` | **`fake DNS record 198.18.0.4 missing`** → 嗅探失败 → give up | fake-ip 反查 miss：连接被丢弃 |
| B′ | 先 `dig @…example.com` 得 198.18.0.4，再连它 | `dst=198.18.0.4:80` | **`dnsMode=fake-ip host="example.com" dstIP=invalid IP`**→正常匹配 | 反查命中：Host 恢复+DstIP 清空，与阶段 2 结论互证 |
| C | `curl -x http://… http://example.com`（HTTP CONNECT） | `type=HTTP` | 匹配成功 | 全流程同一张单据，只是 Type 不同 |

B 与 B′ 的一对实验是 fake-ip 的边界证明（默认 `profile.store-fake-ip: false` 时池子用纯内存 store——重启后映射清空，需重新分配；设 true 才会写 cache.db 的 `fakeip` bucket，见阶段 7 的 pool.go:187-194 分析）。

### 六、为什么这套接口值得被读完再读别处

tunnel 调 `proxy.DialContext(metadata)` 时**不知道**背后是 trojan 还是 DIRECT 还是 strategy=round-robin 的 LoadBalance；规则调 `Match(metadata, helper)` 时**不知道**内核 DNS 服务器是否可达；`listener/`（阶段 4）在把连接递进 tunnel 时也**不知道**规则是啥。三对边界各有一句接口：

```text
adapter ──DialContext/ListenPacketContext──▶ tunnel  「给我 metadata，还你流」
rules   ──Match/Adapter/Payload ──────────▶ tunnel  「该不该、去哪」
tunnel  ──Listener.HandleTCPConn ─────────▶ tunnel  「流量从这进来」
```

改任意一个实现时，其他目录都不用动。**看新协议代码也只要回答四件事：Name/Type/SupportUDP/DialContext+ListenPacketContext 的实现**——阶段 6 will verify trojan.go 与 anytls/client.go 确实短到能一眼看全。

### 数据流小结

```text
listener 填 Metadata{Host/DstIP, Type, SrcIP}
   │  (type=Socks5/HTTP/REDIR/TUN…, dnsMode=normal→fake-ip 反查后改写)
   ▼
tunnel.resolveMetadata
   ├ 对每条 rule 调 Match(metadata, helper)；需要 IP 时 helper.ResolveIP 查 DNS
   └ 命中 → proxies[Adapter()]，for Unwrap 解包过组，遇到 Pass/Rematch 特殊处理
      ▼
proxy.DialContext(ctx, metadata.Pure() 若 L3)   ← ProxyAdapter 的实现（阶段 6）
```

## 参考资料

- 前置：[一条 TCP 连接在 tunnel 里的生命周期](../2026-10-22-一条TCP连接在tunnel里的生命周期-插桩验证handleTCPConn九步.md)（本篇接口的「消费方」就是它的九步）
- 后续：阶段 4 listener/ 如何填 Metadata 的 Host（本篇 B/B′ 的 fake-ip 反查恰好是它的假想输入）；阶段 5 规则实现 Match 的套路
- 与排错案例勾连：[ShellCrash DNS 覆写排查](../2026-10-22-ShellCrash-DNS覆写覆盖订阅DNS-节点全部超时的排查与修复.md)——本篇实测的五号事实（fake-ip miss→丢包）是该案例中「fake-ip 池子损坏就整体不通」的源码佐证
- 源码：`mihomo/constant/metadata.go`（28 字段）、`constant/adapters.go`（ProxyAdapter/Proxy）、`constant/rule.go`（Rule/RuleMatchHelper）、`context/{conn,packetconn,dns}.go`

## 自测题

1. `Metadata.String()` 先看 Host 还是先看 DstIP？为什么内核日志里 fake-ip 场景总是显示域名？
2. IP-CIDR 规则在什么时机触发 DNS 查询？通过哪个钩子？
3. `Unwrap(metadata, touch)` 在 Selector 组和普通出站上分别返回什么？`touch` 参数起什么作用？
4. `metadata.Pure()` 为什么在给 L3 协议（trojan）拨号时必须用？不清空 Host 会发生什么？
5. 实测里「先 dig 198.18.0.4 分给了 example.com，重启内核后直接连 198.18.0.4 报 fake DNS record missing」——这是在默认配置下；`profile.store-fake-ip` 打开后行为如何？cache.db 里哪个 bucket 负责存映射？（答案在阶段 7）
