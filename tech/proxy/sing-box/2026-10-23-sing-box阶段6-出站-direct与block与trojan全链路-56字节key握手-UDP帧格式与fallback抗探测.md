---
title: sing-box 阶段 6 出站与协议：direct 与 block 出站、trojan 全链路——56 字节 key 的握手、UDP 帧格式与 fallback 抗探测
date: 2026-10-23
category: tech/proxy/sing-box
tags: [sing-box, 源码阅读, 出站, trojan, TLS, fallback, 多路复用]
status: resolved
---

## 问题

阶段 5 结束时，规则已经能选出一个 outbound tag，但「选出来之后怎么拨出去」还没讲。这一阶段回答：

- `outbounds` 数组怎么变成可拨号的对象？`final` 指向的默认出站、自动补的 direct 兜底分别在哪一步确定？
- `direct` 出站除了「直连」还做了什么？为什么配置里写 `override_address` 会直接启动失败？
- `block` 出站和规则里的 `action: reject` 有什么区别？
- 一个真实协议出站（trojan）从配置到字节流，中间叠了几层？握手长什么样？
- trojan 服务端凭什么认出用户？密码错的时候为什么看起来「像个正常网站」？
- trojan 的 UDP 怎么在一条 TCP 连接里跑？mux 又是什么形态？

## 结论

- **出站是「注册表 + 管理器」两层**：`outbound.Register[T]` 把 `type` 映射成「先建空 options、再建实例」两个函数。JSON 先解到具体类型的 options（未知字段、已移除字段在这一步报错），构造器在 `box.New` 里执行。所以 `check` 能看到字段错误和构造期错误，拨号期错误（DNS、TLS、目标拒绝）只有 `run` 才看得到。
- **`direct` 不是空实现**：它把 `DirectOutbound: true` 交给 dialer，启用并行拨号（`fallback_delay`）、默认开启 UDP 分片（`UDPFragmentDefault = true`）、带 ICMP 出站端口，并在 `DialContext` 里拦截「拨到自己 TUN 网段」的回环，报 `loopback connection to TUN range`。`override_address` / `override_port` 已在 1.13.0 移除，解码期直接报错，让你改用 route action。
- **`block` 是一个真正的出站**：`DialContext` / `ListenPacket` 直接返回 `syscall.EPERM`，日志是 `blocked connection to …`。它能被规则按 tag 引用；而 `action: reject` 是**规则层**的终结动作，根本不会进到出站选择。
- **trojan 的凭据是 56 字节**：`hex(sha256_224(password))`——28 字节摘要转成 56 个十六进制字符。握手是 `key(56) + CRLF + command(1) + SOCKS 地址 + CRLF`，TCP 命令 `0x01`、UDP `0x03`、mux `0x7f`。
- **客户端不在拨通后单独握手，而是把首段数据和握手拼进同一次 write**（`FrontHeadroom` 预留头部空间）；**服务端成功时不发任何应答帧**——抓包看到的第一段服务端字节就是目标返回的数据。这个「无 ACK」是 trojan 与 SOCKS5 最直观的差别。
- **密码错不是报错，而是 fallback**：服务端认不出 key 时，把已经读走的 56 字节**塞回流里**，转给 `fallback` 配置的地址并走正常路由。外部看来就是一个普通 TLS 站点。
- **UDP 复用同一条 TCP 连接**：请求帧在连接头之后再写「目的地址 + 2 字节长度 + CRLF + 载荷」，每个包各自带地址；响应帧没有 key 和命令，只有「地址 + 长度 + CRLF + 载荷」。
- **mux 需要服务端入站也开 `multiplex.enabled`**，否则客户端用魔法地址 `sp.mux.sing-box.arpa:444` 发起的会话会被路由层拒绝：`global multiplex is deprecated since sing-box v1.7.0`，而客户端只看到连接被关。

## 详细分析

### 一、出站的两段式：注册表 + 管理器

和入站、规则一样，出站也是「先看 `type`，再解其余字段」。注册宏把两个函数塞进表里：

```go
// adapter/outbound/registry.go
func Register[Options any](registry *Registry, outboundType string, constructor ConstructorFunc[Options]) {
	registry.register(outboundType, func() any {
		return new(Options)                       // ① 给 JSON 解码用的空 options
	}, func(ctx context.Context, router adapter.Router, logger log.ContextLogger, tag string, rawOptions any) (adapter.Outbound, error) {
		var options *Options
		if rawOptions != nil {
			options = rawOptions.(*Options)
		}
		return constructor(ctx, router, logger, tag, common.PtrValueOrDefault(options)) // ② 真正建对象
	})
}
```

两段分开的好处是**解码器不需要知道所有协议**：`CreateOptions(type)` 先拿出一个带正确 `json` tag 的空结构体，解码时 `UnmarshalDisallowUnknownFields` 就能报「这个协议没有这个字段」；`CreateOutbound` 再拿着填好的 options 去建对象。`check` 命令会走完 `box.New`（构造所有组件）但不 `Start`，所以构造期的校验（例如 trojan 的重复密码）`check` 就能发现，而拨号期的错误只有 `run` 才出现。

`outbounds` 建好后交给 `outbound.Manager`，它维护三样东西：`outbounds` 切片（保持配置顺序）、`outboundByTag` 映射、`defaultOutbound`。默认出站的选择集中在 `StartStateInitialize`：

```go
// adapter/outbound/manager.go
if m.defaultTag != "" && m.defaultOutbound == nil {
	defaultEndpoint, loaded := m.endpoint.Get(m.defaultTag)
	if !loaded {
		return E.New("default outbound not found: ", m.defaultTag)
	}
	m.defaultOutbound = defaultEndpoint
}
if m.defaultOutbound == nil {
	directOutbound, err := m.defaultOutboundFallback()   // 一个 outbound 都没有时补 direct
	...
	m.defaultOutbound = directOutbound
}
```

这里 `defaultTag` 就是 `route.final`（阶段 5 已实测：写错 tag 时 `check` 通过、`run` 在这步报 `default outbound not found`）。另外 `m.endpoint.Get(...)` 说明默认出站也可以指向 endpoint——v1.14 里 `endpoints` 是一类「能当出站用的组件」（如 wireguard），和 `outbounds` 并列，这也解释了为什么 `final` 的取值不限于 `outbounds[].tag`。

`Manager.Start` 在每个阶段把生命周期事件转发给所有出站，只有实现了 `adapter.Lifecycle` 的才收到。这一层的顺序保证是：**初始化阶段先确定默认出站，再进入各出站自己的 Initialize**，所以任何出站在 Initialize 里都能安全地问「我的默认出站是谁」。

### 二、direct：直连也要处理的一堆事

`direct` 的构造函数比想象中长，几个关键动作：

```go
// protocol/direct/outbound.go
options.UDPFragmentDefault = true                      // UDP 分片默认开
if options.Detour != "" {
	return nil, E.New("`detour` is not supported in direct context")
}
outboundDialer, err := dialer.NewWithOptions(dialer.Options{
	Options:        options.DialerOptions,
	DirectOutbound: true,                              // 告诉 dialer「这是直连」
})
```

`DirectOutbound: true` 不是注释，dialer 内部据此跳过「再套一层代理」的分支、允许绑定源地址等直连专属选项。`detour` 在这里被明确拒绝——direct 已经是终点，再串一个出站没有意义，实测报 `initialize outbound[0]: `detour` is not supported in direct context`。

`DialContext` 真正干活前先做一次回环检查：

```go
func (h *Outbound) DialContext(ctx context.Context, network string, destination M.Socksaddr) (net.Conn, error) {
	if h.isMyLoopbackAddress(destination.Addr) {
		return nil, E.New("loopback connection to TUN range")
	}
	...
	return h.dialer.DialContext(ctx, network, destination)
}
```

`isMyLoopbackAddress` 比对的是本机 TUN 网段地址（由 `fetchMyAddresses` 从 `InterfaceMonitor.MyInterfaces()` 收集）。不拦的话，TUN 模式下的直连会把包又送回自己的 TUN，形成环。这条检查在 `DialContext`、`DialParallel`、`ListenPacket`、`ListenSerialNetworkPacket` 里各写了一遍——四个入口都要堵。

并行拨号是另一个容易被忽略的点：`direct` 实现了 `N.ParallelDialer`，当目标域名解析出多个地址时，`DialParallel` 会用 `dialer.DialParallelNetwork` 同时发起，`fallback_delay` 控制「先等首选地址多久再并行」。日志上仍然只有一条 `outbound connection to`。

旧字段的移除方式值得记一笔：`option/direct.go` 的 `UnmarshalJSONContext` 在解码后检查：

```go
if d.OverrideAddress != "" || d.OverridePort != 0 {
	return E.New("destination override fields in direct outbound are deprecated in sing-box 1.11.0 and removed in sing-box 1.13.0, use route options instead")
}
```

也就是说它**先按普通字段解出来，再判死刑**。这样报错信息能准确指出是哪个字段，而不是笼统的「未知字段」。实测 `check` 直接 FATAL，退出码 1。

### 三、block：返回 EPERM 的出站

`block` 短得可以全文引用：

```go
func (h *Outbound) DialContext(ctx context.Context, network string, destination M.Socksaddr) (net.Conn, error) {
	h.logger.InfoContext(ctx, "blocked connection to ", destination)
	return nil, syscall.EPERM
}

func (h *Outbound) ListenPacket(ctx context.Context, destination M.Socksaddr) (net.PacketConn, error) {
	h.logger.InfoContext(ctx, "blocked packet connection to ", destination)
	return nil, syscall.EPERM
}
```

它注册为 `option.StubOptions`（没有任何字段），在网络能力上声明支持 TCP 和 UDP。

和 `action: reject` 的区别看调用栈就清楚：

| | `action: reject` | `block` 出站 |
| --- | --- | --- |
| 发生位置 | 路由匹配阶段，规则动作 | 出站拨号阶段 |
| 是否选中出站 | 否 | 是，tag 必须存在 |
| 日志 | `match[i] … => reject` | `outbound/block[x]: blocked connection to …` |
| 错误 | 规则层拒绝 | `operation not permitted`（EPERM） |
| 适用 | 不想让它出现在 outbounds 列表里 | 需要一个可被 selector、规则、API 引用的「黑洞」 |

实测 HTTP 入站命中 block 时，curl 拿到的是 **502**：因为 HTTP CONNECT 的 200 是在拨号前乐观写出的（阶段 4 的结论），拨号失败后只能关连接。

```text
router: match[0] domain_suffix=blocked.test => route(blocked)
outbound/block[blocked]: blocked connection to blocked.test:80
connection: open connection to blocked.test:80 using outbound/block[blocked]: operation not permitted
```

UDP 侧同样：`blocked packet connection to 127.0.0.1:18081`，随后客户端 UDP 超时。

### 四、trojan 出站：拨号链与延迟写头

trojan 出站构造时把链路一层层套起来：

```go
// protocol/trojan/outbound.go
outboundDialer, err := dialer.New(ctx, options.DialerOptions, options.ServerIsDomain())
outbound := &Outbound{ ..., key: trojan.Key(options.Password) }
if options.TLS != nil {
	outbound.tlsConfig, err = tls.NewClientWithOptions(...)
	outbound.tlsDialer = tls.NewDialer(outboundDialer, outbound.tlsConfig)
}
if options.Transport != nil {
	outbound.transport, err = v2ray.NewClientTransport(ctx, outbound.dialer, outbound.serverAddr,
		common.PtrValueOrDefault(options.Transport), outbound.tlsConfig)
}
outbound.multiplexDialer, err = mux.NewClientWithOptions((*trojanDialer)(outbound), logger,
	common.PtrValueOrDefault(options.Multiplex))
```

层次从内到外是：

```
dialer（TCP） → TLS → [v2ray transport：ws / grpc / httpupgrade …] → trojan 协议头 → [mux]
```

拨号时按配置选择最内层的连接：

```go
if h.transport != nil {
	conn, err = h.transport.DialContext(ctx)
} else if h.tlsDialer != nil {
	conn, err = h.tlsDialer.DialTLSContext(ctx, h.serverAddr)
} else {
	conn, err = h.dialer.DialContext(ctx, N.NetworkTCP, h.serverAddr)
}
...
return trojan.NewClientConn(conn, h.key, destination), nil
```

注意 `NewClientConn` **不发送任何东西**，只是包一层。真正的握手推迟到第一次 `Write`：

```go
// transport/trojan/protocol.go
func (c *ClientConn) Write(p []byte) (n int, err error) {
	if c.headerWritten {
		return c.ExtendedConn.Write(p)
	}
	err = ClientHandshake(c.ExtendedConn, c.key, c.destination, p)  // 头部 + 首段载荷，一次 write
	if err != nil {
		return
	}
	n = len(p)
	c.headerWritten = true
	return
}
```

`ClientHandshake` 在一个 buffer 里拼好 `key + CRLF + 0x01 + 地址 + CRLF + payload` 再一次性写出。`FrontHeadroom()` 返回 `KeyLength + 5 + MaxSocksaddrLength`，配合 `N.EarlyWriter` 让上层（例如 relay）在拷贝数据时直接预留出头部空间，避免「先发一个 60 多字节的小包，再发数据」——这对按包计费或做流量指纹的网络有意义。

**「延迟写头」还有一个副作用**：如果客户端连上后一直不写数据，服务端就一直阻塞在读 key 上，不会报错、也不会关连接。排查「连上了但没反应」时要先确认应用层是否真的发了数据。

key 的算法非常直接：

```go
func Key(password string) [KeyLength]byte {
	var key [KeyLength]byte
	hash := sha256.New224()
	common.Must1(hash.Write([]byte(password)))
	hex.Encode(key[:], hash.Sum(nil))   // 28 字节摘要 → 56 个十六进制字符
	return key
}
```

所以 `KeyLength = 56` 不是随便定的，是 `sha256-224` 的摘要长度 28 乘以 2。**密码本身从不上线**，线上传的是它的哈希，这也是为什么 trojan 的密码可以随便包含特殊字符。

### 五、trojan 入站：key 查表、三条命令与 fallback

服务端在 `NewInbound` 里把用户列表压成两张表：

```go
err := service.UpdateUsers(
	common.MapIndexed(options.Users, func(index int, it option.TrojanUser) int { return index }),
	common.Map(options.Users, func(it option.TrojanUser) string { return it.Password }),
)
```

`UpdateUsers` 里 `users map[K][56]byte`（用户 → key）和 `keys map[[56]byte]K`（key → 用户）同时维护，并检查「同一个 key 不能被两个用户使用」：

```go
if oldUser, loaded := keys[key]; loaded {
	return E.Extend(ErrUserExists, "password used by ", oldUser)
}
```

注意检查的是 **key 重复**，不是 **name 重复**。实测两个用户同名不同密码可以通过，两个用户同密码则 `check` 就失败：

```text
FATAL initialize inbound[0]: user already exists: password used by 0
```

`NewConnection` 的解析顺序完全对应线格式：

```go
var key [KeyLength]byte
n, err := conn.Read(key[:])                 // ① 一次 Read，读不满 56 就走 fallback
if n != KeyLength {
	return s.fallback(ctx, conn, source, key[:n], E.New("bad request size"), onClose)
}
if user, loaded := s.keys[key]; loaded {    // ② 查表
	ctx = auth.ContextWithUser(ctx, user)
} else {
	return s.fallback(ctx, conn, source, key[:], E.New("bad request"), onClose)
}
rw.SkipN(conn, 2)                           // ③ 跳过 CRLF
binary.Read(conn, binary.BigEndian, &command) // ④ 读命令
destination, _ := M.SocksaddrSerializer.ReadAddrPort(conn) // ⑤ 读地址
rw.SkipN(conn, 2)                           // ⑥ 再跳过 CRLF
```

两个细节：

- 用的是 `conn.Read` 而不是 `io.ReadFull`。TCP 是流，理论上一次 Read 可能少于 56 字节；少于 56 就直接当「非 trojan 流量」处理。因为 trojan 客户端总是把头部一次写出，正常路径下不会触发。
- 命令先做一次白名单校验（`CommandTCP` / `CommandUDP` / `CommandMux`），未知命令直接 `unknown command` 关连接。

命令分派：

```go
switch command {
case CommandTCP:
	s.handler.NewConnectionEx(ctx, conn, source, destination, onClose)
case CommandUDP:
	s.handler.NewPacketConnectionEx(ctx, &PacketConn{Conn: conn}, source, destination, onClose)
default:  // CommandMux
	return HandleMuxConnection(ctx, conn, source, s.handler, s.logger, onClose)
}
```

`PacketConn` 只是把 `net.Conn` 包成 `N.PacketConn`，读写都是 trojan 的 UDP 帧格式。

**fallback 是这一层最值得理解的设计**：

```go
func (s *Service[K]) fallback(ctx context.Context, conn net.Conn, source M.Socksaddr,
	header []byte, err error, onClose N.CloseHandlerFunc) error {
	if s.fallbackHandler == nil {
		return E.Extend(err, "fallback disabled")
	}
	conn = bufio.NewCachedConn(conn, buf.As(header).ToOwned())   // 把已读走的字节塞回去
	s.fallbackHandler.NewConnectionEx(ctx, conn, source, M.Socksaddr{}, onClose)
	return nil
}
```

- 认不出 key、或者读到的字节数不对，都走 fallback。
- 已经读走的字节通过 `CachedConn` **原样回放**，所以 fallback 目标看到的是完整的原始字节流。
- 入站侧的 fallback handler 是 `adapter.NewUpstreamContextHandler(inbound.fallbackConnection, ...)`，而 `fallbackConnection` 会把 `metadata.Destination` 设成 fallback 地址，然后交给 `router.RouteConnectionEx`——**fallback 连接照样受路由规则和出站配置管**，不是简单的 `io.Copy` 转发。这既是灵活性（可以让 fallback 走某个出站），也是坑（路由规则写错会让 fallback 也走代理，形成环）。
- `fallback_for_alpn` 按 TLS 协商出的 ALPN 分流到不同后端，没有 TLS 时构造期就报 `fallback for ALPN is not supported without TLS`。

没有配 `fallback` 时，未知 key 的结果是：

```text
inbound/trojan[t]: process connection from 127.0.0.1:52406: bad request: fallback disabled
```

连接被重置。配了 `users` 为空时也是同一条路径——所有连接都认不出，全部 fallback；没有 fallback 就全部拒绝。这解释了为什么「trojan 入站不填 users」能启动成功（`check` 也过），却一个连接都通不了。

### 六、mux：魔法地址与 0x7f 的历史包袱

trojan 支持两条多路复用路径，现状不一样：

**路径 A：魔法地址（sing-box 客户端实际在用的）**

客户端开 `multiplex` 后，`mux.Client` 通过 trojan 出站拨一个特殊的「目的地」：

```go
// sing-mux/protocol.go
var Destination = M.Socksaddr{
	Fqdn: "sp.mux.sing-box.arpa",
	Port: 444,
}
```

这个地址不是真的目标，只是一次普通 TCP 命令携带的标记。服务端要靠入站的 `multiplex` 选项把它接住：

```go
// common/mux/router.go
func (r *Router) RouteConnectionEx(ctx context.Context, conn net.Conn, metadata adapter.InboundContext, onClose N.CloseHandshakeFunc) {
	if metadata.Destination == mux.Destination {
		r.service.NewConnectionEx(adapter.WithContext(ctx, &metadata), conn, metadata.Source, metadata.Destination, onClose)
		return
	}
	r.router.RouteConnectionEx(ctx, conn, metadata, onClose)
}
```

**入站没开 `multiplex` 时这层包装根本不存在**，连接会一路走到 `route/route.go` 的全局多路复用检查，然后被拒绝：

```go
case mux.Destination.Fqdn:
	return E.New("global multiplex is deprecated since sing-box v1.7.0, enable multiplex in Inbound fields instead.")
```

实测现象很有迷惑性：客户端日志一切正常（`outbound multiplex connection to …`），服务端日志一行 `inbound connection to sp.mux.sing-box.arpa:444` 加一条 ERROR，应用侧只看到连接被关（curl 报 EOF）。**mux 是双端配置，只开一半等于全不通。**

**路径 B：`CommandMux = 0x7f`**

服务端命令白名单里认它，`switch` 的 `default` 分支会进 `HandleMuxConnection`，用 smux 起会话，每个 stream 里再读一次「命令 + 目的地」。但翻遍 v1.14.3 的代码，**没有任何客户端会发出 0x7f**——sing-box 自己的 mux 客户端走的是路径 A。这个常量是为了兼容 trojan-go 的实现保留的。

smux 的配置只有一句 `KeepAliveDisabled = true`，也就是不靠心跳保活，靠连接本身。

### 七、与 mihomo 对照

| | mihomo（阶段 6 笔记） | sing-box v1.14.3 |
| --- | --- | --- |
| 出站组织 | `proxies` + `proxy-groups` 两段 | `outbounds` 一段，组也是 outbound |
| trojan 密码 | 原样写进配置，运行时算哈希 | 同样只传哈希，`sha256-224` 后 hex |
| 握手 | 同样的 56 字节 key + CRLF + 命令 + 地址 | 一致 |
| 服务端 | 不做服务端，只有客户端 | 有完整服务端（`type: trojan` 入站） |
| fallback | 无 | 有，且回放已读字节、走正常路由 |
| mux | `smux` / `yamux`，`multiplex` 配置 | 同为 smux，但要求服务端也开 |
| UDP | `udp: true` 开 UDP over TCP | 默认支持，命令 `0x03` |
| 传输层 | `ws-opts` / `grpc-opts` 等 | `transport: {type: ws/grpc/httpupgrade}` |

两边在**线格式**上完全互通（都是 trojan 协议），差别在配置模型和服务端能力。把 mihomo 的 trojan 节点配置搬进 sing-box，主要是字段名和嵌套层级的变化，协议本身不用改。

### 八、排错表

| 现象 | 可能原因 | 定位方法 |
| --- | --- | --- |
| `check` 报 `destination override fields … removed in sing-box 1.13.0` | direct 出站写了 `override_address`/`override_port` | 改用 route rule 的 `override_address` 动作 |
| `check` 报 `` `detour` is not supported in direct context `` | direct 出站配了 `detour` | direct 是终点，删掉 detour |
| `initialize inbound[0]: user already exists: password used by 0` | 两个 trojan 用户用了同一密码 | 改密码；同名不同密码是允许的 |
| 服务端日志 `bad request: fallback disabled` | key 不匹配且没配 fallback | 核对密码；或配 `fallback` |
| 客户端 `tls: first record does not look like a TLS handshake` | 出站开了 TLS，服务端端口不是 TLS | 关掉 `tls` 或换成 TLS 端口 |
| 客户端 `outbound multiplex connection` 正常但应用 EOF，服务端 `global multiplex is deprecated` | 服务端入站没开 `multiplex.enabled` | 两端都开，或都不开 |
| 连上 trojan 后一直没反应 | 客户端没写数据，头部还没发出，服务端阻塞在读 key | 抓包确认是否有首个 write |
| curl 走 HTTP 代理命中 block 得到 502 而不是连接失败 | CONNECT 的 200 是拨号前写的 | 属预期行为，看代理日志里的 EPERM |

## 实测记录

实验拓扑全部在 `127.0.0.1` 上，五个实例分工：

| 端口 | 角色 | 配置要点 |
| --- | --- | --- |
| 18443 | trojan 服务端（TLS） | 用户 `alice/pass123`，`fallback` → 18082 |
| 18444 | trojan 服务端（明文） | 同上但不带 TLS，便于抓字节 |
| 18410 | sing-box 客户端 | mixed 入站，trojan 出站（TLS），`final: tj` |
| 18412 | sing-box 客户端（明文） | 指向 18414 的 MITM 转发，再到 18444 |
| 18414 | MITM 转发 | 把两个方向的字节按十六进制打印 |
| 18080 / 18081 / 18082 | 目标 | HTTP、UDP echo、fallback 后端 |

版本：sing-box v1.14.3，`CGO_ENABLED=0 go build -tags with_gvisor`。

### 一、TCP 握手：一次 write 的 73 字节

通过 18412 用 SOCKS5 连 `127.0.0.1:18080` 并发送 `PING\n`，MITM 抓到客户端的第一段：

```text
c->s 73B
3734396335343264363534343636366137366562363935623861656562333739653064
393130386665336131393838663762323334636432
0d0a
01
01 7f000001 46a0
0d0a
50494e470a
```

逐段对照代码：

| 字节 | 长度 | 含义 | 对应代码 |
| --- | --- | --- | --- |
| `3734…6432` | 56 | `hex(sha256_224("pass123"))` = `749c542d6544666a76eb695b8aeeb379e0d9108fe3a1988f7b234cd2` | `Key()` |
| `0d0a` | 2 | CRLF | `ClientHandshake` |
| `01` | 1 | `CommandTCP` | 同上 |
| `01 7f000001 46a0` | 7 | ATYP=IPv4，127.0.0.1:18080（`0x46a0`） | `SocksaddrSerializer.WriteAddrPort` |
| `0d0a` | 2 | CRLF | 同上 |
| `50494e470a` | 5 | `PING\n`，首段载荷与头部同包 | 早数据 |

用 Python 校验哈希一致：

```text
sha224 hex: 749c542d6544666a76eb695b8aeeb379e0d9108fe3a1988f7b234cd2
len: 56
```

服务端回来的第一段（75B）就是目标的 HTTP 响应，**没有任何 trojan 层面的 ACK**：

```text
s->c 75B
485454502f312e3120323030204f4b0d0a...68656c6c6f2d66726f6d2d746172676574
= "HTTP/1.1 200 OK\r\nContent-Length: 17\r\nConnection: close\r\n\r\nhello-from-target"
```

这一点和 SOCKS5 差别很大：SOCKS5 客户端必须等到 `0x05 0x00` 才能发数据，trojan 是「发完就走」，失败只能靠后续读出错来发现。

### 二、UDP：同一条 TCP 上的双层地址

同样的明文链路，用 SOCKS5 UDP ASSOCIATE 往 `127.0.0.1:18081` 发 `hello-udp`：

请求 88B：

```text
key(56B) 0d0a 03 01 7f000001 46a1 0d0a 01 7f000001 46a1 0009 0d0a 68656c6c6f2d756470
         ↑    ↑  ↑                ↑    ↑                ↑    ↑    ↑
       CRLF  UDP 建立时的目的地     CRLF  每个包的目的地   长度   CRLF  payload
```

响应 29B：

```text
01 7f000001 46a1 0012 0d0a 7564702d6563686f3a68656c6c6f2d756470
↑                ↑    ↑
源地址            长度  CRLF  "udp-echo:hello-udp"（18 字节 = 0x0012）
```

要点：

- **地址写两遍**：第一遍是连接级的「初始目的地」，第二遍是每个数据报自己的目的地。前者给服务端建立 `PacketConn` 用，后者才是真正的转发目标。
- 响应帧没有 key、没有命令，只有「地址 + 长度 + CRLF + 载荷」——连接已经建立，凭据不必重复。
- 长度是大端 `uint16`，所以单个 UDP 包上限 65535，和 IP 层一致。

### 三、fallback：把读走的 56 字节还回去

给 18444 配 `fallback` → 18083（一个只打印收到的字节的监听器），再用密码 `wrong-pass` 的客户端连它：

```text
fb2 got 73B
3434383262346234353566313966643536616461336462663435653565323464306435
326162333462316464653936356534393035653161
0d0a 01 01 7f000001 46a0 0d0a 48454c4c4f
```

前 56 字节是 `sha224("wrong-pass")` 的 hex，后面是完整的「CRLF + 命令 + 地址 + CRLF + HELLO」。**服务端读走的字节一个不少地回到了流里**，fallback 后端看到的和客户端发出的完全一致。

同时服务端日志只有一行 INFO，没有 ERROR：

```text
inbound/trojan[fb]: fallback connection to 127.0.0.1:18083
```

这是 trojan 抗主动探测的核心：对扫描器来说，这个端口后面就是一个正常的 TLS 网站（配了 fallback 的话），密码错不会暴露「这是个代理」。

### 四、mux：只开一端的后果

服务端 18446 默认没开 `multiplex`，客户端开 smux：

```text
客户端: outbound/trojan[tj]: outbound multiplex connection to 127.0.0.1:18080
服务端: inbound/trojan[trojan-mux]: [alice] inbound connection to sp.mux.sing-box.arpa:444
服务端: ERROR router: global multiplex is deprecated since sing-box v1.7.0, enable multiplex in Inbound fields instead.
客户端: connection closed: Get "http://127.0.0.1:18080/": EOF
```

给服务端入站加上 `"multiplex": {"enabled": true}` 后重跑三次 curl，全部返回 `hello-from-target`，服务端只有**一条** TCP 连接和三条流：

```text
inbound connection from 127.0.0.1:41306
[alice] inbound connection to sp.mux.sing-box.arpa:444
inbound multiplex connection to 127.0.0.1:18080   ×3
```

三次请求复用同一个 TCP 会话，这就是 mux 的目的。

### 五、其他配置校验

| 配置 | `check` | `run` |
| --- | --- | --- |
| 两个用户同名不同密码 | 通过 | 正常启动 |
| 两个用户同密码 | 失败：`initialize inbound[0]: user already exists: password used by 0` | — |
| trojan 入站 `users` 为空 | 通过 | 启动成功，任何连接报 `bad request: fallback disabled` |
| trojan 出站不写 `password` | 通过 | 用 `sha224("")` 当 key，服务端必然 fallback |
| trojan 出站开 TLS 指向明文端口 | 通过 | `tls: first record does not look like a TLS handshake` |
| direct 出站写 `override_address` | 失败：`destination override fields … removed in sing-box 1.13.0` | — |
| direct 出站写 `detour` | 失败：`` `detour` is not supported in direct context `` | — |
| `block` 出站 + HTTP 入站 | 通过 | curl 502，日志 `blocked connection to …` |
| `block` 出站 + UDP | 通过 | `blocked packet connection to …`，客户端超时 |

## 自测题

1. trojan 的 key 为什么固定是 56 字节？如果密码里带空格或中文，线上传输的字节数会变吗？
2. 客户端拨通 trojan 服务端后一直不写数据，服务端此时处于什么状态？为什么这不会触发超时报错？
3. 为什么 trojan 的 fallback 不能简单地用 `io.Copy` 把连接转给后端？`CachedConn` 在这里解决了什么问题？
4. 一个 trojan 入站开了 `multiplex.enabled`，另一个没开，客户端同样开 mux，两者表现分别是什么？日志里怎么区分？
5. `action: reject` 和 `block` 出站都能让连接失败，什么场景下必须用后者而不是前者？

## 参考资料

- 源码工作区与学习路线：`README.md`
- 上一阶段：[sing-box 阶段 5 路由](2026-10-23-sing-box阶段5-路由-规则字段分组的与或语义-逻辑规则与三种rule_set-动作终结性与final兜底.md)
- 下一阶段：sing-box 阶段 7 DNS（`dns.servers` / `dns.rules` 与 fake-ip）
- Clash 侧对应阶段：[出站与协议精读：本机双实例打通 trojan 全链路](../clash/2026-10-22-出站与协议精读-本机双实例打通trojan全链路-direct与trojan与anytls逐层对照.md)
- 出站注册与管理：`adapter/outbound/registry.go`、`adapter/outbound/manager.go`、`adapter/outbound/adapter.go`
- direct / block：`protocol/direct/outbound.go`、`option/direct.go`、`protocol/block/outbound.go`
- trojan 出站与入站：`protocol/trojan/outbound.go`、`protocol/trojan/inbound.go`、`option/trojan.go`
- trojan 线协议：`transport/trojan/protocol.go`、`transport/trojan/service.go`、`transport/trojan/mux.go`
- mux 接入：`common/mux/client.go`、`common/mux/router.go`、`route/route.go`（魔法地址检查）
