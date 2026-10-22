---
title: 策略组与订阅 provider：版本号缓存 GetProxies、四类组挑选算法逐个实测、provider 热更新与 store-selected 持久化
date: 2026-10-22
category: tech/network/proxy/clash
tags: [mihomo, 源码阅读, 策略组, provider, REST-API]
status: resolved
---

## 问题

阶段 6 打通 trojan 全链路时，出站指针是节点本身——但真实配置里 `proxy-groups` 的 select / url-test / fallback / load-balance 四类组会在节点前再多一层「挑选」，`proxy-providers` 又是订阅的载体。要拆开的问题：

1. 组的成员从哪来？`proxies:` 和 `use:` 两种引用最终怎么统一成 provider？
2. 四类组各自的挑选算法在哪个函数、靠什么数据（延迟史？aliveness？选择项）做决定？
3. 「把整份订阅几十个节点变成组」之后，每次连接都要重新遍历一遍吗？
4. 订阅更新、手工选节点恢复——这些状态到底记在哪、何时触发？

## 结论

**一切组都是一个「带策略的 provider 汇合点」**：无论 `proxies:`（字面列表）还是 `use:`（显式 provider），构造时都归一成 `[]P.ProxyProvider`——`proxies:` 列表被包成**一个以组名命名的 CompatibleProvider**（outboundgroup/parser.go:178-184），所以 `GroupBase.GetProxies()` 统一从 providers 收成员，再用 filter / exclude-filter / exclude-type 三层正则/类型过滤做成员整备。

**挑选算法一目了然且极短**（对照实验日志全部证实）：

| 组 | 挑中的是 | 关键数据 |
| --- | --- | --- |
| select | `selected` 名字对应的成员；没选/选不中 → `proxies[0]` | 组内存变量 + cache.db |
| url-test | 延迟**最小**且 alive 的成员；`tolerance` 缓冲切换（快 50ms 内不换） | `AliveForTestUrl` / `LastDelayForTestUrl` |
| fallback | **第一个** alive 的成员；全灭 → `proxies[0]` 兜底 | 顺序敏感 + aliveness |
| load-balance | round-robin = 在 alive 成员间轮询；consistent-hashing / sticky-sessions 按键 hash | `strategyFn` 每次连接现算 |

**性能靠版本号缓存**：`GroupBase` 记住上次结果的 provider 版本号，没变就整表复用（groupbase.go:136-138）。**provider 是「URL+文件缓存+定时器」三件套**（`resource.Fetcher`：本地文件优先 → 缓存过期表 → 定期/手工拉取且 hash 不变则只 touch 不重解析），热更新走 REST API `PUT /providers/proxies/<name>`。**选择持久化**靠 cache.db 的 `selected` bucket（`store-selected: true` 时 API 的每次 `Set` 写盘、重启 `patchSelectGroup` 恢复）——实测重启后上轮选的节点原样回来。

## 详细分析

### 一、成员从哪来：proxies 与 use 归一为 providers

`outboundgroup/parser.go:132-184` 的关键三步：

```text
use: [sub1, sub2]      → getProviders(providersMap)   —— 显式 provider（HTTP/File/Inline 三种车辆）
proxies: [a, b, GLOBAL]→ getProxies(proxyMap)          —— 字面名字（可含嵌套组名、DIRECT…）
                                                     ↓
                       pd := NewCompatibleProvider(groupName, 字面列表, hc)   ←⭐ 包成 provider！
                       providers = [pd(字面)] + PDs(显式)
```

由此会员过滤的职责也只需要在 `GroupBase.GetProxies` 一处实现（filter / exclude-filter / exclude-type 三层，多 filter 间有专门的重排序段）。实测信号的对照：

- `all` 列表 = 字面段在前、provider 段在后（`HAND all = [AUTO FB LB node-a node-dead node-c]`）；
- **relay 组已删除**（parser.go:217 报 `relay type was removed, please using dialer-proxy instead`）——旧配置迁移的唯一出路；
- select 组只能选 `proxies:`+`use:` 显式成员：写 `HAND` 只有 use 时，尝试把 `HAND` 切到嵌套组 AUTO 返回 `"Selector update error: proxy not exist"`（实测）；补上 `proxies: [AUTO, FB, LB]` 就通。

### 二、四类组的挑选源码逐个读

四类组共用同一骨架：`DialContext` → 选出成员 → 转给它 → `onDialFailed/onDialSuccess` 触发健康检查。分界点只在「怎么选出成员」：

```go
// selector.go:103
selectedProxy(touch)          // for 范围找 s.selected 相同名字；否则 proxies[0]

// urltest.go:103  fast(touch)
//   fastSingle.Do() 内：
//   selected 存在且 alive → 钉死它
//   否则扫描全部：min delay（LastDelayForTestUrl 不 alive 顶回 0xffff）
//   tolerance: 现最快 与 现任快 相差在 tolerance 内 → 不换（防抖）
//   ⭐ fastNode 记忆：singledo 10s 缓存内直接复用上次结论

// fallback.go:105  findAliveProxy
//   从头扫描：按 ordering 取第一个 alive；selected 若名存但已死 → 清空 selected 重扫
//   全灭 → proxies[0]（实测 FB now 显示第一个成员名，而非报错）

// loadbalance.go  strategy*: 四种 strategyFn，DialContext 时 Unwrap→现算
//   round-robin: 活成员序号轮转（死节点直接跳过）
//   consistentHashing: jumpHash 5 次重试找活位
//   sticky-sessions: LRU(1000, 10min) 记住「这个 key 最近去哪」；key 优先 InUser!
```

**Round-robin 实验**（HAND=LB，curl ×4）：

```text
[TCP] ... match Match using HAND[node-c]
[TCP] ... match Match using HAND[node-a]
[TCP] ... match Match using HAND[node-c]     ← 在活成员间交错轮转
[TCP] ... match Match using HAND[node-a]
```

注意轮询**只在活着时才轮**：嵌套组 AUTO/FB/LB 虽在成员表里，如果没有各自延迟史（`AliveForTestUrl=false`），一律被 strategy 跳过——`/group/AUTO/delay` 测完（给 AUTO 积了延史）后 AUTO 也成为候选位。

### 三、aliveness 从哪更新：三处 + 一个「skip 因为 lazy」

`AliveForTestUrl` 读的是每组 URL 对应的 `extra[url]` 状态（adapter/adapter.go:47，不同 testUrl 各自一份延迟史）。**更新它的路径只有三条**：

```text
① provider 定时 HealthCheck（healthcheck.go:44 process ticker）
   ⭐ lazy: true 默认——没人用就不测：
      if !hc.lazy || since(lastTouch) < interval → check() else "Skip once health check because we are lazy"
② 手工/组级 API（/proxies/X/delay、/group/X/delay → GroupBase.URLTest 并发测全部成员）
   每测一次，无论成败，defer 里 p.alive.Store(err==nil) 都会写入最新状态   （adapter/adapter.go:164）
③ 拨号失败反馈（onDialFailed）：错误含 "connection refused" 直接触发组内 healthCheck，
   否则累计 5 次（maxFailedTimes）才触发——但只对「组自身 DialContext」有效！
```

③ 的但书是本阶段最大的实测发现：**tunnel 在匹配到组时会 Unwrap 穿透到底层节点、直接拨号**——节点层次的拨号失败在 HTTP 502 / 拨号错（日志仅 `dial HAND ... error`）里看到，但没走 Fallback.DialContext，不会触发③。把服务端 instance 杀掉后 8 秒再查 `/proxies/FB now` **仍然是旧值 node-a**；同时日志里连续 `Skip once health check because we are lazy`。**延迟史不踩新鲜值，fallback 换不下线**——这就是「fallback 切换有感知延迟」的内核根因。

**正确的切下线动作（实测）**：手动触发一次组级 delay 测试,让各成员写进 aliveness：

```bash
curl -s 'http://127.0.0.1:19092/group/FB/delay?url=http…&timeout=5000'
# {"node-c":8}   ← 只返回活着的那位
# FB now = node-c  → 后续 curl: match Match using HAND[node-c]
```

恢复方向同样实测：再拉起 node-a 的服务端，provider 健康检查带着流量 touch 恢复探测（服务活后 ticker `alive: true, delay: 13 ms`），**FB 从 node-c 自动回切 node-a**——切换与恢复两个方向都拿到了日志对。

### 四、provider：Fetcher 的三级降级 + 热更新

`resource/fetcher.go:56` `Initial` 的顺序极讲道理：

```text
① 本地缓存文件存在 → 用它立即可用（订阅无网也有节点）
② 联网拉取失败 → 继续 ①（`backoff` 指数退避决定下一轮拉取间隔）
③ interval 定时 pullLoop / hash 未变（loadBuf 里 f.hash.Equal(hash)）→ 只 Chtimes 不重新 parse
   ⇒⭐ 「订阅拉了但内容没变」的场景是 O(1)，不是解析重做
```

**HTTP 车辆**额外把响应头 `subscription-userinfo` 收进 cache.db 的 `subscriptioninfo` bucket（provider.go:211-216）——面板上「剩余流量/到期时间」的来源；收到的字节写出 `vehicle.Path()` 缓存文件。

**实测热更新**（`proxies.yaml` 把 node-c 改名 node-updated 后调 API）：

```bash
curl -X PUT http://127.0.0.1:19092/providers/proxies/lab-sub   # 204
# 日志: Health Checking, proxy: node-updated …（新成员立即做一轮健康检查）
# /providers/proxies -> lab-sub: [node-a node-dead node-updated] vehicle: File
# /proxies/HAND all = [AUTO FB LB node-a node-dead node-updated]  ← 版本号+1 使组缓存失效
```

（`loadBuf → setProxies → version+1 → GroupBase.groupProxies 缓存比对版本号失效`——把链条各环节都实测到了。）

### 五、select 的记忆：cache.db 的 selected bucket 与 GroupBase 缓存对照

两组状态共用同一个 cache.db 但 bucket 不同（cachefile/cache.go:20-25）：

| bucket | 谁读谁写 | 何时见 |
| --- | --- | --- |
| `selected` | API Set 写；重启 `patchSelectGroup` 读（executor.go:449） | **重启后忠实恢复选择**（实测「上轮选 node-dead、重启后 now=node-dead」） |
| 版本缓存 | GroupBase 内存 providerVersions，非持久化 | 重载时整表复用，跨重启失效 |

任务链：`executor.ApplyConfig` → `updateProfile`（读取 `profile.store-selected`）→ `patchSelectGroup`（cache.db 的 `selected` bucket → `selector.ForceSet`）→ API 请求时写回（`hub/route/proxies.go:98` `SetSelected`）。**从 API 单笔切换到重启恢复**是我们完整走测过一遍的闭环。

### 数据流小结

```text
YAML proxy-groups ──► ParseProxyGroup (parser.go:48)
   proxies: […] ─┐
                 ├─►  providers = [CompatibleProvider(字面名组), PDs(显式订阅)] + filter/exclude 整备
   use: […] ────┘             │
                   ──► outboundgroup.Selector/URLTest/Fallback/LoadBalance（共用 GroupBase）
                              │ DialContext
                              │  ├ select : selectedProxy（选择记忆 from cachefile.selected）
                              │  ├ urltest: fast()（延迟最小+tolerance，singledo 10s 记忆）
                              │  ├ fallback: findAliveProxy（首活，全灭 proxies[0]）
                              │  └ load-balance: strategy*(roundRobin/jumpHash/sticky LRU)
                              ▼
                        成员 C.Proxy.DialContext（阶段 6 的出站层，Unwrap 早已穿透）
                          ⚠ 失败时只走 tunnel 层重试，组的 onDialFailed 拿不到信息
▲ 定时 HealthCheck（lazy: 没人 touch 就跳过）         ▲ /group/X/delay API
│                                                       │
provider lab-sub ：Fetcher(本地缓冲文件→url 拉取→hash 比较) ─ interval /⭐ PUT /providers/proxies/X
```

## 参考资料

- 前置：[mihomo 三个核心接口验证](../2026-10-22-mihomo三个核心接口读懂-Metadata与Rule和ProxyAdapter及RuleMatchHelper惰性设计.md)（Unwrap 的组穿透语义——本阶段「组拿不到拨号失败」的根源）、[出站与协议精读](../2026-10-22-出站与协议精读-本机双实例打通trojan全链路-direct与trojan与anytls逐层对照.md)（成员的真实拨号沉淀）
- 后续：阶段 9 控制面（本阶段的 API 正是 `hub/route` 的表层入口；`findProxyByName` 需要 name 在顶层 proxies map 里这个语义差也到时候看）
- 源码：`adapter/outboundgroup/{groupbase,selector,urltest,fallback,loadbalance,parser}.go`（四类组+组基座+组构造）、`adapter/provider/{provider,parser,healthcheck,override}.go`（订阅装载与健康检查）、`component/resource/{fetcher,vehicle}.go`（拉取三级降级）、`component/profile/cachefile/cache.go`（bucket 结构）、`hub/executor/executor.go:310/443-468`（updateProxies / patchSelectGroup）

## 自测题

1. `proxies: [AUTO, DIRECT]` 的组为什么要被包成 CompatibleProvider？组怎么用同一套 GetProxies 同时容纳字面成员和订阅成员？
2. 服务端杀掉一个节点后，为什么 fallback `now` 短时间内不动？手动触发哪个 API 能立刻让它切换？（两问合起来正好是「fallback 有感知延迟」的机制）
3. url-test 的 `tolerance: 50` 拦的是什么？`fastSingle` 的 10s 缓存若把 provider 版本轮换错过会怎样？
4. provider 文件路径以 `path: proxies.yaml` 相对写法时，实际相对于什么解析？越界会被谁拦下？与阶段 7 的 fake-ip pool 状态化相比，`store-selected` 存的 bucket 叫什么？
5. 本地文件里 `node-c` 改名后 API PUT 触发了什么链？（fetcher → loadBuf → hash 比对 → setProxies → version → GroupBase 缓存 → 健康检查）
