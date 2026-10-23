---
title: sing-box 阶段 9 控制面：clashapi 的 REST 与 v2rayapi 的 gRPC 统计、两种鉴权与「clash_mode 只是普通规则」、三条流式通道与 typed-nil 崩溃
date: 2026-10-23
category: tech/proxy/sing-box
tags: [sing-box, 源码阅读, 控制面, Clash API, gRPC, v2ray, 可观测性]
status: resolved
---

## 问题

阶段 8 里已经用过两条切换通道（Clash REST 的 `PUT /proxies/<组>` 和 daemon gRPC 的 `SelectOutbound`），但控制面本身还没拆开。要回答的问题是：

- `experimental.clash_api` 和 `experimental.v2ray_api` 各自提供什么？它们和 mihomo 的 `external-controller` 是同一层东西吗？
- 为什么编译时少一个 tag，配置一加载就直接退出？报错发生在哪一步？
- Clash API 的 secret 有几种带法？WebSocket 为什么能用 query 参数？不设 secret 会怎样？
- `GET /configs` 里那些 `port: 0`、`tun: null` 是什么？`PATCH /configs` 为什么只能改 `mode`？`PUT /configs` 返回 204 却什么都没做，这是 bug 吗？
- `mode` 切到 `Global` 之后，sing-box 真的会「全局走代理」吗？为什么很多配置里切模式毫无反应？
- `/connections` 的 `chains` 为什么是倒着的？`rule` 字段的 `=> route(a)` 从哪来？
- `/traffic` 为什么空闲时一直返回 `{"up":0,"down":0}`？`/memory` 第一帧为什么是 0？
- v2ray API 的统计计数器叫什么？为什么 `GetStats` 会报 `not found`？`reset` 的语义是什么？
- 为什么一个用官方生成的 gRPC 客户端调用统计接口，会得到 `unknown service experimental.v2rayapi.StatsService`？
- **配了 `v2ray_api.listen` 但没开 `stats.enabled`，第一条 TCP 连接就会让进程 panic** —— 这是怎么发生的？
- `services: [{"type":"api"}]` 和 `sing-box api` 命令又是什么，和上面两个 API 什么关系？

## 结论

- **控制面有两个互不相干的入口，都不是数据面的一部分**：
  - `experimental.clash_api`：HTTP REST + WebSocket，兼容 Clash 面板/脚本，端口字段叫 `external_controller`。
  - `experimental.v2ray_api`：gRPC，只做流量计数和系统状态，协议与 V2Ray 的 stats 服务对齐。
  - 另有一个较新的 **daemon API service**（`services: [{type: "api"}]`），gRPC/gRPC-Web over h2c，配套 `sing-box api` CLI。

- **两者都靠编译标签存在**。没有 `with_clash_api` / `with_v2ray_api` 时，配置里写了对应段会在 **`box.New` 构造期**直接失败，报错文案就是 stub 里写死的那句，`check` 也会失败。

- **clashapi 不是「有端口就能跑」**：`NewServer` 从 context 里硬取三个服务——traffic manager、urltest 历史、clash mode manager，缺任意一个都构造失败。这也是为什么 `box.New` 里要先建 traffic manager 和 mode manager。

- **鉴权只有一种头**：`Authorization: Bearer <secret>`。WebSocket 额外允许 `?token=<secret>`（浏览器 WebSocket API 不能自定义头）。**secret 为空等于完全不鉴权**。CORS 默认 `Access-Control-Allow-Origin: *`。

- **`/configs` 是「兼容壳」**：GET 返回一份快照，大部分端口字段是 0、`tun` 是 `null`；PATCH 只处理 `mode` 一个字段；PUT 直接 `204 No Content`，**不重载配置**。mihomo 的 `PUT /configs`（带 `force` 重载）在 sing-box 里没有对应实现，面板点「重载配置」会显示成功但什么都没发生。

- **`mode` 不是内置路由模式，只是规则里的一个匹配字段**。sing-box 没有「Global = 全部走代理」「Direct = 全部直连」的内置语义；只有配置里写了 `{"clash_mode": "Global", "outbound": "..."}` 这类规则，切模式才会改变路由。`mode-list` 也是从规则里扫出来的，不是固定三项。

- **切 mode 的真实副作用有三个**：清空 DNS 缓存、写回 `cache_file`、通知 `ReferenceManager` 重算「哪些出站还被规则引用」。最后一条会影响空闲出站是否被暂停。

- **`/connections` 的数据来自流量追踪器，不是连接管理器**。`chains` 在路由时构造，构造完做了 `Reverse`，所以顺序是「实际出口 → 外层组」；`rule` 是匹配到的规则的字符串加动作，`final` 兜底时就是字面量 `"final"`。

- **三条流式通道都是 1 秒一拍**：`/traffic` 返回**每秒增量**（不是累计值）、`/memory` 第一帧被刻意置 0、`/logs` 只推送订阅之后的新日志（不重放历史）。

- **v2ray 统计的计数器是懒创建的，且只统计白名单里的 tag**。命名格式 `inbound>>>tag>>>traffic>>>uplink/downlink`、`outbound>>>tag>>>...`、`user>>>name>>>...`。`reset: true` 用 `Swap(0)` 实现——返回旧值并归零。没创建过的计数器查询会得到 `<name> not found.`。

- **服务名在 `init()` 里被改写**：注册到 gRPC 的名字是 `v2ray.core.app.stats.command.StatsService`，而生成的客户端方法常量仍是 `/experimental.v2rayapi.StatsService/...`。直接用生成客户端会 `Unimplemented: unknown service`，必须按完整路径 `conn.Invoke`。

- **typed-nil 崩溃是 v1.14.3 的真实缺陷**：`stats.enabled` 为 false 时 `NewStatsService` 返回 `nil` 指针，但 `StatsService()` 把它装进 `adapter.ConnectionTracker` 接口返回，接口本身非 nil；`box.go` 的 `if v2rayServer.StatsService() != nil` 永远成立，于是把这个「空壳」注册成连接追踪器。第一条 TCP 连接进来调用 `RoutedConnection`，解引用 nil 的 `s.inbounds`，进程直接 panic。

- **占位端点很多**：`/providers/*` 返回空结构、`/script` 返回 400 not implemented、`/profile/tracing` 固定 404、`/upgrade/ui` 无外部 UI 时 404。它们存在只是为了不让面板报错。

## 详细分析

### 一、控制面在装配图里的位置

三个入口都在 `box.New` 里按需构造，并作为**内部服务**参与四阶段启动（阶段 1 讲过）：

```go
if experimentalOptions.ClashAPI != nil {
    needClashAPI = true
}
if experimentalOptions.V2RayAPI != nil && experimentalOptions.V2RayAPI.Listen != "" {
    needV2RayAPI = true
}
needAPIService := common.Any(options.Services, func(it option.Service) bool {
    return it.Type == C.TypeAPI
})
```

注意 `v2ray_api` 的条件是 **`Listen` 非空**。只写 `stats.enabled` 不写 `listen`，整个 v2ray 服务不会被创建，统计追踪器也不会挂上——配置能通过校验，但什么都不会发生。

随后：

```go
if needClashAPI || needAPIService || options.PlatformLogWriter != nil {
    trafficManager := trafficcontrol.NewManager(outboundManager)
    service.MustRegisterPtr(ctx, trafficManager)
    router.AppendTracker(trafficManager)
    internalServices = append(internalServices, trafficManager)

    clashMode := clashmode.NewManager(ctx, logFactory.NewLogger("clash-mode"),
        clashDefaultMode, clashmode.CalculateModeList(options.Options))
    service.MustRegisterPtr(ctx, clashMode)
    internalServices = append(internalServices, clashMode)
}
```

顺序很重要：clashapi 的构造函数会从 context 取这三个东西，所以它们必须先注册。`urltest.HistoryStorage` 更早就在 `box.New` 里无条件建好了。

启动阶段：

| 组件 | 启动阶段 | 动作 |
| --- | --- | --- |
| clashapi | `StartStateStarted` | 监听 `external_controller`，最多重试 3 次；日志 `clash-api: restful api listening at ...` |
| v2rayapi | `StartStatePostStart` | `net.Listen` 后 `grpcServer.Serve`；日志 `v2ray-api: grpc server started at ...` |
| api service | `StartStateStarted` | 起 HTTP/2 (h2c) 监听，内部再起 daemon gRPC |

clashapi 在 `StartStateStarted` 才监听，意味着**它启动时所有出站和路由都已经就绪**，`/proxies`、`/connections` 一上来就能返回完整数据。

### 二、编译标签：错误发生在构造期，不是加载期

`include/` 下每个可选功能都有一个 `_stub.go`，用相反的 build tag 提供同签名的构造函数：

```go
//go:build !with_clash_api
func init() {
    experimental.RegisterClashServerConstructor(func(...) (adapter.LifecycleService, error) {
        return nil, E.New(`clash api is not included in this build, rebuild with -tags with_clash_api`)
    })
}
```

所以错误链是：

```text
create clash-server: clash api is not included in this build, rebuild with -tags with_clash_api
create v2ray-server: v2ray api is not included in this build, rebuild with -tags with_v2ray_api
```

注意报错前缀是 `create ...-server`，说明它发生在 `box.New` 装配阶段，而不是 `check` 的配置解码阶段。`check` 也会走 `box.New`，所以同样失败。

这也解释了一个常见困惑：**配置文档里有的字段，手上的二进制不一定支持**。发行版默认标签集在 `release/DEFAULT_BUILD_TAGS_OTHERS`，自己编译时漏掉标签，配置就会在启动时炸，而不是被忽略。

### 三、clashapi 的三个前置依赖

`NewServer` 开头就是三段硬检查：

```go
trafficManager := service.PtrFromContext[trafficcontrol.Manager](ctx)
if trafficManager == nil {
    return nil, E.New("missing traffic manager")
}
urlTestHistory := service.PtrFromContext[urltest.HistoryStorage](ctx)
if urlTestHistory == nil {
    return nil, E.New("missing URL test history storage")
}
clashMode := service.PtrFromContext[clashmode.Manager](ctx)
if clashMode == nil {
    return nil, E.New("missing clash mode manager")
}
```

三者各管一块：

| 依赖 | 被谁用 |
| --- | --- |
| traffic manager | `/traffic`、`/connections`、`/memory` 之外的连接统计 |
| urltest 历史 | `/proxies` 里每个出站的 `history`、`/delay` 测速结果 |
| clash mode manager | `/configs` 的 `mode` / `mode-list`、`clash_mode` 规则匹配 |

这也说明控制面不是「只读配置」的旁路，它直接读运行时的共享对象：切 mode 改的是同一个 manager，关连接调的是同一个 tracker。

### 四、鉴权与 CORS

中间件 `authentication(serverSecret)` 的逻辑：

1. `secret == ""` → 全部放行。
2. 如果请求是 WebSocket 升级 **且** query 里有 `token`，只比较 query token。
3. 否则读 `Authorization`，按空格切成 `bearer` + `token`，要求 `bearer == "Bearer"` 且 `token == secret`。
4. 失败统一 `401 {"message":"Unauthorized"}`。

几个容易踩的点：

- **只认 `Bearer`**。`Authorization: <secret>`（没有 Bearer 前缀）也是 401。
- **WebSocket 的 query token 只在升级请求里生效**。普通 HTTP 请求带 `?token=` 不会通过。
- **空 secret 是彻底不鉴权**，不是「只允许本机」。如果监听在 `0.0.0.0`，等于把控制面公开。
- CORS 由 `experimental/clash_api.access_control_allow_origin` 控制，默认 `*`；`access_control_allow_private_network` 对应 Private Network Access 预检。

`/version` 固定返回 `{"meta":true,"premium":true,"version":"..."}`。面板靠 `meta`/`premium` 判断能不能用 Meta 专属接口，所以这两个字段是兼容性开关，不代表内核真是 mihomo。

### 五、路由表全景

`server.go` 注册的全部入口：

| 方法 | 路径 | 作用 |
| --- | --- | --- |
| GET | `/` | `{"hello":"clash"}`；配了 `external_ui` 且非 JSON 请求时 307 到 `/ui/` |
| GET | `/version` | 版本与 meta/premium 标志 |
| GET | `/configs` | 只读快照 |
| PATCH | `/configs` | 只改 `mode` |
| PUT | `/configs` | 204 空操作 |
| GET | `/proxies` | 全部出站（含合成的 `GLOBAL`） |
| GET | `/proxies/{name}` | 单个出站 |
| PUT | `/proxies/{name}` | 仅 `selector` 可切换 |
| GET | `/proxies/{name}/delay` | 单个出站测速 |
| GET | `/group` | 只列组 |
| GET | `/group/{name}` | 单个组 |
| GET | `/group/{name}/delay` | 组内全部成员测速 |
| GET/DELETE | `/connections`、`/connections/{id}` | 快照 / 关闭 |
| GET | `/traffic` | 每秒上下行增量，可 WebSocket |
| GET | `/logs` | 新日志流，可 WebSocket |
| GET | `/rules` | 规则列表 |
| GET | `/dns/query` | 走内部 DNS 路由器查询 |
| POST | `/cache/dns/flush` | 清 DNS 缓存 |
| POST | `/cache/fakeip/flush` | 清 fake-ip 映射（需 cache_file） |
| GET | `/memory` | 内存曲线，WebSocket 或流式 |
| GET | `/providers/proxies`、`/providers/rules` | 空占位 |
| POST/PATCH | `/script` | 400 not implemented / 204 |
| GET | `/profile/tracing` | 固定 404 |
| POST | `/upgrade/ui` | 下载外部面板；未配置 `external_ui` 时 404 |
| — | `/debug/pprof/*` | 仅日志级别为 debug 时挂载 |

### 六、`/configs`：一份快照、一个可写字段、一个空操作

GET 返回的结构体里，绝大多数字段是零值：

```json
{"port":0,"socks-port":0,"redir-port":0,"tproxy-port":0,"mixed-port":0,
 "allow-lan":false,"bind-address":"*","mode":"Rule",
 "mode-list":["Rule","Global","Direct"],"log-level":"debug",
 "ipv6":false,"tun":null}
```

这些端口字段不是从 `inbounds` 反推的，而是结构体默认值。**面板上显示的「混合端口 0」不代表入站没监听**，它只是没人填这个字段。

PATCH 只做一件事：

```go
if newConfig.Mode != "" {
    server.clashMode.SetMode(newConfig.Mode)
}
render.NoContent(w, r)
```

PUT 更直接：

```go
func updateConfigs(w http.ResponseWriter, r *http.Request) {
    render.NoContent(w, r)
}
```

所以：

- 想通过 API 改端口、改日志级别、重载配置文件——**sing-box 都不支持**。
- 很多 Clash 面板的「保存配置」走 `PUT /configs`，在 sing-box 上会得到 204，看起来成功，实际配置没变。排错时不要被这个 204 骗了，改配置只能改文件 + `SIGHUP`/重启（阶段 1）。

### 七、`clash_mode` 不是内置模式，只是一条普通规则

这是 sing-box 和 mihomo 控制面最大的语义差异。

在 mihomo 里，`mode: global` / `direct` / `rule` 是内核级开关：Global 跳过规则、Direct 全部直连。sing-box 没有这层逻辑。搜索整个 `route/`，只有两处读 mode：

```go
// route/rule/rule_item_clash_mode.go
func (r *ClashModeItem) Match(metadata *adapter.InboundContext) bool {
    if r.clashMode == nil {
        return false
    }
    return strings.EqualFold(r.clashMode.Mode(), r.mode)
}
```

和 `route/reference.go` 里用 mode 做规则引用裁剪。**没有任何「当前 mode 是 Global 就跳过规则」的分支。**

因此要让模式生效，配置里必须显式写规则：

```json
"route": {
  "rules": [
    { "clash_mode": "Direct", "outbound": "d" },
    { "clash_mode": "Global", "outbound": "b" },
    { "port": 18080, "outbound": "a" }
  ],
  "final": "sel"
}
```

`CalculateModeList` 会递归扫描 `route.rules` 和 `dns.rules` 里的 `clash_mode` 字段，去重，把自定义模式按字母序排在前面，再按 `Rule`、`Global`、`Direct` 的固定顺序追加内置名。`default_mode` 不在列表里时会被插到最前面。

几个行为细节：

- 匹配用 `EqualFold`，所以 `PATCH {"mode":"direct"}` 能命中 `Direct`，写回的是列表里的规范写法。
- 未知模式**静默忽略**：`SetMode` 找不到就 `return`，HTTP 仍然是 204。面板显示成功，实际没变。
- 设为当前已是的模式会提前返回，**不清 DNS 缓存、不写缓存文件**。
- 真正切换时依次做：更新字段 → 触发 update hook → `dnsRouter.ClearCache()` → `cacheFile.StoreMode()` → 日志 `updated mode: X`。
- 启动时 `StartStateStart` 从 `cache_file` 读回上次的 mode，只有它在当前 `mode-list` 里才采用（大小写不敏感）。旧配置里的 `clash_api.store_mode` 已废弃，统一迁到全局 `cache_file`。

`ReferenceManager` 的更新值得单独说：它按当前 mode 对规则做静态求值，判断哪些出站「还可能被引用」。没被引用的出站可以被暂停/回收。所以切 mode 不只是换个匹配结果，还可能让一组节点从「保活」变成「空闲」。

### 八、`/proxies` 与 `/group`：切换、测速与错误分支

`/proxies` 返回一个 map：

- 额外合成一个 `GLOBAL`（`type: "Fallback"`，`now` 是默认出站，`all` 是除 direct/block/dns 外的全部 tag），纯粹为了面板兼容。
- 每个出站的 `history` 只有一条（最新一次），键是 `group.RealTag(...)` 解析后的真实节点——嵌套组看到的是同一份延迟记录（阶段 8）。
- 组的附加字段是 `now`（当前选中）和 `all`（成员列表）。
- `direct`/`block`/`dns` 不进 `GLOBAL.all`，但仍作为独立条目出现。

`PUT /proxies/{name}` 的 body 是 `{"name":"成员tag"}`，且目标必须是 `*group.Selector`：

| 情况 | 状态码 | 响应 |
| --- | --- | --- |
| 成功 | 204 | 空 |
| 目标存在但不是 selector（含 urltest） | 400 | `{"message":"Must be a Selector"}` |
| 目标不存在 | 404 | `{"message":"Resource not found"}` |
| 成员不在组里 | 400 | `{"message":"Selector update error: not found"}` |

注意 **urltest 不能手动切**——它没有 `SelectOutbound`。这和 mihomo 里「urltest 组也能被 API 固定到某个节点」不一样。

`/group/{name}/delay` 有几个容易忽略的细节：

- `url` 以 `http://` 开头时会被**清空**，回落到默认测速地址。目的是避免明文 HTTP 被中间人篡改测速结果。
- `timeout` 必须能解析成整数，否则 400；整体上下文按这个超时截断，超时返回 504。
- 对 urltest 组调 `URLTest()`（组自己的批量测速）；对其他组调 `URLTestOutbounds(..., force=true)`，强制重测而不是复用新鲜历史。
- 返回 `{"成员tag": 延迟ms}`。

### 九、`/connections`：数据从哪来，`chains` 为什么反着

`/connections` 不读「连接管理器」，读的是 `trafficcontrol.Manager`。每个被路由的连接在 `RoutedConnection` 时被包一层计数器，并生成一份 `TrackerMetadata`：

```go
chain = append(chain, next)
outbound = detour.Tag()
outboundType = detour.Type()
outboundGroup, isGroup := detour.(adapter.OutboundGroup)
if !isGroup { break }
next = outboundGroup.Now()
...
Chain: common.Reverse(chain),
```

假设 `final` 指向 selector `sel`，`sel` 当前选 `b`：

```text
chain 构造顺序: ["sel", "b"]
Reverse 之后:   ["b", "sel"]
```

所以 JSON 里的 `chains` 是**从实际出口往外套**，第一个元素是最底层节点，最后一个是最外层组。这和「组 → 节点」的直觉顺序相反，写脚本解析时不要假定方向。

其他字段：

- `rule`：有匹配规则时是 `规则字符串 + " => " + 动作`，例如 `port=18080 => route(a)`；走 `final` 时 `matchedRule` 为空，直接输出 `"final"`。
- `rulePayload`：恒为空字符串，兼容字段。
- `metadata.dnsMode`：恒为 `"normal"`。
- `type`：`入站类型/入站tag`，如 `mixed/in`。
- `downloadTotal` / `uploadTotal`：所有连接（含已关闭的，累计在 `closedUploadTotal`）的总量。
- `memory`：和 `/memory` 同一个 `inuseMemory()`。

关闭语义：

- `DELETE /connections/{id}`：找不到 id 也返回 204；找到就 `Close()`，追踪器在 `Close` 时移入已关闭列表。
- `DELETE /connections`：`CloseAllConnections()` 之后还调用 `network.ResetNetwork(ctx)`，把网络管理器（默认出口、环境信息）也重置一遍。

WebSocket 模式：先发一帧完整快照，然后按 `interval` 毫秒（默认 1000，非法值 400）重复发送。

### 十、三条流式通道：都是 1 秒一拍

| 端点 | 数据 | 特殊行为 |
| --- | --- | --- |
| `/traffic` | `{"up":N,"down":N}` | 每秒**增量**：用本次累计值减上次累计值 |
| `/memory` | `{"inuse":N,"oslimit":0}` | 第一帧强制为 0，之后才给真实值 |
| `/logs` | `{"type":"info","payload":"..."}` | 只推订阅之后的新条目，不重放历史 |

`/traffic` 的增量基于 `trafficManager.Total()`（包含已关闭连接的累计量），所以某一秒内关闭的连接，其流量会算进那一秒。空闲时每帧就是 0——这不是故障。

`/memory` 的 0 首帧是给面板画图用的：注释写得很直白（`make chat.js begin with zero`），避免第一帧把坐标轴拉高。`oslimit` 目前恒为 0，只是结构占位。

`/logs` 依赖日志工厂的 Observable 能力，而 `box.New` 只在 **`needClashAPI && external_controller != ""`** 时开启 Observable。所以没有 controller 的 `clash_api` 配置不会收集日志。`level` 查询参数默认 `info`，解析失败 400；只输出不低于该级别的条目。

### 十一、DNS 与缓存：控制面直接调运行时对象

- `GET /dns/query?name=example.com&type=A`：构造 `dns.Msg`，调用 `adapter.DNSRouter.Exchange(ctx, &msg, adapter.DNSQueryOptions{})`。`type` 默认 `A`，非法类型 400；查询失败 500。返回体仿照 Clash 的 DNS 响应结构（`Status`、`Question`、`Answer` 等），`Server` 固定写 `"internal"`。
- `POST /cache/dns/flush`：`dnsRouter.ClearCache()`，恒 204。
- `POST /cache/fakeip/flush`：取 `adapter.CacheFile`，有就调 `FakeIPReset()`，没有也返回 204。`FakeIPReset()` 做的是删掉 bbolt 里的 `bucketFakeIP` / `bucketFakeIPDomain4` / `bucketFakeIPDomain6` 三个桶。**只有 `cache_file.store_fakeip: true` 时 fake-ip 的实际存储才是 cache_file**（`dns/transport/fakeip/store.go` 的 `Start()` 按这个开关二选一），所以默认的内存存储不受这个接口影响；内存存储自己也有 `FakeIPReset()`，但控制面没有暴露它。清完已有连接不受影响，新解析会重新分配。
- 切 mode 也会顺带清 DNS 缓存（见第七节）。

`/rules` 返回的 `payload` 是 `rule.String()`，`proxy` 是 `rule.Action().String()`，例如：

```json
{"type":"default","payload":"clash_mode=Direct","proxy":"route(d)"}
```

它只列 `route.rules`，不含 DNS 规则。

### 十二、v2rayapi：计数器命名、白名单与 reset

配置形状很窄：

```json
"v2ray_api": {
  "listen": "127.0.0.1:10085",
  "stats": { "enabled": true, "inbounds": ["in"], "outbounds": ["a"], "users": ["u"] }
}
```

`stats.enabled` 为 false 时 `NewStatsService` 返回 `nil`；为 true 时把三个白名单存成 set。真正决定「记不记」的是每次路由：

```go
countInbound := inbound != "" && s.inbounds[inbound]
countOutbound := outbound != "" && s.outbounds[outbound]
countUser := user != "" && s.users[user]
if !countInbound && !countOutbound && !countUser {
    return conn
}
```

白名单是**精确匹配 tag**，不是前缀也不是正则。空列表 = 不统计任何东西。

计数器名字：

```text
inbound>>>in>>>traffic>>>uplink
inbound>>>in>>>traffic>>>downlink
outbound>>>a>>>traffic>>>uplink
outbound>>>a>>>traffic>>>downlink
user>>>u>>>traffic>>>uplink
user>>>u>>>traffic>>>downlink
```

- 懒创建：第一次有匹配的连接时才 `loadOrCreateCounter`，所以 `QueryStats` 全量返回的条目数取决于「实际跑过哪些 tag」。
- 方向：`uplink` 是读自连接（客户端→远端）的字节，`downlink` 是写向连接（远端→客户端）的字节。
- UDP 走 `RoutedPacketConnection`，TUN 的 flow 走 `RoutedFlow`（阶段 10 会用到）。

RPC 语义：

| 方法 | 行为 |
| --- | --- |
| `GetStats{name}` | 计数器不存在 → `E.New(name, " not found.")`，gRPC 状态 `Unknown` |
| `GetStats{name, reset:true}` | `Swap(0)`：返回旧值并归零 |
| `QueryStats{patterns}` | 空 patterns = 全部；`regexp:false` 时子串匹配；`regexp:true` 时编译正则 |
| `QueryStats{reset:true}` | 对每个命中的计数器 `Swap(0)` |
| `GetSysStats` | uptime、goroutine 数、Go 内存统计 |

`QueryStats` 没有命中时返回空列表且 `err == nil`，和 `GetStats` 的报错行为不同——这是排查时最容易混的一点。

### 十三、服务名改写：注册名和客户端常量不一致

`experimental/v2rayapi/stats.go` 顶部：

```go
func init() {
    StatsService_ServiceDesc.ServiceName = "v2ray.core.app.stats.command.StatsService"
}
```

但生成的 `stats_grpc.pb.go` 里方法常量仍是：

```go
StatsService_QueryStats_FullMethodName = "/experimental.v2rayapi.StatsService/QueryStats"
```

`RegisterStatsServiceServer` 用的是被改写后的 `ServiceDesc`，所以服务端只认 `v2ray.core.app.stats.command.StatsService`。用生成的客户端 `client.QueryStats(...)` 会打到旧名字：

```text
rpc error: code = Unimplemented desc = unknown service experimental.v2rayapi.StatsService
```

正确的调用方式是手工拼完整路径：

```go
conn.Invoke(ctx, "/v2ray.core.app.stats.command.StatsService/QueryStats", req, &resp)
```

改写的目的是兼容按 V2Ray 标准服务名查询的客户端；代价是 Go 侧生成的 stub 自相矛盾。用 `grpcurl` 时也要写全名：

```bash
grpcurl -plaintext -d '{}' 127.0.0.1:10085 \
  v2ray.core.app.stats.command.StatsService/QueryStats
```

### 十四、typed-nil：一个接口判空骗过了所有人

这是 v1.14.3 里可以稳定复现的崩溃。触发条件只有两个：

1. 配了 `experimental.v2ray_api.listen`；
2. **没有**开 `stats.enabled`。

启动看起来完全正常（日志级别高时连 gRPC 启动日志都看不到），但第一条 TCP 连接进来就 panic：

```text
panic: runtime error: invalid memory address or nil pointer dereference
[signal SIGSEGV ...]
github.com/sagernet/sing-box/experimental/v2rayapi.(*StatsService).RoutedConnection(...)
    experimental/v2rayapi/stats.go:70 +0xb1
```

原因链：

```go
func (s *Server) StatsService() adapter.ConnectionTracker {
    return s.statsService   // *StatsService 为 nil，但装进接口后接口 != nil
}
```

```go
if v2rayServer.StatsService() != nil {          // 永远为真
    router.AppendTracker(v2rayServer.StatsService())
    internalServices = append(internalServices, v2rayServer)
    service.MustRegister[adapter.V2RayServer](ctx, v2rayServer)
}
```

Go 的接口值由「类型 + 数据指针」组成，把一个 `nil` 指针赋给接口，接口的类型部分仍非 nil，所以 `!= nil` 成立。随后 `RoutedConnection` 第一行就用 `s.inbounds[...]`，对 nil 接收者解引用，崩溃。

修复方向很直接：`StatsService()` 里显式判空后返回无类型 nil，或者 `box.go` 改成类型断言/`reflect` 检查。在修复之前，**要么开 stats，要么别写 `listen`**。

这个 bug 也解释了为什么「配了 v2ray api 但没开统计」的配置能通过 `check`：校验只看 JSON 结构，不跑连接。

### 十五、daemon API：第三种控制面

`services` 数组里的 `{"type":"api"}` 是比 clashapi 更新的一套接口：

```json
"services": [
  { "type": "api", "listen": "127.0.0.1", "listen_port": 19103,
    "secret": "apisec",
    "dashboard": { "enabled": true } }
]
```

它启动一个 HTTP 服务器，用 `h2c` 同时承载：

| Content-Type / 特征 | 分流到 |
| --- | --- |
| `application/grpc` + HTTP/2 | 原生 gRPC |
| `application/grpc-web` / `grpc-web-text` | gRPC-Web（含 base64 文本格式） |
| WebSocket + gRPC 特征 | gRPC-Web over WebSocket |
| 其他 | 面板静态文件；没配 dashboard 就 404 |

鉴权在 gRPC 拦截器里做：读 metadata 的 `authorization`，要求 `Bearer <secret>`；secret 为空则放行。服务端注册了 health 和 reflection，所以 `grpcurl` 可以直接列服务。

配套 CLI：

```bash
export BOX_API_URL=http://127.0.0.1:19103
export BOX_API_SECRET=apisec
sing-box api status
sing-box api mode
sing-box api group list
sing-box api group select sel d
sing-box api outbounds
sing-box api connection list
sing-box api logs
```

`api logs` 会**先回放环形缓冲区的历史**，再推实时日志。缓冲区默认 3000 行（`defaultAttachedLogMaxLines`），由 `logRing` 维护；回放的那一帧带 `Reset_= true`，客户端据此清空已有日志。

和 clashapi 的分工：

- clashapi 面向 Clash 生态（面板、脚本、Yacd/Metacubexd）。
- daemon API 面向 sing-box 自己的客户端/壳，能力更宽（连接、组、tailscale、openconnect 等），但生态窄。
- 两者可以同时开，它们读的是同一批运行时对象。

### 十六、占位端点与「假成功」

| 端点 | 返回 | 真实情况 |
| --- | --- | --- |
| `GET /providers/proxies` | `{"providers":{}}` | 内核没有 provider |
| `GET /providers/rules` | `{"providers":[]}` | 同上 |
| `GET /group/{name}/...` 未知 name | 404 | 正常 |
| `POST /script` | 400 `not implemented` | 脚本功能被整段注释掉 |
| `PATCH /script` | 204 | 空操作 |
| `GET /profile/tracing` | 404 | 整段被注释 |
| `POST /upgrade/ui` 未配 UI | 404 `external UI not enabled` | — |
| `PUT /configs` | 204 | 空操作 |

面板对这些端点的调用大多会「看起来成功」，所以「面板显示已重载/已更新」不能作为配置真的变了的证据。判断依据只能是 `/configs` 的 `mode`、`/proxies` 的 `now`、以及进程日志。

### 十七、与 mihomo 的对照

| 维度 | mihomo | sing-box v1.14.3 |
| --- | --- | --- |
| 入口 | `external-controller` | `experimental.clash_api.external_controller` |
| 鉴权 | `Authorization: Bearer`，WebSocket 支持 query token | 相同 |
| `/configs` GET | 返回真实端口/模式等 | 大量零值占位 |
| `/configs` PATCH | 热改多项配置并重载 | 只改 `mode` |
| `/configs` PUT | 重载配置文件（`force` 语义） | 204 空操作 |
| `mode` 语义 | 内置 Global/Direct/Rule | 只是 `clash_mode` 规则匹配，无内置语义 |
| `mode-list` | 固定三项 | 从规则扫描，可能只有 `Rule` |
| `/proxies` PUT | 组可切换（含部分自动组） | 仅 `selector` |
| provider | `proxy-providers` 真实现 | 空占位 |
| `/connections` chains | 组→节点方向 | 反向：出口→外层组 |
| v2ray stats | 无 | 有，gRPC 计数 |

最需要记住的一条：**mihomo 的控制面能改运行时配置，sing-box 的 clashapi 只能改 mode 和选组**。把 mihomo 的使用习惯直接搬过来，会得到一串「204 但没生效」。

### 十八、排错表

| 现象 | 原因 | 定位 |
| --- | --- | --- |
| 启动报 `clash api is not included in this build` | 编译缺 `with_clash_api` | `include/clashapi_stub.go` |
| 启动报 `v2ray api is not included...` | 编译缺 `with_v2ray_api` | `include/v2rayapi_stub.go` |
| 面板连不上，curl 也 401 | secret 不匹配或没带 `Bearer` | `authentication()` |
| 面板能连但 WebSocket 401 | 用了 `?token=` 却不是升级请求，或 token 错 | 同上 |
| 切 mode 没反应 | 配置里没有对应 `clash_mode` 规则 | `CalculateModeList`、`/configs` 的 `mode-list` |
| `PATCH /configs` 返回 204 但 mode 没变 | 模式不在 `mode-list`，被静默忽略 | 同上 |
| `PUT /configs` 返回 204 但配置没重载 | 设计如此，空操作 | `updateConfigs` |
| `/proxies/<urltest>` PUT 400 | 只有 selector 可手动切 | `updateProxy` |
| `/connections` 的 chains 顺序看不懂 | 构造后做了 `Reverse` | `trafficcontrol.newTrackerMetadata` |
| `/traffic` 一直 0 | 真的没流量，或统计的是每秒增量 | `traffic()` |
| `/logs` 没有历史 | 只推订阅后的新条目 | `getLogs` |
| `/memory` 第一帧 0 | 刻意为之 | `memory()` |
| `GetStats` 报 `not found.` | 计数器没被创建：tag 不在白名单或还没流量 | `RoutedConnection` |
| 统计接口 `unknown service` | 用了生成客户端的旧服务名 | 手工 `conn.Invoke` 全名 |
| 配了 v2ray listen 但没开 stats，连一下就崩 | typed-nil 接口 | `StatsService()`、`box.go` |
| `api status` 报 `missing API service URL` | 没设 `BOX_API_URL`/`--url` | `cmd_api.go` |

## 实测记录

### 一、实验环境

二进制用 `-tags with_gvisor,with_quic,with_clash_api,with_v2ray_api` 编译；另一份**不带任何可选标签**的二进制用于验证 stub 报错。配置：

```json
{
  "log": { "level": "debug" },
  "experimental": {
    "cache_file": { "enabled": true, "path": "/tmp/sb9/cache.db" },
    "clash_api": { "external_controller": "127.0.0.1:19100", "secret": "s3cret" },
    "v2ray_api": {
      "listen": "127.0.0.1:19101",
      "stats": { "enabled": true, "inbounds": ["in"], "outbounds": ["a", "b", "d"] }
    }
  },
  "inbounds": [
    { "type": "mixed", "tag": "in", "listen": "127.0.0.1", "listen_port": 19110 }
  ],
  "outbounds": [
    { "type": "direct", "tag": "d" },
    { "type": "socks", "tag": "a", "server": "127.0.0.1", "server_port": 19081 },
    { "type": "socks", "tag": "b", "server": "127.0.0.1", "server_port": 19082 },
    { "type": "selector", "tag": "sel", "outbounds": ["a", "b"], "default": "a" },
    { "type": "urltest", "tag": "ut", "outbounds": ["a", "b"], "interval": "10s" }
  ],
  "route": {
    "rules": [
      { "clash_mode": "Direct", "outbound": "d" },
      { "clash_mode": "Global", "outbound": "b" },
      { "port": 18080, "outbound": "a" }
    ],
    "final": "sel"
  }
}
```

### 二、鉴权三态

```text
no auth:      401 {"message":"Unauthorized"}
wrong bearer: 401 {"message":"Unauthorized"}
good bearer:  200
hello:        {"hello":"clash"}
version:      {"meta":true,"premium":true,"version":"sing-box unknown"}
非 Bearer 头:  401 {"message":"Unauthorized"}
```

WebSocket 升级：

```text
?token=s3cret → 101
?token=bad    → 401
```

CORS 响应头里带 `Access-Control-Allow-Origin: *`（默认配置）。

### 三、`/configs` 与 mode

```text
GET  → {"port":0,...,"mode":"Direct","mode-list":["Rule","Global","Direct"],"log-level":"debug",...}
PATCH {"mode":"direct"}     → 204，mode 变为 Direct（大小写不敏感）
PATCH {"mode":"NoSuchMode"} → 204，mode 仍是 Direct（静默忽略）
PATCH {"mode":"RULE"}       → 204，mode 变为 Rule
PUT   {"mode":"Global"}     → 204，mode 仍是 Rule（空操作）
```

持久化：

```text
PATCH Direct → 重启 → GET /configs → "Direct"
```

启动日志对应 `clash-mode: updated mode: X`，说明是从 `cache_file` 读回的。

### 四、mode 规则化的实际路由

同一份配置，只改 mode：

```text
Rule   → router: match[2] port=18080 => route(a)
Direct → router: match[0] clash_mode=Direct => route(d)
Global → router: match[1] clash_mode=Global => route(b)
```

`Rule` 时前两条 `clash_mode` 规则不匹配，落到第三条端口规则；`final` 只在都不匹配时兜底。这直接证明 mode 没有绕过规则的内置行为。

### 五、selector 切换与错误分支

```text
PUT /proxies/sel {"name":"b"} → 204，GET 里 now 从 a 变 b
PUT /proxies/a   {"name":"b"} → 400 {"message":"Must be a Selector"}
PUT /proxies/nosuch           → 404 {"message":"Resource not found"}
PUT /proxies/sel {"name":"nosuch"} → 400 {"message":"Selector update error: not found"}
```

组测速：

```text
GET /group/sel/delay?url=https://www.gstatic.com/generate_204&timeout=5000
→ {"a":360,"b":365}

GET /group/sel/delay?url=http://127.0.0.1:9/&timeout=5000
→ {"a":837,"b":105}     # http:// 被清空，仍然测的默认地址
```

### 六、`/connections` 与 chains

命中普通规则：

```json
"chains": ["a"],
"rule": "port=18080 => route(a)"
```

走 `final` → selector → b：

```json
"chains": ["b", "sel"],
"rule": "final"
```

关闭：

```text
DELETE /connections/<id> → 204，列表变空
DELETE /connections      → 204，列表变空
```

`downloadTotal`/`uploadTotal` 在关闭后不会回退，因为已关闭连接的计数被累计保存。

### 七、流式通道

空闲时 `/traffic`：

```json
{"up":0,"down":0}
{"up":0,"down":0}
{"up":0,"down":0}
```

边下载边读：

```json
{"up":0,"down":375}
{"up":0,"down":377}
{"up":0,"down":380}
```

`/memory` 前两帧：

```json
{"inuse":0,"oslimit":0}
{"inuse":6856704,"oslimit":0}
```

`/logs?level=info`（先订阅再制造流量）：

```json
{"type":"info","payload":"[...] inbound/mixed[in]: inbound connection from 127.0.0.1:51242"}
{"type":"info","payload":"[...] inbound/mixed[in]: inbound connection to 127.0.0.1:18080"}
{"type":"info","payload":"[...] outbound/socks[a]: outbound connection to 127.0.0.1:18080"}
```

### 八、DNS、缓存与占位端点

```text
GET /dns/query?name=example.com&type=A
→ Status 0, Answer: 104.20.23.154, 172.66.147.243

GET /dns/query?name=example.com&type=NOPE
→ 400 {"message":"invalid query type"}

POST /cache/dns/flush    → 204
POST /cache/fakeip/flush → 204
GET  /providers/proxies  → 200 {"providers":{}}
GET  /providers/rules    → 200 {"providers":[]}
POST /script             → 400 {"message":"not implemented"}
GET  /profile/tracing    → 404 {"message":"Resource not found"}
```

### 九、v2ray 统计

跑过若干次经 `a` 的请求后：

```text
QueryStats all: <nil>
  inbound>>>in>>>traffic>>>uplink = 249
  inbound>>>in>>>traffic>>>downlink = 1379
  outbound>>>a>>>traffic>>>uplink = 249
  outbound>>>a>>>traffic>>>downlink = 1379

GetStats(reset) inbound>>>in>>>traffic>>>uplink: <nil> 249
QueryStats(regexp, reset) outbound downlink:
  outbound>>>a>>>traffic>>>downlink = 1379
QueryStats unknown pattern: <nil> 0
GetStats unknown: rpc error: code = Unknown desc = nosuch not found.
GetSysStats: <nil> uptime= 169 goroutines= 19 alloc= 3757184
stub full method name: /experimental.v2rayapi.StatsService/QueryStats
  -> rpc error: code = Unimplemented desc = unknown service experimental.v2rayapi.StatsService
```

注意 `b`、`d` 虽然在白名单里，但没有流量经过，所以 `/QueryStats` 里根本没有它们的计数器——懒创建的直接证据。

### 十、typed-nil 崩溃

`{"v2ray_api":{"listen":"127.0.0.1:19102"}}`（无 `stats`），启动无异常；第一次经代理的请求：

```text
curl_exit=52
panic: runtime error: invalid memory address or nil pointer dereference
[signal SIGSEGV: segmentation violation code=0x1 addr=0x18 pc=0x1558771]

goroutine 51 [running]:
github.com/sagernet/sing-box/experimental/v2rayapi.(*StatsService).RoutedConnection(...)
    experimental/v2rayapi/stats.go:70 +0xb1
github.com/sagernet/sing-box/route.(*Router).routeConnection(...)
    route/route.go:171 +0xf9d
...
```

进程退出，监听端口消失。`stats.go:70` 正是 `s.inbounds[inbound]` 那一行。

### 十一、无标签编译的启动报错

不带任何可选标签的二进制：

```text
$ sing-box check -c noclash.json
FATAL create clash-server: clash api is not included in this build, rebuild with -tags with_clash_api

$ sing-box check -c noapi.json
FATAL create v2ray-server: v2ray api is not included in this build, rebuild with -tags with_v2ray_api
```

`check` 也走 `box.New`，所以和 `run` 一样失败。

### 十二、daemon API

```text
$ sing-box api status
State:        started
Uptime:       9m22s
Memory:       48 MB
Goroutines:   25
Connections:  0 in / 1 out
Uplink:       0 B/s (316 B total)
Downlink:     0 B/s (448 B total)

$ sing-box api mode
Rule

$ sing-box api group list
sel    selector    a

$ sing-box api group select sel d
$ sing-box api group show sel
Tag:       sel
Type:      selector
Selected:  d

$ BOX_API_SECRET=bad sing-box api status
FATAL Unauthenticated: invalid authorization
```

`api logs` 会先打印缓冲区里的历史（包括启动时的 `tcp server started at ...` 和 `sing-box started`），然后继续推新行。

## 自测题

1. 配置里写了 `"v2ray_api": {"stats": {"enabled": true}}` 但没有 `listen`，统计会生效吗？为什么？
2. `PATCH /configs {"mode":"Global"}` 返回 204，但路由完全没变。列出至少两种可能原因，以及各自怎么确认。
3. `/connections` 里某条连接的 `chains` 是 `["b","sel"]`。这条连接实际从哪个出站发出？如果外面还套了一层 selector，数组会变成什么样？
4. 为什么 `GetStats` 查询一个白名单里存在、但从未有流量的 tag 会报 `not found.`，而 `QueryStats` 用同样的名字却返回空列表且不报错？
5. 配了 `v2ray_api.listen` 但没开 `stats.enabled`，为什么 `box.go` 里 `v2rayServer.StatsService() != nil` 会成立？这个值在 Go 里到底是什么？

## 参考资料

- sing-box 官方文档：Experimental / Clash API <https://sing-box.sagernet.org/configuration/experimental/clash-api/>
- sing-box 官方文档：Experimental / V2Ray API <https://sing-box.sagernet.org/configuration/experimental/v2ray-api/>
- sing-box 官方文档：Service / API <https://sing-box.sagernet.org/configuration/service/api/>
- 源码：`box.go`、`experimental/clashapi/*.go`、`experimental/clashmode/{manager,mode_list}.go`、`experimental/v2rayapi/{server,stats}.go`、`common/trafficcontrol/{manager,tracker}.go`、`daemon/{server,started_service,log_ring,attached_service}.go`、`service/api/{server,web_bridge}.go`、`option/{experimental,api}.go`
- 同系列笔记：[阶段 1 启动与配置加载](2026-10-23-sing-box阶段1-启动与配置加载-JSON两段式解码与box.New装配顺序-四阶段Start与SIGHUP热重载.md)、[阶段 7 DNS](2026-10-23-sing-box阶段7-DNS-type化servers与两套规则引擎-缓存键三要素与fake-ip分配反查还原.md)、[阶段 8 组与订阅](2026-10-23-sing-box阶段8-组与订阅-selector与urltest的挑选算法-懒测速与tolerance滞回-内核没有订阅.md)
- mihomo 侧对照：[控制面 REST API：hub/route 路由、认证、PATCH 热改与 PUT 重载的 force 语义、流式 logs 与 traffic](../clash/2026-10-22-控制面REST-API-hub-route路由认证-PATCH热改与PUT重载的force语义-流式logs与traffic.md)
- 相关协议：[gRPC 是什么：HTTP/2 上跑 Protobuf 的 RPC 框架](../../network/2026-10-23-gRPC-是什么-HTTP2上的Protobuf-RPC与四种流式调用.md)
