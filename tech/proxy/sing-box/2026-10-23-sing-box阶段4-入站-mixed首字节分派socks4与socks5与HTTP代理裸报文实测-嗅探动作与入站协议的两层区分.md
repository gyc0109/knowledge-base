---
title: sing-box 阶段 4 入站：mixed 首字节分派、socks4/socks5 与 HTTP 代理裸报文实测、CONNECT 应答时机差异、sniff 嗅探与入站协议的两层区分
date: 2026-10-23
category: tech/proxy/sing-box
tags: [sing-box, 源码阅读, 代理协议, SOCKS5, HTTP代理, sniff]
status: resolved
---

## 问题

阶段 2、3 把一条连接从 `Accept` 到 relay 的骨架和沿途接口讲完了，但入站内部那段「把字节流翻译成目的地」的过程还是一团黑：

- `inbounds` 里一个 `type` 字段到底决定了什么？`mixed` 凭什么在同一个端口上同时接 SOCKS 和 HTTP？
- 既然 `mixed` 已经能同时处理两种协议，为什么还保留 `socks`、`http` 两个独立的 `type`？
- SOCKS5 客户端发出 `CONNECT` 后，代理什么时候回成功应答？HTTP 的 `CONNECT` 呢？
- 配置里的 `sniff` 动作和入站协议是什么关系？为什么它不是 inbound 的字段，而是 `route.rules` 里的一条规则？

## 结论

入站做三件事：**监听端口、解析协议、补全元数据**，然后交给路由器。三件事分属三个层次：

| 层次 | 负责者 | 产出 |
| --- | --- | --- |
| 监听 | `common/listener` | `net.Conn` + 初始 `Source`/`Destination` |
| 协议解析 | sing 库（`sing/protocol/socks`、`sing/protocol/http`） | 目标地址、用户名、UDP 关联 |
| 元数据与路由 | `protocol/<type>/inbound.go` | 填 `Inbound`/`InboundType`/`User`，调 `RouteConnectionEx` |

几个直接可用的结论：

- **`mixed` 只做一个字节的判断**：`Peek(1)` 拿到首字节，`0x04`/`0x05` 走 socks，其余一律按 HTTP 解析。`socks`、`http` 两个独立 type 就是省掉这一步，固定走其中一条链。
- **SOCKS 的成功应答是延迟的**：`socks5 CONNECT` 不在读完请求时回 `0x05 0x00 ...`，而是把连接包进 `LazyConn`，等出站拨号成功（`ConnHandshakeSuccess`）才写应答；拨号失败则写失败码。客户端感知到的「代理连不上」就是这一步。
- **HTTP `CONNECT` 相反，先回 200 再拨号**：代码在路由之前就写 `HTTP/1.1 200 Connection established`。目标不可达时客户端先看到 200，随后连接被关闭，而不是收到错误状态码。
- **HTTP 代理的「普通请求」形式靠内嵌 `http.Client` 完成**：绝对 URI（`GET http://host/path`）交给内部 `http.Client`，它的 `DialContext` 把每条连接用管道接到路由器；相对 URI（`GET / HTTP/1.1`）直接 `400 Bad Request`。
- **`sniff` 是第二层，不是入站协议**：入站协议解析的是「客户端和代理之间怎么说话」，`sniff` 看的是「客户端要访问的流量本身」（TLS ClientHello 的 SNI、HTTP Host、QUIC、DNS 查询……）。它是 `route.rules` 里的非终结动作，匹配后继续往下走，让后续 `domain` 规则能命中一个本来只有 IP 的目标。
- **旧的 inbound 级嗅探字段已被移除**：`sniff` / `sniff_override_destination` / `sniff_timeout` 写在 inbound 里，从 1.13.0 起直接报错并指向迁移文档。

## 详细分析

### 一、入站的三件事与注册链

以 `mixed` 为例，注册只有一行：

```go
// protocol/mixed/inbound.go
func RegisterInbound(registry *inbound.Registry) {
	inbound.Register[option.HTTPMixedInboundOptions](registry, C.TypeMixed, NewInbound)
}
```

`inbound.Register` 把「类型名 → 选项结构体 → 构造函数」三者绑在一起：选项结构体供阶段 1 的两段式解码用，构造函数供 `box.New` 装配时用。

构造函数只做装配，不绑端口：

```go
inbound.listener = listener.New(listener.Options{
	Context:           ctx,
	Logger:            logger,
	Network:           []string{N.NetworkTCP},
	Listen:            options.ListenOptions,
	ConnectionHandler: inbound,   // 收连接时回调 NewConnection
	SetSystemProxy:    options.SetSystemProxy,
	SystemProxySOCKS:  true,
})
```

真正的 `Listen` 发生在 `Start(StartStateStart, scope)`，并且把 `h.listener.Close` 挂进 `scope`，由 `Scope.Close` 逆序回收（阶段 1 的生命周期）。所以 `check` 能通过、`run` 才可能报端口占用——两段代码不在一个阶段。

`mixed`、`socks`、`http` 三个实现的差异集中在协议解析，其余几乎逐行相同：

| | mixed | socks | http |
| --- | --- | --- | --- |
| 选项类型 | `HTTPMixedInboundOptions` | `SocksInboundOptions` | `HTTPMixedInboundOptions` |
| 首字节探测 | `Peek(1)` 分派 | 无 | 无 |
| 认证 | 同一个 `auth.Authenticator` | 同 | 同 |
| UDP | 支持（SOCKS5 UDP ASSOCIATE） | 支持 | 不支持 |
| TLS 终结 | 支持 | 不支持 | 支持 |
| `users` 为空时 | 不认证，谁都能用 | 同 | 同 |

注意最后一行：`auth.NewAuthenticator(nil)` 返回 `nil`，而 handler 里处处 `authenticator != nil` 才校验。不配 `users` 就没有任何认证，这不是漏配提示，是设计如此。

### 二、mixed 的分流只有一个字节

```go
reader := std_bufio.NewReader(conn)
headerBytes, err := reader.Peek(1)
if err != nil {
	return E.Cause(err, "peek first byte")
}
switch headerBytes[0] {
case socks4.Version, socks5.Version:   // 0x04 / 0x05
	return socks.HandleConnectionEx(ctx, conn, reader, ...)
default:
	return http.HandleConnectionEx(ctx, conn, reader, ...)
}
```

关键在 `Peek` 而不是 `Read`：字节留在缓冲区里，`reader` 原样传给协议处理函数，真正读取时首字节还在。若用 `Read` 吃掉一个字节，SOCKS/HTTP 解析器都会看到半个报文。

HTTP 一侧不需要任何标识字节，所以「不是 SOCKS 就是 HTTP」这个默认分支是安全的——代价是任何垃圾数据都会被当 HTTP 解析，报 `malformed HTTP request`（实测里发 `XYZ` 就是这个结果）。

### 三、socks：socks4/4a 与 socks5 的握手差异

`socks.HandleConnectionEx` 先读一个版本字节，再分两条完全独立的路径：

| | SOCKS4 / 4a | SOCKS5 |
| --- | --- | --- |
| 版本字节 | `0x04` | `0x05` |
| 认证 | 无密码，仅 `USERID`（4a 里域名跟在 `USERID\0` 之后） | 先协商方法：无认证或用户名密码 |
| 命令 | 只有 `CONNECT`（`0x01`） | `CONNECT`（`0x01`）、`UDP ASSOCIATE`（`0x03`） |
| 目标地址 | IPv4 或 4a 域名 | IPv4 / 域名 / IPv6 |
| 成功应答 | `0x00 0x5A ...` | `0x05 0x00 ...` |
| 应答时机 | 拨号成功后（`LazyConn`） | 拨号成功后（`LazyConn`） |

`CONNECT` 分支里没有写应答的代码，只有：

```go
handler.NewConnectionEx(ctx, NewLazyConn(conn, version), source, request.Destination, onClose)
```

`LazyConn` 实现了 `ConnHandshakeSuccess` / `HandshakeFailure`，由 `ConnectionManager` 在拨号成功或失败时回调（阶段 2 的 `N.ReportConnHandshakeSuccess`）。于是客户端看到的首个应答字节，实际上是「出站已经通了」的信号。

`UDP ASSOCIATE` 分支不一样，它是立即应答的：

1. 在 TCP 连接的本地地址上 `ListenPacket` 开一个 UDP socket；
2. 立刻回 `0x05 0x00 0x00 0x01 <BND.ADDR> <BND.PORT>`；
3. 等客户端往这个 UDP 端口发第一个包，用它的目标地址确定 `Destination`；
4. 把「已读出的首个包 + UDP socket」包装成 `N.PacketConn`，走 `NewPacketConnectionEx`。

TCP 连接在这里只起「关联有效期」的作用：另起一个 goroutine 读 TCP，读到 EOF 就关闭整个 UDP 关联。所以 SOCKS5 的 UDP 不是无连接的，它绑在一条 TCP 会话上。

### 四、HTTP 代理的四种形态

`http.HandleConnectionEx` 是一个 `for` 循环，一条 TCP 上可以连续处理多个请求（keep-alive）。按请求形态分四路：

| 形态 | 判定 | 处理 | 实测响应 |
| --- | --- | --- | --- |
| `CONNECT host:port` | `request.Method == "CONNECT"` | 先写 200，再把连接交给路由器 | `HTTP/1.1 200 Connection established` |
| `Upgrade` | `Connection: upgrade` | 建管道，把请求原样转给上游，双向复制 | 由目标决定 |
| 绝对 URI | URL 带 scheme 和 host | 内部 `http.Client` 发请求，响应写回客户端 | `HTTP/1.1 200 OK` + 正文 |
| 相对 URI | scheme 或 host 为空 | `400 Bad Request` | `HTTP/1.1 400 Bad Request` |

绝对 URI 那条最容易被忽略：它没有「先建隧道再转发字节」，而是**把每个 HTTP 请求当作一次独立的路由**。内部 client 的 `DialContext` 长这样：

```go
DialContext: func(ctx context.Context, network, address string) (net.Conn, error) {
	input, output := pipe.Pipe()
	go handler.NewConnectionEx(ctx, output, source, M.ParseSocksaddr(address).Unwrap(), ...)
	return input, nil
},
```

也就是说，`http.Client` 以为自己在拨号，实际拨到的是路由器的入口。这带来两个可观察行为：

- 一个 keep-alive 连接上的多个请求，可能命中不同的出站规则（每个请求各自 `DialContext`）；
- 拨号失败时返回 `502 Bad Gateway`，而不是断开连接。

`CONNECT` 的 200 是**乐观应答**：写的时候还没拨号。对照第三节，SOCKS 是悲观应答（拨号成功才回）。同一个「隧道」语义，两种实现风格，排错时看到的现象完全不同：HTTP 客户端报的是「连上后立刻 EOF」，SOCKS 客户端报的是「握手失败/连接被拒」。

CONNECT 之后若 `reader` 里还有缓冲字节（客户端把 TLS ClientHello 和 CONNECT 一起发出来了，叫 false start 或 pipelining），代码会把它们包成 `CachedConn` 一起交给路由器，不丢字节。

### 五、解析完成后：元数据补全

协议层只负责「目的地是哪里、用户是谁」，剩下三个字段由 inbound 补：

```go
func (h *Inbound) newUserConnection(ctx context.Context, conn net.Conn, metadata adapter.InboundContext, onClose N.CloseHandlerFunc) {
	metadata.Inbound = h.Tag()
	metadata.InboundType = h.Type()
	user, loaded := auth.UserFromContext[string](ctx)
	if !loaded {
		h.logger.InfoContext(ctx, "inbound connection to ", metadata.Destination)
		h.router.RouteConnectionEx(ctx, conn, metadata, onClose)
		return
	}
	metadata.User = user
	h.logger.InfoContext(ctx, "[", user, "] inbound connection to ", metadata.Destination)
	h.router.RouteConnectionEx(ctx, conn, metadata, onClose)
}
```

`adapter.NewUpstreamHandler(metadata, h.newUserConnection, h.streamUserPacketConnection)` 是中间层：它复制一份 metadata、把协议解析出的目的地写进 `Destination`，再回调上面这个方法。UDP 版本还会补 `OriginDestination`（UDP socket 的本地地址），因为 UDP 没有「连接」的概念，原始目的地只能从首个包推断。

`uot.NewRouter(router, logger)` 包了一层路由器，让入站收到的 UDP 可以按 UoT（UDP over TCP）语义交给上游。这一层在阶段 10 讲 UoT 时再展开，这里只需知道：`h.router` 不是 `box` 里那个裸 `Router`。

### 六、嗅探：另一层，看的是被代理的流量

入站协议解析完成时，`Destination` 可能只是一个 IP。对 mixed/socks/http 这类「客户端明确告诉你去哪」的入站，这通常够用；但对 TUN、redirect、tproxy，客户端根本没说域名，只有 IP 包。要让 `domain` 规则在这种情况下工作，就需要 `sniff`。

它的配置在路由里，不在 inbound 里：

```json
{
  "route": {
    "rules": [
      { "action": "sniff", "sniffer": ["tls", "http"], "timeout": "300ms" },
      { "domain": ["example.org"], "action": "route", "outbound": "direct" }
    ],
    "final": "direct"
  }
}
```

`RuleActionSniff.build()` 把名字映射成函数，未知名字在启动时就报 `unknown sniffer: xxx`：

| `sniffer` 名 | 流式（TCP） | 包式（UDP） |
| --- | --- | --- |
| `tls` | `TLSClientHello`（取 SNI） | — |
| `http` | `HTTPHost`（取 Host 头） | — |
| `quic` | — | `QUICClientHello`（取 SNI） |
| `dns` | `StreamDomainNameQuery` | `DomainNameQuery` |
| `stun` | — | `STUNMessage` |
| `bittorrent` | `BitTorrent` | `UTP`、`UDPTracker` |
| `dtls` | — | `DTLSRecord` |
| `ssh` | `SSH` | — |
| `rdp` | `RDP` | — |
| `ntp` | — | `NTP` |

不写 `sniffer` 时用默认集合：TCP 侧 `TLSClientHello`、`HTTPHost`、`StreamDomainNameQuery`、`BitTorrent`、`SSH`、`RDP`，UDP 侧 `DomainNameQuery`、`QUICClientHello`、`STUNMessage`、`UTP`、`UDPTracker`、`DTLSRecord`、`NTP`。

`sniff.PeekStream` 的工作方式值得单独说，因为它解释了「为什么会卡住几百毫秒」：

```go
deadline := time.Now().Add(timeout)   // 默认 C.ReadPayloadTimeout = 300ms
for i := 0; ; i++ {
	conn.SetReadDeadline(deadline)
	buffer.ReadOnceFrom(conn)
	conn.SetReadDeadline(time.Time{})
	for _, sniffer := range sniffers {
		err = sniffer(ctx, metadata, reader)   // reader 是已读缓冲的拼接
		if err == nil { return nil }
	}
	if !errors.Is(sniffError, sniff.ErrNeedMoreData) { break }
}
```

- 嗅探器用 `io.MultiReader` 读「之前读到的所有字节 + 本次新读的字节」，所以 ClientHello 跨两个 TCP 段也能识别；
- `ErrNeedMoreData` 表示「像是我，但还没读全」，循环会再读一次；其它错误直接放弃；
- 每次读都设截止时间，默认 300ms。客户端连上后不说话，`sniff` 最多等这么久，之后按无域名继续路由。

两个跳过条件：

- `sniff.Skip(metadata)`：目标端口属于**服务端先说话**的协议（SMTP 25/465/587、IMAP 143/993、POP3 110/995），等客户端发数据会死等，所以不嗅探；
- `metadata.Protocol != ""`：已经嗅过，跳过。日志里对应 `duplicate sniff skipped`。

嗅探结果是 `metadata.Protocol`、`metadata.Domain`、`metadata.Client`（TLS 里客户端证书/客户端类型相关），以及 `SnifferNames`/`SniffError` 两个缓存字段。`override_destination` 已废弃：现在默认**不改 `Destination`**，只填 `Domain`，让规则匹配用域名；真改目的地由 `route` 动作的 `override_address` 之类完成（阶段 5 讲）。

`sniff` 是**非终结动作**（阶段 3 的 `IsFinalAction` 为 false），所以匹配会继续。实测日志能直接看到两段：

```
router: match[0] => sniff(tls,http)
router: sniffed protocol: tls, domain: example.org
router: match[1] domain=example.org => route(direct)
```

去掉 `sniff` 这条规则后，同样的 TLS 连接目标只有 IP，`domain` 规则一条都不命中，直接落到 `final`。

### 七、和 mihomo 的对照

| | mihomo | sing-box |
| --- | --- | --- |
| 混合端口探测 | `mixed` listener 同样看首字节分派 | 同，`Peek(1)` + `0x04/0x05` |
| 嗅探配置位置 | 顶层 `sniffer:` 段，按协议配端口和 `override-destination` | `route.rules` 里的 `sniff` 动作，按规则生效 |
| 嗅探作用范围 | 全局开关 + 协议白名单 | 每条规则独立，可带 `timeout` |
| 入站级嗅探字段 | 无 | 曾有，1.13.0 移除 |
| HTTP 代理实现 | 自有实现 | 复用 `sing/protocol/http`，四条分支同上 |

差别的根因是规则模型：mihomo 的规则是扁平列表，嗅探只能做成全局前置步骤；sing-box 的规则带动作，嗅探就能当成「在某条规则位置执行的一次副作用」，甚至可以只对特定 `inbound`/`domain` 生效。

Clash 侧的入站细节（listener 如何构造 metadata、mixed 的探测）见 [入站 listener：如何把 TCP 连接变成 Metadata](../clash/2026-10-22-入站listener-如何把TCP连接变成Metadata-mixed协议探测与HTTP-SOCKS入站对照.md)。

### 八、排错对照表

| 现象 / 日志 | 含义 | 代码位置 |
| --- | --- | --- |
| `connection closed: peek first byte: EOF`（debug） | 客户端连上就断，一个字节都没发 | `protocol/mixed/inbound.go` |
| `read http request: malformed HTTP request "XYZ"`（error） | 首字节既不是 4/5，也不是合法 HTTP | `sing/protocol/http` |
| `400 Bad Request` | 客户端发的是相对 URI，没按代理格式来 | `handleHTTPConnection` |
| `502 Bad Gateway` | 绝对 URI 请求的拨号失败 | 同上 |
| 日志出现 `[] inbound connection to ...` | SOCKS4/5 用户名为空串但 user context 已设置 | 第三节 |
| SOCKS5 客户端长时间无应答 | 在等出站拨号成功，应答是延迟的 | `LazyConn` |
| HTTP CONNECT 先 200 后断开 | 乐观应答，拨号失败只表现为关闭 | `handshake.go` |
| `sniff skipped due to port considered as server-first` | 目标端口在 `sniff.Skip` 名单里 | `common/sniff/sniff.go` |
| `unknown sniffer: xxx` | `sniffer` 名字写错，启动即失败 | `route/rule/rule_action.go` |
| inbound 里写 `sniff` 报错 | 旧字段已移除，需迁移到路由动作 | `option/inbound.go` |

## 实测记录

2026-10-23，sing-box v1.14.3（`-tags with_gvisor`），Go 1.27.1 / linux amd64。配置为一条 `mixed` inbound（`127.0.0.1:17896`）+ `direct` outbound + `final: direct`，目标侧另起本地 HTTP（18080）与 UDP echo（18081）服务，客户端直接发裸报文。

裸报文与响应：

| 探测 | 发送 | 收到 |
| --- | --- | --- |
| SOCKS5 greeting | `05 01 00` | `05 00` |
| SOCKS5 CONNECT example.com:80 | `05 01 00 03 0b ...` | `05 00 00 01 0a 04 00 02 90 74` |
| SOCKS4a CONNECT example.com:80 | `04 01 00 50 00 00 00 01 00 ...` | `00 5a 90 76 0a 04 00 02` |
| HTTP CONNECT example.com:80 | `CONNECT example.com:80 HTTP/1.1` | `HTTP/1.1 200 Connection established\r\n\r\n` |
| HTTP 绝对 URI | `GET http://127.0.0.1:18080/ HTTP/1.1` | `HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: 17\r\n\r\nhello-from-target` |
| HTTP 相对 URI | `GET / HTTP/1.1` | `HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n` |
| 垃圾字节 | `XYZ\r\n\r\n` | 连接被重置（`ConnectionResetError(104)`） |
| SOCKS5 UDP ASSOCIATE | `05 03 00 01 00 00 00 00 00 00` | `05 00 00 01 7f 00 00 01 dd 7b`；向该 UDP 端口发一个包后收到 `echo:hello-udp` |

对应的服务端日志（节选）：

```
INFO [3511345257 0ms] inbound/mixed[mixed-in]: inbound connection from 127.0.0.1:40324
INFO [3511345257 0ms] inbound/mixed[mixed-in]: inbound connection to example.com:80
DEBUG [3511345257 0ms] router: match[0] domain=example.com => route(direct)
DEBUG [3511345257 19ms] connection: connection upload finished
INFO [770374214 0ms] inbound/mixed[mixed-in]: [] inbound connection to example.com:80
INFO [1583001801 0ms] inbound/mixed[mixed-in]: inbound connection to example.com:80
INFO [775088076 0ms] inbound/mixed[mixed-in]: inbound connection to 127.0.0.1:18080
DEBUG [775088076 1ms] inbound/mixed[mixed-in]: connection closed: read http request: ... use of closed network connection
DEBUG [3716141396 0ms] inbound/mixed[mixed-in]: connection closed: read http request: ... connection reset by peer
ERROR [2508397425 0ms] inbound/mixed[mixed-in]: process connection from 127.0.0.1:40372: read http request: malformed HTTP request "XYZ"
INFO [1616644626 0ms] inbound/mixed[mixed-in]: inbound packet connection to 127.0.0.1:18081
INFO [1616644626 1ms] outbound/direct[direct]: outbound packet connection
```

几点从输出反推的结论：

- SOCKS5 应答里的 `0a 04 00 02` 是出站 socket 的本地地址（10.4.0.2），不是目标地址——`LazyConn.HandshakeSuccess` 用 `conn.LocalAddr()` 填 `BND.ADDR`；
- SOCKS4a 那条日志前缀是 `[]`，因为 `auth.ContextWithUser(ctx, request.Username)` 即使用户名是空串也设置了值，`loaded` 为 true；
- UDP ASSOCIATE 的应答里 `BND.PORT` 是 0xdd7b（56699），即新建的 UDP socket 端口；首包读出来后才打出 `inbound packet connection to 127.0.0.1:18081`；
- 绝对 URI 请求完成后，代理继续在同一个 TCP 上读下一个请求，客户端关闭导致 `use of closed network connection` 的 debug 日志，这是正常收尾。

嗅探实验：同一份 `mixed` 配置加一条 `{"action":"sniff","sniffer":["tls","http"]}`，客户端 `CONNECT 127.0.0.1:18443` 后发 SNI 为 `example.org` 的 ClientHello：

```
DEBUG [1599918016 0ms] router: match[0] => sniff(tls,http)
DEBUG [1599918016 2ms] router: sniffed protocol: tls, domain: example.org
DEBUG [1599918016 2ms] router: match[1] domain=example.org => route(direct)
```

去掉 `sniff` 规则、只留 `domain: ["example.org"]` 的对照组，日志里没有任何 `match[...]` 行——目标是 `127.0.0.1`，域名规则无从命中，直接落到 `final`。

## 自测题

1. `mixed` 入站用 `Peek(1)` 而不是 `Read(1)` 分派协议，两者在功能上差在哪？如果把 `0x05` 那一个字节读掉再交给 socks 处理器，会发生什么？
2. SOCKS5 的 `CONNECT` 成功应答为什么在出站拨号完成后才写出？HTTP `CONNECT` 为什么可以先写 200？这两种时序分别会让客户端在目标不可达时看到什么？
3. 客户端用 `curl -x http://127.0.0.1:7890 http://example.com/` 访问时，代理收到的是绝对 URI 还是相对 URI？如果是后者，会得到什么响应，为什么？
4. SOCKS4 连接的用户名为空，为什么日志里会多出一对 `[]`，而 SOCKS5 无认证时不会？
5. 配置了一条 `domain` 规则但目标写的是 IP，规则不命中。加什么动作能让它命中？日志里出现哪两行可以确认嗅探生效？

## 参考资料

- 源码工作区与学习路线：`tech/proxy/sing-box/README.md`
- 上一阶段：[sing-box 阶段 3 核心抽象](2026-10-23-sing-box阶段3-核心抽象-Inbound与Outbound与Router与Rule四组接口-InboundContext字段全景与mihomo对照.md)
- 下一阶段：sing-box 阶段 5 路由（`route/rule/` 单项匹配器与逻辑规则）
- Clash 侧对应阶段：[入站 listener：如何把 TCP 连接变成 Metadata](../clash/2026-10-22-入站listener-如何把TCP连接变成Metadata-mixed协议探测与HTTP-SOCKS入站对照.md)
- 入站实现：`protocol/mixed/inbound.go`、`protocol/socks/inbound.go`、`protocol/http/inbound.go`、`option/simple.go`
- 协议库：`sing/protocol/socks/handshake.go`、`sing/protocol/socks/lazy.go`、`sing/protocol/http/handshake.go`
- 嗅探：`common/sniff/sniff.go`、`common/sniff/tls.go`、`common/sniff/http.go`、`route/route.go`（`actionSniff`）、`route/rule/rule_action.go`（`RuleActionSniff.build`）
