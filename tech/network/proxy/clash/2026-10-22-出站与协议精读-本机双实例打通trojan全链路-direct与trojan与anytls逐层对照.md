---
title: 出站与协议精读：Direct→Trojan→AnyTLS 逐层对照，本机双实例打通 trojan 全链路（服务端/客户端/协议报文结构）
date: 2026-10-22
category: tech/network/proxy/clash
tags: [mihomo, 源码阅读, trojan, anytls, TLS]
status: resolved
---

## 问题

阶段 2-5 之后，全链路只剩最后一块拼图：**`proxy.DialContext(ctx, metadata)` 返回的那个 C.Conn 究竟是怎么建立的**。借最简单的 taken DIRECT 入门，再精读 trojan（订阅里在用的协议之一）+ anytls：

1. `adapter/outbound/direct.go` 和 trojan 的区别在哪一层？
2. trojan 报文到底长什么样：头 56 字节从哪来（`sha256.Sum224` hex）、命令 TCP=1/UDP=3、目标 socks5 编码？
3. anytls 为什么两个字（session，padding）就单独一个目录，代码量是 trojan 的一半都不到？
4. 想本地就能复现整个 trojan 通路，怎么构造？

## 结论

**出站抽象的三层结构**：Direct 是「拨号即隧道」的最小单位（`dialer.DialContext` 直接建 TCP，还包了 loopback 检测防自环）；**trojan 是普通「TLS 载基 + 一次性目标描述」型**，三层函数一路包（`dialContext` → `StreamConnContext` (transport网络层——ws/grpc/TLS) → `streamConnContext` (写 trojan 头 = 56B hexPassword + CRLF + 1byte命令 + socks5地址 + CRLF)）；**anytls 是「多会话复用 + 流填充」型**，一次 TLS 会话承载多流（session 层），续用 `CreateStream`，且首个 TLS 前置写的是 sha256(password)+填充长度——代码量仅 100 行 + 其余在 session/ 与 padding/ 两个子目录。

**本机双实例实验**：真把 trojan 接成完整链路——mihomo 实例 A 作为 **trojan 服务端**（`listeners: type: trojan` + 目录内证书），实例 B 作为 **客户端**（`proxies: type: trojan, client-fingerprint: chrome`），curl → B(A trojan-lab) → A(direct) → 公网，二进制日志上不存在人差，直接观察客户端 `using trojan-lab`、服务端 `using DIRECT` 同时间内对上。

实验里顺带挖掉两个构建期坑：**trojan listener 缺 `users` 字段直接启动失败**、**证书路径必须在 `-d` 指定的 home 目录（或 SAFE_PATHS 列表）里**，否则 listener 初始化即报 `path is not subpath of home directory`。

## 详细分析

### 一、Direct：一条 C.Conn 的最小形态

```go
// adapter/outbound/direct.go:25-32
func (d *Direct) DialContext(ctx, metadata) (C.Conn, error) {
    if err := d.loopBack.CheckConn(metadata); err != nil { return nil, err }  // 防自环
    opts := d.DialOptions()
    opts = append(opts, dialer.WithResolver(resolver.DirectHostResolver))     // 注入 DNS resolver
    c, err := dialer.DialContext(ctx, "tcp", metadata.RemoteAddress(), opts...)
    return d.loopBack.NewConn(NewConn(c, d)), nil
}
func (d *Direct) IsL3Protocol(metadata) bool { return true }
```

三个值得记的细节：

1. **loopback.Detector**：DIRECT 出站包一层自环检测，DNS 模块自发起的查询（`Type=INNER`）若经规则命中 DIRECT 又到 DNS 模块就会递归回发——这个 detector 就是把 loop 场景摘出去（阶段 7 dns_dialer 有对应说明）；
2. **NewConn(c, d)** 是 `adapter/outbound/base.go` 的通用包装，把原始 `net.Conn` 加 chains/元数据，变成 tunnel 认识的 C.Conn——trojan 的 `DialContext` 最后同一套也用它；
3. `IsL3Protocol()=true` —— **DOMAIN 只会丢到出站层**，L3 直连时 DNS 名「接着 resolver 自己解析」，不用遵守 L2 协议诸如 fake-ip 必要性预解析。

### 二、Trojan：三层函数 + 一个报文头

```go
// adapter/outbound/trojan.go:220
DialContext(ctx, metadata)
  ├── dialContext(ctx)                     // TCP/出站：直接 dialer.DialContext("tcp", t.addr)
  ├── StreamConnContext(ctx, c, metadata)  // transport 网络层
  │        switch t.option.Network {
  │        case "ws":     vmess.StreamWebsocketConn（TLS 先提一点 → Websocket）
  │        case "grpc":   gun client 已在 dialContext 里建好
  │        default:       vmess.StreamTLSConn（SNI/ALPN [h2, http/1.1]/uTLS 指纹/Reality/ShadowTLS…)}
  │      ↓ 拿到一个 TLS（重壳）流后
  └── streamConnContext(ctx, c, metadata)   // 协议层：写 trojan 头
           command := TCP(1) 或 UDP(3)（metadata.NetWork 判断）
           trojan.WriteHeader(c, t.hexPassword, command, serializesSocksAddr(metadata))
  最后 NewConn(c, t) 包装成 C.Conn
```

**hexPassword 从哪来**（`transport/trojan/trojan.go:238-242`）：

```go
func Key(password string) (key [56]byte) {
    hash := sha256.Sum224([]byte(password))   // 224 位 = 28 字节
    hex.Encode(key[:], hash[:])               // 28 字节 × 2 = 56 个 hex 字符
    return
}
```

`sha256.Sum224(password)` 的 **hex 文本**，56 字节首帧本身是 TLS 层加密的——不是明文跑传输报网。Python 交叉验证：`hashlib.sha224(b'lab-trojan-pass').hexdigest()` 恰好 56 字符（实测一致）。

**报文头结构**（trojan.go `WriteHeader`）：

```text
[ 56B hex(sha224(password)) ][ CRLF ]
[ 1B command (1=TCP, 3=UDP, 0x7f=Mux) ]
[ socks5 地址编码 （Atyp: 1 IPv4 / 3域名 / 4 IPv6 + 端口2B） ]
[ CRLF ]
……接下来所有字节 = 直通转发（TCP 隧道）或按包分帧（UDP）
```

**UDP 分帧**（`WritePacket/ReadPacket`）：每帧 `socks5 地址2B 长度 + CRLF + payload`，最大 8192 字节，超长自动分片重帧。`SupportUOT()=true` —— trojan 的 UDP 是 UDP-over-TCP（在 TLS 内切分帧）实现。

**后传输有什么？** TCP 命令报头写完后，`DialContext` 返回的 C.Conn 就是裸 TLS 流，tunnel 的 `N.Relay` 直接对它双向搬运——**协议只存在于首段报文，方向控制极简**。trojan 的这一层设计哲学值得记：把「协议识别」成本做低，把「流量伪装」成本全给 TLS。

### 三、AnyTLS：会话复用 + 填充

```go
// transport/anytls/client.go（全部 99 行核心就是这仨函数）
type Client struct { passwordSha256 []byte; sessionClient *session.Client; padding atomic.Pointer[padding.PaddingFactory] }
func NewClient(ctx, cfg) *Client {
    pw := sha256.Sum256([]byte(cfg.Password))    // ⭐ 32 字节非 hex，和 trojan 不同
    padding.UpdatePaddingScheme(padding.DefaultPaddingScheme, &c.padding)
    c.sessionClient = session.NewClient(ctx, c.createOutboundTLSConnection, …)
}
func (c *Client) CreateProxy(ctx, destination M.Socksaddr) (net.Conn, error) {
    conn, _ := c.sessionClient.CreateStream(ctx)   // 一个TLS 会话里的一个“流”
    M.SocksaddrSerializer.WriteAddrPort(conn, destination)  // 目标写进流
}
func (c *Client) createOutboundTLSConnection(ctx) (net.Conn, error) {
    conn, _ := c.dialer.DialContext(ctx, "tcp", c.server)
    b := buf.NewPacket()
    b.Write(c.passwordSha256)                      // sha256(password) 32B
    paddingLen := GenerateRecordPayloadSizes(0)[0] // 開首轮 TLS 握手填充随机尺寸
    binary.BigEndian.PutUint16(b.Extend(2), uint16(paddingLen))
    if paddingLen > 0 { b.WriteZeroN(paddingLen) }  // 同目的：填空包模拟 TLS 记录
    tlsConn, _ := vmess.StreamTLSConn(ctx, conn, c.tlsConfig)
    _, err = b.WriteTo(tlsConn)                     // 前置写进 TLS 首段
}
```

三层读法（任何会话复用协议——包括 vless 的 mux、tuic 都用类似套路）：

1. **认证：`CreateProxy` 调 `CreateStream`**——不是新建 TCP，而是向 session.Client 求一条空闲会话里的子流；这时才写目的 socks5 地址进流，其余数据纯代理；
2. **底部 dialer**：`createOutboundTLSConnection` 为每次新会话建一个 TLS conn，写 sha256(password)（32B 非 hex，和 trojan 的 56B hex 对照着记）；
3. **padding**：会话初始化包带一行 padding 长度字段写进流上，物理 TLS 层之上的「额外」零填充——**记录长度可控并不伪装 TLS 帧数**，为流量指纹（stream padding / 用 padding scheme 运行，参数随服务端 padding_factory 动态变化）。

**协议特征一句话**：**Trojan 是一条会话一目标；AnyTLS 是一条会话多目标**。阶段 8 的 LoadBalance 「每次轮询换节点」与它完全不冲突——那是上层 AppRoutingModule 的事，各位协议层面就是这么一层。

### 四、UDP 出站：trojan 自有分帧 vs anytls 复用 UoT

trojan 和 anytls 都没有「UDP 出站 socket」——**UDP 数据报被打包进 TCP/TLS 流传输**（UDP over TCP），所以两个出站都实现了 `ListenPacketContext` 并返回 `SupportUOT()=true`。但**分帧格式不是同一个**：

```go
// trojan（adapter/outbound/trojan.go:238）：拨一条流，目标写进流首，之后自成一帧
c, _ := t.dialContext(ctx)
c, _ = t.StreamConnContext(ctx, c, metadata)     // 目标地址写进 trojan 头
pc := trojan.NewPacketConn(c)                     // transport/trojan/trojan.go:134

// anytls（adapter/outbound/anytls.go:61）：先用「魔术目标」建流，再用 UoT 包一层
c, _ := t.client.CreateProxy(ctx, uot.RequestDestination(2))   // 目标是 sp.v2.udp-over-tcp.arpa
destination := M.SocksaddrFromNet(metadata.UDPAddr())
return NewPacketConn(N.NewThreadSafePacketConn(
    uot.NewLazyConn(c, uot.Request{Destination: destination})), t), nil
```

| | trojan | anytls |
| --- | --- | --- |
| 每帧格式 | `[socks5 地址][uint16 BE 长度][CRLF][payload]` | `[地址(可选)][uint16 BE 长度][payload]`（UoT v2） |
| 地址字段 | 每帧都带 | `isConnect` 时省略，只在流首带一次 |
| 大于 `maxLength`（8192） | `WritePacket` 拆成多帧、**每帧都带同一个地址**；读侧 `remain/rAddr` 把一帧拆给多次 read | 按 UoT 单帧处理，超长由上层缓冲决定 |
| 归属 | trojan 协议自有（RFC 无定义，mihomo/trojan-go 约定） | sing 生态通用（vless/vmess/tuic 等共用 `common/uot`） |
| 魔术目标 | 无，目标就在 trojan 头里 | `sp.v2.udp-over-tcp.arpa`（v2）/ `sp.udp-over-tcp.arpa`（v1） |

两个必须知道的边界：

1. **服务端要支持**。客户端写了 UoT 分帧不等于服务端会解——服务端（mihomo 的 trojan/anytls listener）要认同一个目标或魔术地址；对端是老版本/别的实现时，UDP 表现为「TCP 通、UDP 不通」。
2. **TCP 上的 UDP 有队头阻塞**。一条流里的所有数据报共享重传队列，DNS 这种一问一答的小包没感觉，实时媒体会明显——这也是 sing-tun 的 `mixed` 栈要把 UDP 单独交给 gvisor 处理的原因（阶段 10 TUN 笔记）。

### 五、实验实录：本机 trojan 全链路

实验的三份文件（/tmp 下，不含真实凭据）：

```yaml
# server.yaml（服务端实例 A）
listeners:
  - name: trojan-srv
    type: trojan
    port: 14433
    listen: 127.0.0.1
    certificate: /tmp/mihomo-lab-t6/srv/cert.pem     # ⭐ 必须在 -d 目录里
    private-key: /tmp/mihomo-lab-t6/srv/key.pem
    users:
      - username: lab-user                            # ⭐ 必须显式写，缺它会从启动流程直接 Fatal
        password: lab-trojan-pass
rules: [ MATCH,DIRECT ]

# client.yaml（客户端实例 B）
mixed-port: 17891
proxies:
  - name: trojan-lab
    type: trojan
    server: 127.0.0.1
    port: 14433
    password: lab-trojan-pass
    client-fingerprint: chrome       # uTLS 指纹（阶段 6 Wireshark 抓对照）
    skip-cert-verify: true           # 自签证书实验前提
rules: [ MATCH, trojan-lab ]
```

结果：

```text
# 客户端实例 B
[TCP] 127.0.0.1:49392 --> example.com:80  match Match using trojan-lab
# 服务端实例 A（收到 B 的隧道，把目标直连公网）
[TCP] 127.0.0.1:44484 --> example.com:80  match Match using DIRECT
# curl: via-trojan-http=200, via-trojan-https=200
```

**读这条日志的方式**：同一目标 example.com:80 在两个实例都打了日志——客户端的一条是「发给 trojan 隧道」，服务端的一条是「隧道里取出目标、直连」。这就把阶段 2-6 全部串起来了：HTTP 入站 → tunnel 规则 → trojan 出站 → 服务端实例的同一套 listener（类型 Trojan）→ tunnel 规则 → DIRECT。

**途中三连错（也全是知识）**：

```text
① parse certificate failed … path is not subpath of home directory or SAFE_PATHS
   → 证书必须放 -d homeDir 或 SAFE_PATHS 列表里，防边缘路径探测
② listener 0: '' has unset fields: users
   → trojan 服务端 listeners 配置缺 users 字段直接启动失败（同 ShellCrash 的 error.yaml 行为贴合）
③ connection refused → 客户端在 retry 里每 100ms 重试 → 日志短时间刷警告。10 次且慢退避做足
```

### 数据流小结

```text
curl → B 实例 mixed 入站 → match(MATCH) → trojan.DialContext
          dial TCP 127.0.0.1:14433
            → TLS (ClientHello SNI=127.0.0.1, fingerprint=chrome)
            → streamConnContext: WriteHeader(hex(sha224(pass)) + CRLF + cmd=1 + socks5(example.com:80) + CRLF)
        A 实例 trojan listener 验 hex==users 表 → 取出目标
          → tunnel 规则 → DIRECT → example.com:80
          → N.Relay(B↔A 双向 until close)
```

## 参考资料

- 前置：[一条 TCP 连接在 tunnel 里的生命周期](2026-10-22-一条TCP连接在tunnel里的生命周期-插桩验证handleTCPConn九步.md)（DialContext 的七次重试外层）、[规则引擎](2026-10-22-规则引擎从YAML字符串到Rule对象-parse拆包Match命中与no-resolve静默失效的坑.md)（match 决定用哪个出站）
- 相互：[mihomo 三个核心接口验证](2026-10-22-mihomo三个核心接口读懂-Metadata与Rule和ProxyAdapter及RuleMatchHelper惰性设计.md)（`IsL3Protocol`、SupportUOT、Unwrap 语义对照）、[UDP 全链路](2026-10-22-UDP全链路-哈希分片队列与NAT映射-SOCKS5-UDP-ASSOCIATE实测与透明代理对照.md)（`ListenPacketContext` 的调用方——第四节的 UoT 流最终由它开始发数据报）
- 阶段 7 将解析 `dialer.WithResolver(resolver.DirectHostResolver)` 里的 DNS 能力
- 源码：`adapter/outbound/{direct,trojan,anytls}.go`、`transport/trojan/trojan.go`（报文头 + UDP 帧）、`transport/anytls/client.go`（会话与 padding）、`component/dialer/`（实际握手的拨号器，不展开）

## 自测题

1. trojan 客户端发到服务端的首帧 56 字节是怎么算出来的？如果用 `sha256` 代替 `sha224` 会怎样？
2. trojan 出站的拨号（dialer.DialContext → TLS 握手 → 写头）发生在 `helper.ResolveIP()` 之前还是之后？这意味着 IP 类规则写在 CONNECT 链路前面会多付什么代价？
3. anytls 的「一条会话多目标」是谁在 TLS 层里把这些流切开来的？它每次新建会话走 `createOutboundTLSConnection`，首个包 padding 变长对什么有效？
4. trojan 与 anytls 的 UDP 都跑在 TCP 流上，但两者分帧各差哪些字段？trojan 的帧为什么要带 CRLF、超长 payload 拆分时每帧地址为什么必须重复？
5. 本机双实例实验为什么报「path is not subpath of home directory」？它和 SAFE_PATHS 是什么关系？
