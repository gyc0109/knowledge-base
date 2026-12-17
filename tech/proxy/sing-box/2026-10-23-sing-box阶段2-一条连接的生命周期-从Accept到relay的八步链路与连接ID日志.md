---
title: sing-box 阶段 2 一条连接的生命周期：从 Accept 到双向 relay 的八步链路、连接 ID 日志与规则命中实测
date: 2026-10-23
category: tech/proxy/sing-box
tags: [sing-box, 源码阅读, 连接生命周期, 日志, 路由, Go]
status: resolved
---

## 问题

阶段 1 讲清了内核怎么被装配和启动，但「一条真实的 TCP 连接进来之后发生了什么」还没展开：从 listener `Accept` 到数据双向流动，中间经过哪些函数？内核日志里 `[3133272961 0ms]` 这样的前缀是什么，为什么同一条连接的每一行都带它？

更实际的是排错：连接失败时，日志能停在不同位置——只有 `inbound connection from`、有 `inbound connection to` 没有 `outbound connection to`、或者 `router: outbound not found`。这些断点分别对应链路的哪一段？

## 结论

一条 TCP 连接在 sing-box 里走八步，每步都有可观察的日志：

| # | 步骤 | 关键函数 | 可观察日志（info 级） |
| --- | --- | --- | --- |
| 1 | 接受连接、建元数据与连接 ID | `listener.Listener.loopTCPIn` | `inbound connection from 127.0.0.1:33680` |
| 2 | 按首字节分流 SOCKS / HTTP | `mixed.Inbound.newConnection` | 无 |
| 3 | 协议层解析出目标地址 | sing 库的 `http/socks.HandleConnectionEx` | 无 |
| 4 | 回调入站，补齐 `Inbound`/`Destination` | `mixed.Inbound.newUserConnection` | `inbound connection to example.com:80` |
| 5 | 路由匹配 | `Router.routeConnection` → `matchRule` | debug：`router: match[0] domain=example.com => route(direct)` |
| 6 | 选出出站 | `outboundManager.Outbound(tag)` / `Default()` | 无（失败时 `router: outbound not found: xxx`） |
| 7 | 交给连接管理器拨号 | `ConnectionManager.NewConnection` | `outbound/direct[direct]: outbound connection to example.com:80` |
| 8 | 双向 relay 直到关闭 | `connectionCopy` × 2 | debug：`connection: connection upload finished` / `download finished` |

四个要点：

1. **连接 ID 是上下文里的一个值**：`log.ContextWithNewID` 生成 `rand.Uint32()` + `time.Now()`，塞进 `context.Context`；日志格式器发现 ctx 里有这个值，就打印 `[<id> <elapsed>]`。所有派生 context 自动继承，所以一条连接从入站到 relay 的日志能被同一个 ID 串起来，`elapsed` 是该连接建立以来的耗时。
2. **目标地址由协议层产生，不由路由产生**。HTTP CONNECT / SOCKS5 的请求行或握手报文里才有目标；`NewUpstreamHandler` 把解析结果写回 `metadata.Destination`，再交给路由。TUN 入站则不同——目标是 IP 包里的目的地址。
3. **规则匹配是顺序遍历、首个命中即停**；没有命中时用 `outbound.Default()`（即 `route.final`，为空时是兜底 direct）。命中与否在 info 级都看不出来，必须 `log.level: debug` 才有 `match[i]` 行。
4. **拨号和 relay 都在 `ConnectionManager`**：出站对象只负责「怎么建连」（`DialContext`），建好之后两个方向的拷贝由连接管理器统一做，并负责 `onClose`、握手成功上报、TLS fragment/spoof 等横切逻辑。

## 详细分析

下面的图先鸟瞰一条连接从 `Accept` 到双向 relay 的八步链路，后面各节逐个展开每一步。

```mermaid
flowchart TD
    A["① listener.Accept：建元数据与连接 ID（loopTCPIn）"] --> B["② mixed 首字节分流：Peek 1 区分 SOCKS 与 HTTP"]
    B --> C["③ 协议层解析出目标地址（sing 库 HandleConnectionEx）"]
    C --> D["④ 回调入站 newUserConnection：补齐 Inbound 与 Destination"]
    D --> E["⑤ routeConnection 进入 matchRule 路由匹配"]
    E --> F["⑥ 选出出站：Outbound(tag) 或 Default()"]
    F --> G["⑦ ConnectionManager.NewConnection 拨号"]
    G --> H["⑧ 双向 connectionCopy 直到关闭"]
```

### 一、第 1 步：listener 先建好元数据和连接 ID

`common/listener/listener_tcp.go` 的 `loopTCPIn` 就是整个链路的入口：

```go
for {
	conn, err := tcpListener.Accept()
	// … 临时错误退避重试
	metadata.InboundDetour = l.listenOptions.Detour
	metadata.Source = M.SocksaddrFromNet(conn.RemoteAddr()).Unwrap()
	metadata.OriginDestination = M.SocksaddrFromNet(conn.LocalAddr()).Unwrap()
	ctx := log.ContextWithNewID(l.ctx)
	l.logger.InfoContext(ctx, "inbound connection from ", metadata.Source)
	go l.connHandler.NewConnection(ctx, conn, metadata, nil)
}
```

三件事值得注意：

- **`metadata` 是复用的局部变量**，每轮只覆盖几个字段，所以后面各步骤必须小心不要依赖残留值（这也是为什么各处理器会先拷贝一份 `InboundContext`，见第三节）。
- **`Source` 取的是 TCP 对端地址，不是代理协议里的源地址**；SOCKS5 里客户端声明的源地址会在协议层被覆盖。
- **连接 ID 在这一刻生成**，之后无论进 DNS、规则、出站还是 relay，用的都是同一个 ctx，日志自然串起来：

```text
INFO [3133272961 0ms]  inbound/mixed[mixed-in]: inbound connection from 127.0.0.1:33680
INFO [3133272961 1ms]  inbound/mixed[mixed-in]: inbound connection to example.com:80
DEBUG[3133272961 1ms]  router: match[0] domain=example.com => route(direct)
INFO [3133272961 1ms]  outbound/direct[direct]: outbound connection to example.com:80
DEBUG[3133272961 87ms] connection: connection upload finished
DEBUG[3133272961 108ms] connection: connection download finished
```

ID 的实现在 `log/id.go`，只有 30 行；打印格式在 `log/format.go` 的 `FormatSimple`：有 ID 就打 `[id elapsed]`，`elapsed` 用 `time.Since(CreatedAt)` 现算，单位毫秒/秒/分钟自动切换。

### 二、第 2~3 步：mixed 的首字节分流与协议解析

`protocol/mixed/inbound.go` 的 `newConnection` 是「一个端口同时服务 SOCKS 和 HTTP」的实现：

```go
reader := std_bufio.NewReader(conn)
headerBytes, err := reader.Peek(1)
switch headerBytes[0] {
case socks4.Version, socks5.Version:   // 0x04 / 0x05
	return socks.HandleConnectionEx(ctx, conn, reader, h.authenticator, /* … */)
default:
	return http.HandleConnectionEx(ctx, conn, reader, h.authenticator, /* … */)
}
```

- **只 peek 一个字节，不消费**：`bufio.Reader` 把首字节留在缓冲里，后面真正的协议解析还能读到完整报文。
- SOCKS4 是 `0x04`、SOCKS5 是 `0x05`；其余一切（`GET` / `CONNECT`，首字母 `G`/`C`）都当 HTTP 处理。这就是为什么 mixed 入站同时支持 `curl -x http://` 和 `curl -x socks5://`。
- 真正的握手与目标地址解析在 sing 库（`github.com/sagernet/sing/protocol/http`、`.../socks`）里，sing-box 只提供 `UpstreamHandler` 回调。

### 三、第 4 步：metadata 怎么穿过协议层回到入站

协议层解析出目标后，通过 `adapter.NewUpstreamHandler(...)` 注册的回调把控制权交回入站。`adapter/upstream.go` 里那个 wrapper 做的是**值拷贝 + 字段覆盖**：

```go
func (w *myUpstreamHandlerWrapper) NewConnectionEx(ctx context.Context, conn net.Conn, source, destination M.Socksaddr, onClose N.CloseHandlerFunc) {
	myMetadata := w.metadata          // 拷贝一份，避免污染 listener 复用的那份
	if source.IsValid() { myMetadata.Source = source }
	if destination.IsValid() { myMetadata.Destination = destination }
	w.connectionHandler(ctx, conn, myMetadata, onClose)
}
```

回到 `mixed.newUserConnection`，补齐「我是谁」并打第二行日志：

```go
metadata.Inbound = h.Tag()
metadata.InboundType = h.Type()
h.logger.InfoContext(ctx, "inbound connection to ", metadata.Destination)
h.router.RouteConnectionEx(ctx, conn, metadata, onClose)
```

注意 `h.router` 不是裸的 `Router`，而是 `uot.NewRouter(router, logger)` 包了一层——那是 UDP over TCP 的兼容层，TCP 连接直接透传给真正的路由。

**日志断点含义**：只有 `inbound connection from` 没有 `inbound connection to`，说明连接进到了 mixed 但协议握手没完成（客户端发了空连接、TLS 握手失败、或者认证失败）。

### 四、第 5 步：`routeConnection` 的四个分支

`route/route.go` 的 `routeConnection` 在匹配规则之前先处理四种特殊情况：

| 分支 | 触发条件 | 行为 |
| --- | --- | --- |
| 入站 detour | `metadata.InboundDetour != ""` | 转交给另一个入站（`TCPInjectableInbound`），并防止环路 |
| 废弃的全局复用 | 目的地址是 `mux.Destination` / `vmess.MuxDestination` / `uot` 魔法地址 | 直接报错，提示改用 inbound 字段的 multiplex |
| TUN 里的 DNS | `InboundType == tun` 且 `Protocol == DNS` | `hijackDNSStream` 劫持 DNS 流 |
| 正常连接 | 其余 | `Network = TCP`，可能包一层 `deadline.Conn`，然后 `matchRule` |

这些分支都在日志里有迹可循：detour 会换 `Inbound` 标签，TUN DNS 劫持不会出现 `outbound connection to`，废弃地址直接报 `global multiplex is deprecated ...`。

### 五、第 5~6 步：`matchRule` 的顺序匹配与动作

下图把第五节的匹配流程画成一条分支链：按顺序遍历规则、首个命中即停，命中后按 action 取对象，全部未命中才走 `Default()`。

```mermaid
flowchart TD
    A["prepareMatchMetadata：查进程、邻居、fake-ip 反查"] --> B["按顺序遍历 rules（首个命中即停）"]
    B --> C{"currentRule.Match(metadata)?"}
    C -->|"否：看下一条"| B
    C -->|"是"| D["debug 日志：match[i] ... => action"]
    D --> E{"action 类型（这里只看 Route 与 Reject）"}
    E -->|"RuleActionReject"| R["路由阶段终止连接：connection closed rejected"]
    E -->|"RuleActionRoute"| F["记录出站 tag，routeConnection 取 Outbound(tag)"]
    F --> G{"outbound 已加载?"}
    G -->|"否"| H["报错：router: outbound not found: xxx"]
    G -->|"是"| I["进入第 7 步拨号"]
    B -->|"全部未命中"| J["取 outbound.Default()：route.final，为空时兜底 direct"]
    J --> I
```

`matchRule` 先调 `prepareMatchMetadata` 补齐匹配所需的元数据：

- 查进程信息（`process_name` / `process_path` 规则需要）；
- 查邻居表拿 MAC 与主机名（`source_mac_address` 等规则需要）；
- **fake-ip 反查**：目的地址落在 fake-ip 池里就换回域名，并把原地址存进 `OriginDestination`；
- 反向映射查域名、算 `IPVersion`。

然后顺序遍历规则，首个命中即停：

```go
for currentRuleIndex, currentRule := range r.rules {
	metadata.ResetRuleCache()
	if !currentRule.Match(metadata) { continue }
	r.logger.DebugContext(ctx, "match[", currentRuleIndex, "] ", currentRule, " => ", currentRule.Action())
	switch action := currentRule.Action().(type) {
	case *R.RuleActionSniff:      // 嗅探并回填 metadata.Domain/Protocol
	case *R.RuleActionResolve:    // 预解析域名
	case *R.RuleActionRoute:      // 记录出站 tag（真正取对象在 routeConnection）
	case *R.RuleActionBypass:     // 绕过/直连
	case *R.RuleActionReject:     // 拒绝
	case *R.RuleActionHijackDNS:  // 劫持 DNS
	}
}
```

匹配完成后 `routeConnection` 才去取对象：

```go
selectedOutbound, loaded = r.outbound.Outbound(action.Outbound)
if !loaded {
	return E.New("outbound not found: ", action.Outbound)   // ← 阶段 1 实测过的运行期错误
}
```

没有命中任何规则时：

```go
defaultOutbound := r.outbound.Default()   // route.final；为空时是 fallback 的 direct
selectedOutbound = defaultOutbound
```

**实测两种路径的日志差异**：

```text
# 命中规则（debug 级多一行 match）
[3133272961 1ms] DEBUG router: match[0] domain=example.com => route(direct)
[3133272961 1ms] INFO  outbound/direct[direct]: outbound connection to example.com:80

# 未命中、走 final（没有 match 行，直接到出站）
[1873035283 0ms] INFO  inbound/mixed[mixed-in]: inbound connection to example.net:80
[1873035283 0ms] INFO  outbound/direct[direct]: outbound connection to example.net:80
```

拒绝规则是唯一会在路由阶段就终止连接的：

```text
DEBUG router: match[0] domain=example.org => reject
DEBUG router: connection closed: rejected
DEBUG inbound/mixed[mixed-in]: connection closed: (rejected | Get "http://example.org/": EOF)
```

客户端拿到 502，连接根本没进入出站。规则语法与匹配细节是阶段 5 的内容，这里只确认它在链路中的位置。

### 六、第 7~8 步：拨号、握手上报与双向 relay

`routeConnection` 最后把控制权交给出站或连接管理器：

```go
metadata.RouteRule = selectedRule.String()
metadata.RouteOutbound = selectedOutbound.Tag()
for _, tracker := range r.trackers {          // traffic / clash-api / v2ray-api 统计
	conn = tracker.RoutedConnection(ctx, conn, metadata, selectedRule, selectedOutbound)
}
if outboundHandler, isHandler := selectedOutbound.(adapter.ConnectionHandler); isHandler {
	outboundHandler.NewConnection(ctx, conn, metadata, onClose)   // 组、特殊出站自己接管
} else {
	r.connection.NewConnection(ctx, selectedOutbound, conn, metadata, onClose)
}
```

普通出站（direct、trojan…）走 `ConnectionManager.NewConnection`（`route/conn.go`）：

1. `this.DialContext(ctx, "tcp", metadata.Destination)`——**域名在这里才触发 DNS 解析**，所以 debug 日志里 `outbound connection to` 出现在 `dns: lookup domain example.com` 之前；
2. `N.ReportConnHandshakeSuccess(conn, remoteConn)`——通知入站侧「上游已就绪」，HTTP 代理要等这一步才能回 200；
3. 按规则选项包上 TLS fragment / spoof；
4. `kickWriteHandshake` 处理「需要先写才有响应」的协议；
5. 起两个 goroutine `connectionCopy(conn→remote)` 和 `(remote→conn)`，任一方向结束就 `onClose` 并关两侧。

关闭时的日志级别也能看出正常与否：正常 EOF 是 `connection upload/download finished`（debug），异常是 `connection upload closed: <err>`（error）。

### 七、和 mihomo 的九步对照

| sing-box 步骤 | mihomo 对应 | 差异 |
| --- | --- | --- |
| listener Accept + `ContextWithNewID` | listener 接受连接、生成 uuid | mihomo 用字符串 uuid，sing-box 用 uint32 随机数 |
| mixed 首字节分流 | mixed listener 首字节探测 | 逻辑相同：`0x04/0x05` → SOCKS，否则 HTTP |
| 协议层解析目的地 | 各 listener 自己解析、填 `Metadata` | mihomo 的 `Metadata` 是结构体指针贯穿，sing-box 靠 `upstream` 回调拷贝 |
| `newUserConnection` 补 Inbound | `handleTCPConn` 入口 | sing-box 多点日志，mihomo 单点插桩 |
| `routeConnection` 特殊分支 | tunnel 里的 fake-ip 反查、DNS 劫持 | sing-box 把 fake-ip 反查放在 `prepareMatchMetadata` |
| `matchRule` 顺序匹配 | `Dispatcher.Match` 顺序匹配 | 都用「首个命中即停」，sing-box 支持逻辑嵌套规则 |
| `outboundManager.Outbound` | `proxies[proxyName]` 查找 | sing-box 组也是 outbound |
| `ConnectionManager.NewConnection` | `handleTCPConn` 里的 relay | mihomo 在 tunnel 内联，sing-box 抽成独立管理器 |
| `connectionCopy` ×2 | relay 双协程 | 语义一致 |

mihomo 那条线的九步插桩见 [`一条 TCP 连接在 tunnel 里的生命周期`](../clash/2026-10-22-一条TCP连接在tunnel里的生命周期-插桩验证handleTCPConn九步.md)，两条链路的划分几乎一一对应。

### 八、按日志定位断点

| 最后一条日志 | 卡在哪 | 常见原因 |
| --- | --- | --- |
| 什么都没有 | listener 没收到连接 | 端口没监听、防火墙、客户端连错地址 |
| `inbound connection from` | 协议握手没完成 | 客户端协议不匹配、TLS 握手失败、认证失败 |
| `inbound connection to` | 规则匹配或出站查找失败 | `outbound not found`、reject 规则、规则里 `action` 写错 |
| `outbound connection to` | 拨号失败或上游无响应 | DNS 解析失败、目标不可达、TLS 握手失败 |
| `connection upload finished` 之后没有 download | 上游提前关闭 | 服务端主动断开、超时 |

把 `log.level` 调到 `debug` 还能多拿到 `match[i]`、DNS 查询、上下行完成三类信息，这是本系列后续插桩实验的默认配置。

## 实测记录

2026-10-23，sing-box v1.14.3（`-tags with_gvisor`），Go 1.27.1 / linux amd64：

- `log.level: debug` + 一条 `domain=example.com → route(direct)` 规则，`curl -x http://127.0.0.1:17896 http://example.com` 返回 200，完整日志：
  `inbound connection from 127.0.0.1:33680`（0ms）→ `inbound connection to example.com:80`（1ms）→ `router: match[0] domain=example.com => route(direct)`（1ms）→ `outbound/direct[direct]: outbound connection to example.com:80`（1ms）→ `dns: lookup domain example.com` → `dns: lookup succeed ... 104.20.23.154 172.66.147.243 ...`（36ms）→ `connection upload finished`（87ms）→ `inbound/mixed[mixed-in]: connection closed: read http request: EOF`（87ms）→ `connection download finished`（108ms）
- 同一连接的所有行共享 ID `3133272961`，elapsed 从 0ms 递增到 108ms
- 目标不在规则内（`example.net`）：没有 `match[...]` 行，`inbound connection to` 之后直接是 `outbound connection to`，请求 200，走 `route.final`
- reject 规则命中：`match[0] domain=example.org => reject` → `router: connection closed: rejected` → 客户端 502，无出站日志
- 出站拨号前的 DNS 解析属于 direct 出站行为：先打 `outbound connection to example.com:80`，随后才出现 `dns: lookup domain`，说明拨号对象是域名而不是预解析后的 IP

## 自测题

1. 日志前缀 `[3133272961 108ms]` 里的两个值分别是什么、在哪生成？为什么连接经过 DNS、规则、出站几个模块后 ID 不变？
2. `inbound connection from` 和 `inbound connection to` 之间隔着哪几步？只出现前者说明什么？
3. mixed 入站怎么区分 SOCKS 和 HTTP？为什么 `Peek(1)` 不会破坏后续协议解析？
4. 目标域名是在哪一步、哪个函数里触发 DNS 解析的？为什么日志里 `outbound connection to` 排在 `dns: lookup` 前面？
5. 一条连接的上下行拷贝由谁负责？正常关闭和异常关闭在 debug 日志里分别长什么样？

## 参考资料

- 源码工作区与学习路线：`tech/proxy/sing-box/README.md`
- 上一阶段：[sing-box 阶段 1 启动与配置加载](2026-10-23-sing-box阶段1-启动与配置加载-JSON两段式解码与box.New装配顺序-四阶段Start与SIGHUP热重载.md)
- Clash 侧对应阶段：[一条 TCP 连接在 tunnel 里的生命周期：handleTCPConn 插桩实测](../clash/2026-10-22-一条TCP连接在tunnel里的生命周期-插桩验证handleTCPConn九步.md)
- 链路代码：`common/listener/listener_tcp.go`、`protocol/mixed/inbound.go`、`adapter/upstream.go`、`route/route.go`、`route/conn.go`、`protocol/direct/outbound.go`
- 日志实现：`log/id.go`、`log/format.go`
