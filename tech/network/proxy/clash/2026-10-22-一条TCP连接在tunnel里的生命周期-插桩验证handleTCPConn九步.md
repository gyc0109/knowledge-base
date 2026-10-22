---
title: 一条 TCP 连接在 tunnel 里的生命周期：handleTCPConn 插桩实测，fake-ip 反查与规则匹配的落地顺序
date: 2026-10-22
category: tech/network/proxy/clash
tags: [mihomo, 源码阅读, tunnel, fake-ip, UDP]
status: resolved
---

## 问题

阶段 1 确认了「配置 → ApplyConfig → tunnel.UpdateProxies/UpdateRules」，这些被分发的对象进 tunnel 后怎么被消费？一条连接从入站递进来的那一刻，到字节双向搬运，中间每一步在 `tunnel/` 里确切发生在哪？旧版导读写了 `tunnel/dispatcher.go`、`tunnel/tcp.go`——在 v1.19.33 里真的存在吗？

此外有两个常被记住却没验证过的说法：**fake-ip 的「域名还原」是不是发生在规则匹配之前**？**UDP 是不是没有独立「队列」而是直接调用**？

## 结论

**v1.19.33 `tunnel/` 只有 7 个文件，没有 dispatcher.go/tcp.go**——调度逻辑已经收进 `tunnel/tunnel.go`（761 行，含 match/resolveMetadata/retry），非队列直接调用，旧版导读已改正。一条 TCP 连接在 `handleTCPConn` 里走九步：

```text
① HandleTCPConn（入站直接调用，无队列）
② metadata.Valid() + fixMetadata（Unmap IPv4-mapped、Host 是 IP 时搬家）
③ preHandleMetadata（fake-ip 反查把 DstIP 还原成 Host，fake-ip 段确认后清空 DstIP）
④ 嗅探（snifferDispatcher.TCPSniff，③失败时给机会还回域名）
⑤ resolveMetadata → match()（规则匹配、Pass/Rematch 解包、UDP 支持过滤；Direct/Global 模式跳过匹配）
⑥ hosts 表命中或规则需要时 ResolveIP（RuleMatchHelper.ResolveIP 惰性触发 DNS）
⑦ retry 包装的 DialContext（最多 10 次，慢退避；首包读出后补写到远端减少往返）
⑧ statistic.NewTCPTracker 包一层（速度/流量统计给 /connections）
⑨ handleSocket → N.Relay 双向搬运
```

**插桩实测**（给 tunnel.go 加 3 条 `[LAB]` 日志重编 binary）：`step1 enter` → `[DNS] resolve example.com` → `step2 rule matched` → `step3 dial done → [TCP] ... match Match using DIRECT`，与上面九步逐一对上。fake-ip 场景下 socks5h 与「直连 fake-ip 198.18.0.4」两条路径的内核日志都得出同一个域名，**证明反查发生在 ③ 规则匹配之前**。

## 详细分析

### 一、先修正一个旧认知：没有 dispatcher

v1.19.33 `tunnel/` 目录实测：

```text
tunnel.go          761 行（调度心脏：handleTCPConn / handleUDPConn / match / resolveMetadata / retry）
connection.go       223 行（packetSender NAT 映射 + handleUDPToRemote/ToLocal + handleSocket）
dns_dialer.go       190 行（DNS 模块专用拨号器，走同一套 resolveMetadata）
statistic/          tracker.go（TCP/UDP 统计包裹）
tunnelStatus.go 等 4 个小文件
```

旧版架构里 dispatcher 包一层接口来调度规则和连接队列——现在退化成：

- **listener 直接调 `Tunnel.HandleTCPConn(net.Conn, metadata)`**（`tunnel.go:80`），不走 chan；
- 兼容老调用方还保留 `TCPIn()` / `UDPIn()` 两个函数（`tunnel.go:165-189`），但注释已经标 **Deprecated: using Tunnel instead**；
- 匹配函数 `match()` 是简单 for 循环，靠 `C.RuleMatchHelper` 回调拿到「需要时才Resolve IP、才查进程」的懒初始化行为。

读码的意义：**不需要理解什么「调度器组件」**，只要盯住 `handleTCPConn` 一个函数。

### 二、九步逐段附源码行号（v1.19.33, tunnel.go）

| 步 | 函数/位置 | 关键点 |
| --- | --- | --- |
| ① | `tunnel.go:80-83` | 入站直接调用，connCtx 包装 Conn+Metadata |
| ② | `tunnel.go:275-283` fixMetadata | `DstIP.Unmap()`（IPv4-mapped IPv6 换成 v4 形式）+ Host 若是 IP 字符串搬进 DstIP |
| ③ | `tunnel.go:289-315` preHandleMetadata | **fake-ip 反查**在这步。反查命中且确实是 fake-ip（`resolver.IsFakeIP`）→ `DstIP = netip.Addr{}`（清空）+ DNSMode=DNSFakeIP；redir-host 命中则 DstIP 换成真实 IP |
| ④ | `tunnel.go:527-534` 嗅探 | ③失败（fake-ip 反查 miss）还有一次 TCPSniff 机会通过 SNI/HTTP Host 拿域名 |
| ⑤ | `tunnel.go:317-411` resolveMetadata | mode=Direct/Global 直接取 proxies["DIRECT"]/["GLOBAL"]；Rule 模式走 `match()` |
| ⑥ | `tunnel.go:336-350` RuleMatchHelper | 规则引擎调 `helper.ResolveIP` 时才真正发 DNS 查询（日志 `[DNS] resolve %s --> %s`） |
| ⑦ | `tunnel.go:739-760` retry | 最多 10 次 + `slowdown` 退避；DNS 各种 NotFound/Invalid 版本直接短路径退出 |
| ⑧ | `tunnel.go:615` statistic.NewTCPTracker | /connections API 看到的速率、上下行计数都在这层结构 |
| ⑨ | `connection.go:220-222` | `N.Relay(inbound, outbound)` 两个方向各一个 goroutine |

### 三、fake-ip 反查（实测证据）

**实验 1 全凭域名通路**（socks5h，客户端把域名原样给内核）：

```text
kernel: [TCP] 127.0.0.1:33560 --> example.com:80 match Match using DIRECT
```

**实验 2 客户端给的是 fake-ip 198.18.0.4**（模拟 TUN/透明代理场景）：

```text
内核侧：[TCP] 127.0.0.1:47238 --> example.com:80 match Match using DIRECT
```

**注意内核日志里打的是 `example.com`，不是 `198.18.0.4`**——说明 ③ preHandleMetadata 反查已把 DstIP 还原成 Host，按目标域名匹配而不是 fake-ip。多次连同一个域名会看到 fake-ip 池子复用同一地址（之前 dig 是 198.18.0.4）。

而 DNS 记录丢失时（如重启后 cache.db 删了）会直接报 `fake DNS record %s missing`（`tunnel.go:307`）——这就是 ShellCrash 排错笔记里说的「fakeip 池子重置导致旧 IP 不可解析」的源码出处。

### 四、UDP 路径：hash 分片 + PacketSender

UDP 不走 handleTCPConn，而是：

```text
HandleUDPPacket (tunnel.go:99-113)
  ├─ udpInit.Do(initUDP)               首包才启动 worker（数量 = max(4, GOMAXPROCS)）
  ├─ packetAdapter := NewPacketAdapter  按 (src,dst,srcPort...)=Key 的会话抽象
  ├─ queueNo = hash(Key) % len(udpQueues)  同一会话固定分到同一个队列（包序有序）
  └─ select { queue <- packet; default: packet.Drop() }   队列满→丢包（非阻塞）
```

每个队列一个 `processUDP` loop → `handleUDPConn`：

- **natTable.GetOrCreate(key, ...)**——同一五元组的会话只在首个包时拨号（`handleUDPConn` 拨号逻辑仅在 `!loaded` 分支里），后续包走已达的 PacketSender；
- **packetSender.Process()**（connection.go:104-116）从 `sender.ch` 逐包发到远端 PacketConn，同时维护 `originToTarget`/`targetToOrigin` 双向 NAT 映射（fake-ip → 真实 IP 的还原在 RestoreReadFrom 里）；
- 回程 `handleUDPToLocal` 循环 `WaitReadFrom` + `RestoreReadFrom` + `WriteBack`；**udpTimeout（默认 60s）每次收/发包都重置**，超时即 sender.Close + natTable.Delete（connection.go:168-208）。

UDP 丢包三条路径齐了：队列满（tunnel.go:110-111）、会话超过 60s 没包、目标 DstIP 无效（connection.go:94-97）。TUN/游戏不支持/卡顿时优先在这三处找原因。

### 五、dns_dialer.go：DNS 自己也走 tunnel

`dns_dialer.go` 是 dns 模块**仅有的反向依赖入口**，特点是 metadata `Type=C.INNER`：

- `respect-rules: true`（`DnsRespectRules` 常量 → 对应配置 `#RULES`）时调用**同一个 resolveMetadata**按规则选 proxy，DNS 上游查询也遵守流量规则；
- 指定出口节点名时（`#代理名` 后缀）取 `Proxies()[proxyName]`；是网卡名时走 `dialer.WithInterface(proxyName)` 绑网卡直连；
- TCP 且是「L3 协议」（Trojan/anytls 等）时候**人为先解析域名再发**，拿 IP 当 payload——避免「目标域名进协议报文，服务器侧又用同一个 DNS 解析」造成回环（`dns_dialer.go:87-96`）。

这是理解「为什么 DNS 上游必须和业务流量串行解决」的关键：**内核所有出站能力归 adapter，DNS 模块只是 adapter 的一个特殊客户**。

### 数据流小结

```text
listener/（阶段 4 要看）  ──HandleTCPConn──▶  tunnel.handleTCPConn
                                            │ fake-ip 反查(③) → 嗅探(④) → 规则(⑤)
                                            │ 需要 IP 时 helper.ResolveIP 才发 DNS(⑥)
                                            ▼
                                     adapter.DialContext（阶段 6 要看）
                                            │ statistic 包一层 → /connections
                                            ▼
                                     handleSocket = N.Relay（双向搬运，直到任一端关闭）
```

## 参考资料

- 前置：[配置如何变成内核状态](../2026-10-22-配置如何变成内核状态-main.go到executor.ApplyConfig的启动链.md)（updateProxies/updateRules 把数据送进 tunnel 的入口）
- 相互：[mihomo 内核源码导读](../2026-10-22-mihomo内核源码导读-从启动到一条连接走完.md)（本篇已按 v1.19.33 实测修订 dispatcher 相关段落）
- fake-ip 反查在生产环境翻车的案例：[ShellCrash DNS 覆写排查](../2026-10-22-ShellCrash-DNS覆写覆盖订阅DNS-节点全部超时的排查与修复.md)
- 后续：tunnel 拿到的 C.Proxy / C.Rule 接口究竟长什么样 → 阶段 3 `constant/`
- 插桩 patch 位置：`mihomo/tunnel/tunnel.go`（handleTCPConn 三处 `[LAB]` 日志），构建命令 `go build -o /tmp/mihomo-lab-dbg .`

## 自测题

1. 为什么 v1.19.33 里找不到 `tunnel/dispatcher.go`？现在「按 metadata 选 proxy」的函数名是什么？在哪个文件？
2. `curl -x socks5://127.0.0.1:7890 http://198.18.0.4` 内核日志却显示 `example.com:80`——是哪一步、哪个函数把 fake-ip 还原成域名的？
3. UDP 同一 会话的两个包是怎么保证从不乱序的？队列满了包会怎么样？
4. `respect-rules: true` 时 DNS 上游流量怎么选出站？靠的是 tunnel 里哪个共用函数？
5. `retry` 的 10 次重试是均等间隔吗？哪些错误不会触发重试？
