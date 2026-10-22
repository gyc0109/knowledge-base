---
title: 控制面 REST API：hub/route 路由全景与认证、PATCH 热改 vs PUT 重载的 force 语义、流式 logs/traffic 实测
date: 2026-10-22
category: tech/network/proxy/clash
tags: [mihomo, 源码阅读, REST-API, external-controller]
status: resolved
---

## 问题

阶段 8 的实验全程都在用 `external-controller` 的 API 驱动内核——但这些端点是怎么组成的、鉴权怎么做、面板到底在调用什么，还没系统读。本篇任务：

1. `external-controller` 起的是什么服务？路由表全景长什么样（哪些是即时响应、哪些是流）？
2. 鉴权在哪一层做？websocket 面板连不进来怎么办？
3. `PATCH /configs` 与 `PUT /configs` 都能「改配置」，语义差在哪？重载配置后**端口字段**会被重设吗（实测发现一个反直觉行为）？
4. 面板的实时流量、日志、连接列表走的什么通道？

## 结论

**控制面是一个标准 chi 路由的 HTTP 服务**（`hub/route/server.go`），可以同时起四个：HTTP（默认 `127.0.0.1:9090`）、TLS、Unix socket、Windows 命名管道。**鉴权是全局中间件**：必带 `Authorization: Bearer <secret>`（恒定时间比较防时序攻击）；唯一豁免是 `Upgrade: websocket` 的请求允许退化为 `?token=` 查询串（浏览器 WebSocket 无法设自定义头）——**非 websocket 请求带 `?token=` 一律 401**（实测）。

**`PATCH /configs` 与 `PUT /configs` 完全不是一回事**：

| | PATCH `/configs` | PUT `/configs` |
| --- | --- | --- |
| 语义 | **运行态单点热改**：JSON 各字段 `!= nil` 才生效，逐项 Set + `ReCreateXxx` | **整体重载**：按 path/payload 全新 Parse → `executor.ApplyConfig` |
| 端口字段 | 直接重建对应监听器 | **默认不动**——`updateListeners` 里 `!force` 时只重建 `listeners:` 段就提前 return；`?force=true` 才会按配置重设端口 |

实测三连：PATCH 把 mixed-port 从 17992 热改到 17993（旧监听消失、新监听出现）；不带 force 的 PUT 重载同一份「写着 17992」的 yaml，**实际监听仍是 17993**；带 `?force=true` 的 PUT 才把端口拉回 17992。

**流式端点三条**（长连接推 JSON 行）：`/logs`（log 包的订阅广播 + level 过滤）、`/traffic`（statistic 每秒 tick）、`/connections`（连接管理器快照）。面板（yacd/metacubexd）就是这些 API+WS 的纯前端，没有任何内核特权。

## 详细分析

### 一、路由全景与鉴权中间件

`server.go:105` `router()`：CORS 中间件 → 可选 `/debug` pprof（`external-controller-cors`/isDebug 配置）→ 认证组（secret 非空时挂 `authentication(secret)`）。

路由表（server.go:119-144）：

```text
GET  /              hello（{"hello":"mihomo"}）
GET  /logs          流式日志（SSE 式 chunked JSON 行，下面的四节）
GET  /traffic /memory   流式流量/内存
GET  /version       版本（实测 {"meta":true,"version":"v1.19.33"}）
Mount /configs      GET 全量 / PATCH 热改 / PUT 重载 / POST /geo 更新 geo 库
Mount /proxies      GET 列表 / GET{单} / PUT{选择} / DELETE{unfixed} / GET /delay
Mount /group        GET{组} / GET /delay（组级并发测速，阶段 8 用过）
Mount /rules        本篇阶段 5 的 RuleWrapper 统计
Mount /connections  GET 快照 / DELETE 清空
Mount /providers/proxies|rules     provider 状态 + PUT 手动更新（阶段 8）
Mount /cache /dns /storage /restart /upgrade（非 embed 模式）/ui
```

**鉴权**（server.go:336）：

```go
// websocket 特例：浏览器 WS 不能带自定义 header
if r.Header.Get("Upgrade") == "websocket" && r.URL.Query().Get("token") != "" { …token 比对… }
// 其余：Authorization: Bearer xxx
header := r.Header.Get("Authorization")
bearer, token, found := strings.Cut(header, " ")
if bearer != "Bearer" || !found || !safeEqual(token, secret) { 401 }
```

实测：无头 401；`Bearer lab-secret` 200；`?token=lab-secret` 不带 Upgrade 头 → 401（token 特例只对 websocket 放行）。

### 二、会被面板用到的 GET 家族

```bash
curl -H 'Authorization: Bearer <secret>' http://127.0.0.1:19092/configs   # 当前运行态 General
curl ... /rules      # {"rules":[{"index":0,"type":"Match","payload":"","proxy":"HAND","size":-1}]}
                       # type/payload/proxy 正是阶段 5 Rule 接口的三个方法
curl ... /connections # {"downloadTotal":0,"uploadTotal":0,"connections":null,"memory":0}
```

`GET /configs` 的数据源注意是 **`executor.GetGeneral()`**——从 `listener.GetPorts()` 拿端口而非读配置文件，所以它反映**运行态**而非 yaml。

### 三、PATCH：运行态热改的逐项 switch

`patchConfigs`（configs.go:334）是一个「字段非空才生效」的 if 链：

```go
if general.AllowLan != nil       { listener.SetAllowLan(...) }
if general.LogLevel != nil       { log.SetLevel(...) }
if general.MixedPort != nil      { listener.ReCreateMixed(*general.MixedPort, tunnel.Tunnel) }   // ↓
...九种监听器 ReCreate、mode、find-process-mode、ipv6...
```

实测（一条 PATCH 同时改两项）：

```text
PATCH {"log-level":"info","mixed-port":17993}  → 204
ss: 17992 监听消失、17993 出现（旧实例被 ReCreateXxx 的「地址变了→重建」逻辑关掉）
日志: Mixed(http+socks) proxy listening at: 127.0.0.1:17993
```

阶段 4 读过 `ReCreateMixed`（同址保留/异址重建/portIsZero 关闭）——PATCH 就是那个判定逻辑的控制面入口。

### 四、PUT：整体重载，以及 force 的真实语义

`updateConfigs`（configs.go:405）：payload 直从而 path 必须绝对路径 + `IsSafePath`（阶段 6 证书遇到的同一个 home 目录防护）→ `executor.ApplyConfig(cfg, force)`。

`executor.updateListeners`（executor.go:186）的 force 分家和本次实测：

```go
func updateListeners(general, listeners, force) {
    listener.PatchInboundListeners(listeners, tunnel.Tunnel, true)  // 只管 listeners: 段
    if !force { return }        // ← 端口类端口（mixed-port 等）的字段在这里被丢弃！
    ...
    listener.ReCreateMixed(general.MixedPort, tunnel.Tunnel)   // force 才走
}
```

实测时间线：

```text
① PATCH mixed-port=17993          → ss: 17993 ✓
② PUT 重载同一 yaml（mixed-port: 17992），无 force
   → provider 重新装载（Start initial provider lab-sub 日志在），配置解析 204
   → ss: 仍 17993；GET /configs mixed-port=17993   ← 运行态没动
③ PUT ?force=true
   → ss: 17992 回来；GET /configs mixed-port=17992
```

**读法**：端口热改有专门入口（PATCH），整体重载默认「信任当前端口、只换内核态（proxies/rules/providers）」——防止重载把面板/脚本正在用的监听端口抖掉；确要按文件重设端口得显式 `?force=true`。这解释了日常「改了配置文件的端口怎么没生效」的困惑。

### 五、流式端点：logs / traffic

`getLogs`（server.go:482）：启动一个 goroutine 把 log 包的广播订阅灌进 1024 缓冲 channel，读端按 `level` 过滤（默认 info）后打包 `{"type":"warning","payload":"..."}` 逐行输出。实测拿到的正是面板日志页的形态——`connection refused` 的 warning 一行接一行。

`/traffic` 用 `time.NewTicker(time.Second)` 每秒推 `{"up","down","upTotal","downTotal"}`（实测全 0，因为没有流量）。

**面板对照**：yacd 之类面板的「连接页=GET /connections+WS、日志页=GET /logs、设置页=GET+PATCH /configs、节点页=GET /proxies+PUT 选择」——全部本篇已逐一对应。换句话说，内核控制面没有隐藏 API。

### 数据流小结

```text
external-controller: 19092          （TLS / Unix socket / 命名管道三个变体并行可开，同一个路由）
   ▼ chi router
CORS → [secret? → authentication] （Bearer 恒时比较；WS 例外 token=）
   ├ GET  /version /configs /rules /proxies /connections  → 即时 JSON
   ├ GET  /logs /traffic /memory                          → 长连接流（订阅/秒 tick）
   ├ PATCH /configs   → 逐字段 if != nil → ReCreateXxx     （运行态热改——端口在此生效）
   ├ PUT   /configs   → Parse → executor.ApplyConfig(cfg, force)
   │                     └ updateListeners: !force 只 patch listeners: 段就 return
   ├ PUT /proxies/X   → Selector.Set + cachefile.(selected)（阶段 8）
   └ PUT /providers/proxies/X → Fetcher 热更新（阶段 8）
```

## 参考资料

- 前置：[配置如何变成内核状态](../2026-10-22-配置如何变成内核状态-main.go到executor.ApplyConfig的启动链.md)（ApplyConfig 的完整次序——PUT 重载重跑的正是它）、[入站 listener 如何把连接变成 Metadata](../2026-10-22-入站listener-如何把TCP连接变成Metadata-mixed协议探测与HTTP-SOCKS入站对照.md)（ReCreateXxx 判定逻辑）、[策略组与订阅 provider](../2026-10-22-策略组与订阅provider-四类组挑选算法实测与provider热更新-store-selected持久化.md)（消耗本篇大半端点的上游层）
- 源码：`hub/route/{server,configs,proxies,groups,provider,connections}.go`（路由与各 family 的 handler）、`hub/executor/executor.go:129`（GetGeneral 读运行态）、`hub/executor/executor.go:186`（updateListeners 的 force 分家）、`component/log` 订阅广播

## 自测题

1. 带 `?token=` 但不是 websocket 的请求为什么 401？浏览器 WebSocket 特例是谁逼出来的（翻 authentication 源码找注释）？
2. PATCH 与 PUT 都能改 mixed-port，但默认条件下两者的实际行为差在哪一步函数上？`?force=true` 打开的是什么分支？
3. `GET /configs` 返回的端口和配置文件写的端口可能在什么操作序列后不一致？数据源各是什么？
4. `/configs PUT` 的 path 为什么必须是绝对路径且过 IsSafePath（安全模型与阶段 6 的证书路径限制是同一个吗）？
5. `/logs` 默认只推哪个 level？想看到阶段 2 的 `[LAB]` debug 插桩行要带什么参数？
