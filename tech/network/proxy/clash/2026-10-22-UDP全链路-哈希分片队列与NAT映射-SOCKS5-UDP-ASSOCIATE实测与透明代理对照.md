---
title: UDP 全链路：哈希分片队列与目的 NAT 映射、SOCKS5 UDP ASSOCIATE 分帧实测、透明代理 TPROXY 对照
date: 2026-10-22
category: tech/network/proxy/clash
tags: [mihomo, 源码阅读, UDP, SOCKS5, TPROXY]
status: resolved
---

## 问题

阶段 2 起 tunnel 的讲解全部围绕 TCP：`HandleTCPConn` → 拨号 → 双向流拷贝。但 DNS 查询、QUIC、游戏这类流量走 UDP，而 UDP **没有连接**，tunnel 靠什么组织它？具体要拆：

1. 门面上只有一个 `HandleUDPPacket(entry)`，每包都进内核——没有「三次握手」可依赖，**同一会话的多包怎么归到一处、怎么保序？**
2. TCP 有 `metadata.Host` 判断，UDP 首包和后续包处理路径差别在哪？`ListenPacketContext` 一个 PacketConn 怎么同时承两个方向的包？
3. RFC 1928 的 **SOCKS5 UDP ASSOCIATE** 到底长什么样？客户端和代理怎么约定中继端口、数据报怎么分帧？（这条协议在阶段 4 只提过一句）
4. 透明代理场景（路由器网关流量镜像进内核）比 SOCKS 少了「客户端主动报名字」这一步，TPROXY 入站怎么拿原目的地址？

## 结论

**mihomo 把「无连接的 UDP」重组成会话**，关键在三层设计：

| 层 | 机制 | 代码位 |
| --- | --- | --- |
| 分片保序 | `MapHash(key) % worker数` 把**同一会话**的包固定到同一队列；worker = min(4, GOMAXPROCS) 个 goroutine | `tunnel.go:105-108` / `initUDP` |
| 会话句柄 | `natTable.GetOrCreate(key)`：每个 `src:port` 首次出现时**才会拨号**建 PacketConn；后续包直接塞进该会话的 sender 队列 | `tunnel.go:441` |
| 目的 NAT | 首包拨号后把「用户报的目标（可能是域名）」→ 真实 IP 记成双向映射，后续包**不再重复解析**就直接以真实 IP 发出；回包经过逆映射还原「用户印象里的源」 | `connection.go:8-72` |

**队列语义**：每队列缓冲 64 包（`queueCapacity`），**满了直接 `packet.Drop()` 不重试**——UDP 的语义就是尽力而为，积压反而放大延迟（`tunnel.go:110-114`）。会话级 sender 缓冲 128 包（`senderCapacity`）。

**跟 TCP 最本质的差别不是「有没有流」而是「方向怎么进同一会话」**：TCP 一条 conn 两端 io copy 就完事；UDP 上行包从 client → PacketConn.WriteTo（经目的 NAT 换真实 IP），下行包从 PacketConn 读出来 → 目的 IP 逆 NAT 还原 → `WriteBack` 回写客户端 socket——回程的「地址还原」是上行「地址替换」的镜像，两半合起来才叫 UDP 会话。

**SOCKS5 UDP ASSOCIATE 实测**：TCP 先握手拿下 **UDP 中继端口**（回 `05 00 00 01 7f000001 4608`），之后数据报按 `RSV(2)+FRG(1)+ATYP(1)+addr+port+payload` 分帧直接 UDP 发到这个端口。用 Python 标准库写了个最小客户端（`examples/socks_udp_assoc.py`）实测打通 DNS over proxy，内核日志打 `[UDP] 127.0.0.1:37600 --> 223.5.5.5:53 match Match using DIRECT`。

**透明代理 TPROXY 的对称点只有一个**——原目的地址的来源：SOCKS/HTTP 入站是客户端在自己的报头里报；TPROXY 是入站 listener 用 Linux 的 `getsockopts`（IP_TRANSPARENT + `recvmsg` 的 ancillary data）从**内核 OOB 数据**里拿——之后两端完全汇合到同一个 `HandleTCPConn / HandleUDPPacket`。也就是说无论入站协议怎么变，tunnel 收到的永远是同一个 `Metadata` 接口，这是 mihomo 分层最直观的好处。

## 详细分析

### 一、入口：HandleUDPPacket 的哈希分片

入口极短（`tunnel.go:102-114`），四行干完一件事：

```go
func (t tunnel) HandleUDPPacket(packet C.UDPPacket, metadata *C.Metadata) {
    udpInit.Do(initUDP)                      // 首包触发懒初始化 worker 池
    packetAdapter := C.NewPacketAdapter(packet, metadata)
    key := packetAdapter.Key()               // = packet.LocalAddr().String()  ← 源地址:源端口

    hash := utils.MapHash(key)
    queueNo := uint(hash) % uint(len(udpQueues))
    select {
    case udpQueues[queueNo] <- packetAdapter: // 缓冲 64，非阻塞
    default:
        packet.Drop()                         // 队满：直接丢，不做背压
    }
}
```

三个设计点逐个看：

1. **`key` 就是 SNAT 键**（`constant/adapters.go:307` `NewPacketAdapter`：`packet.LocalAddr().String()`），来自入站 listener，指「客户端那边的 `src ip:port`」。同一个客户端 socket 发出的包（到不同目的地的也算同一会话域）被归到同一队列，从此**天然按序处理**——保证后面的 natTable `GetOrCreate` 不会在并发下盲目建两个会话。
2. **worker 数 = min(4, GOMAXPROCS)**（`initUDP`）：UDP 场景多 worker 的收益重点是多客户端并发隔离，不是单流吞吐；队列间通过 hash 分片抗竞争，避免手写 shared queue 的锁或 CAS。
3. **队满即 Drop**：TCP 的队列（`tcpQueue` 也 64）满了会阻塞 tunnel 主循环，UDP 反之宁丢不堵——语义来自 UDP 本身：客户端自己有重传。这层语义和操作系统内核的 socket 缓冲区填满丢包完全一致，所以 mihomo 在这一层只需要透传。

### 二、handleUDPConn：首包拨号 + 后续包直接入会话队列

`processUDP` 是 worker 主体，每拿一个包走 `handleUDPConn`（`tunnel.go:417`），里面**按当前 key 是否已有 sender 分两条路**：

```go
key := packet.Key()
sender, loaded := natTable.GetOrCreate(key, func() C.PacketSender {
    sender := newPacketSender()
    if sniffingEnable && snifferDispatcher.Enable() {
        return snifferDispatcher.UDPSniff(packet, sender)   // 需要嗅探时包装
    }
    return sender
})
if !loaded {
    dial := func() (C.PacketConn, C.WriteBackProxy, error) {
        originMetadata := metadata
        metadata = metadata.Clone()
        _ = sender.DoSniff(metadata)             // 出站前嗅探（UDP 方向）
        _ = preHandleMetadata(metadata)          // DNS/fake-ip 反查等
        proxy, rule, err := resolveMetadata(metadata)  // 规则匹配（match()）
        dialMetadata := metadata.Pure()          // 保留目标字段，纯化 metadata
        ctx, cancel := context.WithTimeout(context.Background(), C.DefaultUDPTimeout)
        rawPc, err := retry(ctx, func(ctx context.Context) (C.PacketConn, error) {
            return proxy.ListenPacketContext(ctx, dialMetadata) // 出站 UDP
        }, ...)

        pc := statistic.NewUDPTracker(rawPc, statistic.DefaultManager, metadata, rule, 0, 0, true)
        sender.AddMapping(originMetadata, dialMetadata)  // ← 目的 NAT 双向表
        oAddrPort := dialMetadata.AddrPort()
        writeBackProxy := nat.NewWriteBackProxy(packet)
        go handleUDPToLocal(writeBackProxy, pc, sender, key, oAddrPort)  // 下行循环
        return pc, writeBackProxy, nil
    }
    go func() {
        pc, proxy, err := dial()
        if err != nil { sender.Close(); natTable.Delete(key); return }
        sender.Process(pc, proxy)
    }()
}
sender.Send(packet) // 非阻塞，塞进会话级 sender 队列
```

要点：

- **「首包才算拨号」判定**：`GetOrCreate` 返回 `loaded=?`——已有会话时所有后续包直接 `Send` 挤进 sender 队列等 `processPacket` 顺序处理，**不重复执行规则匹配和 DNS**。这就是 UDP 的「连接池」：一个客户端 socket ⇒ 一个 PacketConn。
- **拨号过程在独立 goroutine**：DNS 解析可能几百毫秒，若在 `processUDP` 同步等待，**同一客户端的后续包都会被堵**。所以 dial 异步进行；等待期间的包照样入 sender 队列（缓冲 128），拨号完成后 `Process` 循环开始消费——巧妙地靠队列天然排空欠账。
- **`sender.DoSniff`** 是嗅探插在 UDP 方向的同名钩子：阶段 2 讲过 TCP 的 sniffing，这里 UDP 的同构行为记为 DoSniff（默认关闭时它只是 no-op）。
- **拨号失败**：`sender.Close()` + `natTable.Delete(key)`——会话条目随失败一起撤掉，后面的包（神秘地重新触发 `GetOrCreate`，loaded=false）再走一遍完整 dial 路径。**所以失败不是永久的，每包重试**。
- **`statistic.NewUDPTracker`** 是和 TCP 同一个统计管理器入口，流量图 /traffic 看到的 UDP 曲线在这条管道上，不在 handleTCPConn 的 tracker 上。

### 三、packetSender 与「目的 NAT」映射

`connection.go:8-27` 定义 `packetSender`——**每个 UDP 会话一把**，核心就是两张同步字典：

```go
type packetSender struct {
    ctx    context.Context
    cancel context.CancelFunc
    ch     chan C.PacketAdapter            // 128 缓冲

    originToTarget  map[string]netip.Addr  // "originKey" → 真实目标 IP
    targetToOrigin  map[netip.Addr]netip.Addr  // 真实目标 IP → origin IP（回包还原用）
    mappingMutex    sync.RWMutex
}
```

**上行换地址**（`processPacket`）：

```go
targetAddr := s.originToTarget[metadata.String()]   // key = origin 包的 metadata.String()
if targetAddr.IsValid() {
    addr = net.UDPAddrFromAddrPort(netip.AddrPortFrom(targetAddr, metadata.DstPort))
} else {
    // 第一次：完整跑一遍 ResolveUDP（域名 → IP），再 AddMapping
    ...
    s.AddMapping(originMetadata, metadata)
}
_ = handleUDPToRemote(packet, pc, addr)   // pc.WriteTo(packet.Data(), addr)
```

**为什么需要这个表而不是每包重新 `ResolveUDP`**：规则匹配只在**首包**做一次（阶段 2 的语义），首包之后客户端可能继续发「写的是域名」的包到同一 `src:port`——如果不缓存「这串原名 ↔ 当时的解析结果」，后续每包都吃一次 DNS 调用；甚至首包本身就是 fake-ip 的 `198.18.x.x`（阶段 7 场景），转成真实 IP 后方向不变。存一张双向表就把这两类重复劳动都消掉了。

**下行还原地址**（`handleUDPToLocal`）：

```go
for {
    _ = pc.SetReadDeadline(time.Now().Add(udpTimeout))   // 每轮预刷新 60s
    data, put, from, err := pc.WaitReadFrom()             // 出站 PacketConn 的下行包
    ...
    fromAddrPort := fromUDPAddr.AddrPort()
    fromAddr := fromAddrPort.Addr().Unmap()
    // ↓ 关键：上游回包源地址 = 真实目标；得还原成客户端印象里的 origin
    fromAddr = sender.RestoreReadFrom(fromAddr).Unmap()
    fromAddrPort = netip.AddrPortFrom(fromAddr, fromAddrPort.Port())
    _, err = writeBack.WriteBack(data, net.UDPAddrFromAddrPort(fromAddrPort))
}
```

不还原的后果直观：客户端 `192.168.1.10:4444 → 8.8.8.8:53`，mihomo 上游按 `198.18.0.4` 或真实 IP 回包，若回包源地址是真实 DNS 的 IP 而客户端 socket 等在自己的 peer 上，回包会被**内核状态表**（若走 connected UDP socket）直接丢掉——这就是「代理回来的 UDP 不通」的常见坑。`RestoreReadFrom` 把答案镜像回目的 NAT 表，客户端才能对上号。

**超时回收**：`udpTimeout = 60s`（`tunnel.go:63`）。`handleUDPToRemote` 每发出一包、`handleUDPToLocal` 每读到一包都 `SetReadDeadline(now+60s)` 刷新；`handleUDPToLocal` 在 deadline 到点后 `WaitReadFrom` 返回 err，defer 里一次清干净——**会话 PacketConn、sender、natTable 条目**三个动作：

```go
defer func() {
    sender.Close()
    _ = pc.Close()
    closeAllLocalCoon(key)      // TPROXY 场景下绑定的本地回包 socket
    natTable.Delete(key)        // 下次包进来重新 GetOrCreate → 重新拨号
}()
```

这回答了第 1 个问题里另一半：「会话什么时候算结束」——UDP 没有 FIN，靠**静默 60 秒**作为会话终结的判定。它同时是 mihomo UDP 长连接会话泄漏排查时的一个时间锚点：`/connections` 里 UDP 条目的过期时间就是「最后一包 + 60s」。

### 四、SOCKS5 UDP ASSOCIATE 实验：把协议拆到字节

RFC 1928 第 7 节——UDP 前必须有一个 **TCP 会话**完成握手。逐字节实测（用 `examples/socks_udp_assoc.py` 打阶段 4 起 mixed 模式的 17994 端口）：

```text
① TCP 连接 17994，发送 05 01 00 (ver=5, 1 method, no-auth)
② 回 05 00 (ver=5, choosen=0 → 无需鉴权)
③ 发送 05 03 00 01 00 00 00 00 00 00  (ver=5, CMD=3=UDP ASSOCIATE, RSV=0, ATYP=1, BND.ADDR=0.0.0.0, BND.PORT=0)
④ 回 05 00 00 01 7f000001 4608
    └─ 中继端点 (127.0.0.1, 4608)：之后 UDP 数据报都发往这里
    └─ 07 00 也可能答 05 01 (general failure) —— 排错时先看这字节
```

之后**数据报不再走 TCP 会话**，直接 UDP 发到中继，格式如下面注释所示（`socks_udp_assoc.py:51-63` 原样抄），**回包同样分帧**：

```python
def udp_relay_sendto(relay, target_ip, target_port, payload):
    # RFC1928 分帧: RSV(2) FRG(1) ATYP(1) ADDR(PORT) payload
    ip = socket.inet_aton(target_ip)
    frame = b"\x00\x00\x00\x01" + ip + struct.pack(">H", target_port) + payload
    u.sendto(frame, relay)
    data, _ = u.recvfrom(65535)
    # 回包同样带 RSV(2)+FRG(1)+ATYP(1)+addr+port，全剥掉
    assert data[2] == 0       # FRG=0 单包
    atyp = data[3]
    addr_len = {1: 4, 3: 1 + data[4], 4: 16}.get(atyp)
    return data[4 + addr_len + 2:]   # ← 三次试到的偏移，见下面的坑
```

把一段 DNS 查询（`example.com` A 记录）打过去，那边内核日志立刻与「源码里那行」对上：

```text
INFO[...] [UDP] 127.0.0.1:37600 --> 223.5.5.5:53 match Match using DIRECT
INFO[...] [UDP] 127.0.0.1:37625 --> 223.5.5.5:53 match Match using DIRECT
```

**每一行 `[UDP]` 正好对应 `handleUDPToRemote` 的 `WriteTo`**（对应 `tunnel/connection.go:152`），源IP:源端口是 UDP 中继 socket 给客户端写回时的本地地址。`match Match using DIRECT` 是链上 `resolveMetadata` 后的规则命中日志，说明 UDP 和 TCP 在「规则匹配」这一步共享同一段代码——**阶段 5 的规则引擎直接把 UDP 流量「当成」TCP 来匹配**（同样的 Metadata，同样进 match()）。

实测解析回包、从 DNS answer 中拿到 `example.com -> ['172.66.147.243', '104.20.23.154']`——从「手工按字节拼 SOCKS5 帧」到「收到真实 DNS 应答」，这条链完整闭环。

**写这个实验客户端踩的三个坑**（每个都值得记，因为都是「协议比想象多一层」的具体出处）：

| 坑 | 现象 | 根因 |
| --- | --- | --- |
| `sendto(frame, relay)` 报 TypeError | relay 是个 string | SOCKS5 的 UDP 中继地址是 `(ip, port)` tuple，不报成 "host:port" 字符串 |
| 剥回包帧头剥到 payload 中间 | 解析 DNS 第一字节像随机数 | 回包帧头长度随 ATYP 变（域名为 `1 + data[4]`，IPv4 = 4），偏移是 `4 + addr_len + 2` 而非常数 8 |
| DNS RR 解包 `struct.unpack(">HHIH", ...)` 报接收字节数不对 | RR 头是 4 个值不是 5 个 | RR 头 = TYPE(2)+CLASS(2)+TTL(4)+RDLENGTH(2) 四值，写成五元是按 DNS 报文头记错了 |

（注意第二个坑还是「FRG」一个字段，也提示实验在**不分片**场景下是对的——一个 DNS 包远小于 65KB，如果要过 QUIC/H3，会把数据报拆 FRG 序列，那段逻辑这里故意没实现。）

### 五、透明代理 TPROXY 对照：入站的「目的地址来源」换了个口

透明代理是阶段 4 入站家族里最后一个没拆的，这段不写代码级实测（netns 复现 REDIRECT/TPROXY 单独一篇展开），只读码对照保证前面 4 节的「入站差异」说法正确。

**iptables 侧**（`listener/tproxy/tproxy_iptables.go:26-108`，由内核进程自动配置）：

```bash
# mangle 表 PREROUTING 打标 + TPROXY 重定向到内核监听端口（TCP 与 UDP 各一条）
iptables -t mangle -A mihomo_prerouting -p tcp -j TPROXY --on-port 17995 --tproxy-mark 0x162/0x162
iptables -t mangle -A mihomo_prerouting -p udp -j TPROXY --on-port 17995 --tproxy-mark 0x162/0x162
# 可选：DNS 重定向到 mihomo DNS 端口（nat 表）
iptables -t nat -I PREROUTING ... -p udp --dport 53 -j REDIRECT --to <dnsPort>
```

**listener 侧**（`listener/tproxy/tproxy.go:36-41` + `udp_linux.go:99` `getOrigDst`）：

```go
func (l *Listener) handleTProxy(conn net.Conn, tunnel C.Tunnel, ...) {
    target := conn.LocalAddr()      // ← TPROXY 套接字的本地地址就是真实目的
    tunnel.HandleTCPConn(inbound.NewSocket(target, conn, C.TPROXY, additions...))
}
```

TCP 方向是 `getsockopt(SO_ORIGINAL_DST)`；UDP 方向更特殊，包走 `recvmsg` 的 ancillary data（OOB）里的 `IP_ORIGINAL_DST`——`getOrigDst(oob)` 就是干这个的。**和 SOCKS 入站相比，唯一差别是 `target` 从哪拿：** SOCKS 是客户端在报头里自报家门，TPROXY 是从内核 OOB 里查账。

之后可读 ` packet.go:55` `createOrGetLocalConn`——透明入站的 UDP 回包场景：`natTable.GetForLocalConn(local, remote)` 从 tunnel 的 NAT 表反查已建 socket，保证**回包从和入包同一个本地端口写回**，否则网关式的 UDP 客户端收不到。也就是说 `natTable` 不只是 tunnel 内的会话映射，还被 TPROXY 入站**借来复用 socket**——这里正是「tunnel 的 NAT 表被入站层反向查询」这一接口（`tunnel.NatTable()`，`tunnel.go:115`）的意义。

**一张表把几类入站的 UDP 通道摆齐**：

| 入站类型 | 客户端怎么报名字 | 回包通道 |
| --- | --- | --- |
| SOCKS5 UDP ASSOCIATE | TCP 握手拿 UDP 中继端口，数据报自报目的 | 中继 socket 分帧写回 |
| TPROXY (透明) | 内核 OOB 携带原目的 | `natTable` 找到同一本地 socket 写回 |
| mixed (HTTP/SOCKS TCP-only) | HTTP CONNECT / SOCKS5 CONNECT 只支持 TCP | — |

### 数据流小结

```text
                            客户端侧
socks5 TCP 握手(CMD=3) → relay端口          tproxy: 内核 TPROXY → listener
        │ (UDP 数据报 RSV/FRG/ATYP/addr)         │ (OOB 携带原目的)
        ▼                                        │
HandleUDPPacket (tunnel.go:102)
  key = LocalAddr().String()  ── MapHash % workers ──► 同一会话同队列（保序）
        │
        ▼  processUDP(worker) → handleUDPConn (tunnel.go:417)
     preHandleMetadata(克隆预检) → natTable.GetOrCreate(key)
        ├ first packet:  DoSniff → preHandle → resolveMetadata(规则!) → retry(ListenPacketContext)
        │                → statistic.NewUDPTracker → sender.AddMapping(目的NAT双写)
        │                → go handleUDPToLocal(下行循环) → sender.Process(pc, proxy)
        └ 后续 packet:   sender.Send(非阻塞, 队满 Drop)

      上行 packetSender.processPacket: chan(128) → originToTarget 换地址 → pc.WriteTo
                                          │ handleUDPToRemote: 刷新 60s ReadDeadline
      下行 handleUDPToLocal: pc.WaitReadFrom → RestoreReadFrom 逆 NAT → writeBack.WriteBack
                                │ 静默 60s → defer { sender.Close; pc.Close; natTable.Delete }
```

## 参考资料

- 前置：[一条 TCP 连接在 tunnel 里的生命周期](../2026-10-22-一条TCP连接在tunnel里的生命周期-插桩验证handleTCPConn九步.md)（resolveMetadata / preHandleMetadata 的 TCP 侧原貌——本篇的 UDP 是它的镜像；`processUDP` 和 TCP 的队列是同代的第 37/181 行两个常量）、[入站 listener 如何把 TCP 连接变成 Metadata](../2026-10-22-入站listener-如何把TCP连接变成Metadata-mixed协议探测与HTTP-SOCKS入站对照.md)（mixed / 各类型入站如何「报到」）
- 相互：[DNS 模块与 fake-ip](../2026-10-22-DNS模块与fake-ip-中间件链与双上游并发和fake-ip池反查还原.md)（DNS 明文 UDP 是本篇所有实测包的载荷）、[出站与协议精读](../2026-10-22-出站与协议精读-本机双实例打通trojan全链路-direct与trojan与anytls逐层对照.md)（`proxy.ListenPacketContext` 对每个出站协议有各自的 UDP 实现——trojan 的在 `adapter/outbound/trojan.go:238` 的 `ListenPacketContext`，不在 `transport/trojan` 目录）
- 后续：[TUN 与 sing_tun](2026-10-22-TUN与sing_tun-IP包到Metadata的三栈对照-gvisor与system实测-auto-route与TPROXY关系.md)（本篇的 TPROXY 对照之外，TUN 这条更主流的透明路径；UDP 数据报最终汇入同一段 `handleUDPConn`）
- 源码：`tunnel/tunnel.go:36-44,63`（队列与超时常量）、`tunnel/tunnel.go:83-114`（initUDP worker 池 + HandleUDPPacket 分片）、`tunnel/tunnel.go:411-467`（processUDP → handleUDPConn 首包拨号全路径）、`tunnel/connection.go:8-72`（packetSender / 目的 NAT 双表）、`tunnel/connection.go:104-160`（Process/Send/dropAll/Send 队满语义）、`tunnel/connection.go:152-190`（handleUDPToRemote 的回包 deadline 刷新 + handleUDPToLocal 下行还原）、`constant/adapters.go:295-315`（PacketAdapter.Key = SNAT 键）、`listener/tproxy/{tproxy_iptables,tproxy,udp_linux,packet}.go`（iptables 规则生成 + OOB 取原目的 + NAT 复用 socket）
- 示例：`examples/socks_udp_assoc.py`（本篇实验客户端：握手 + 分帧 + 极简 DNS 解析三合一）

## 自测题

1. `HandleUDPPacket` 里 `key` 是什么内容？为什么用 hash % workers 而不是「全局一把锁谁先抢到谁处理」——保序靠哪一句保证？
2. `natTable.GetOrCreate(key)` 返回 `loaded=true` 时，这个包跳过了哪些步骤（DNS 解析、规则匹配还在队列里吗）？「UDP 会话」的结束时机在源码上由哪两个统一动作决定？
3. `packetSender.originToTarget` 这个「目的 NAT」映射，是为了消除什么重复劳动？回包侧 `RestoreReadFrom` 若不还原，客户端看到的现象是什么（用「广播型 UDP 响应单发」的例子说明）？
4. RFC 1928 的 UDP 帧里 `FRG（FRAGNO）` 字段是干什么的？为什么 DNS 实验里恒为 0 却不能塞进代码，RFC 为什么允许 MTU 限制？
5. TPROXY 透明入站拿「原目的地址」用的是哪个系统设施（不同于 SOCKS 的「客户端自报」），它怎么保证 UDP 的**回包从同一个本地 socket** 写回网关客户端？
