---
title: TUN 与 sing_tun：/dev/net/tun 的 IP 包如何变成 Metadata、mips/gvisor/system/mixed 四栈对照、DNS 劫持与 auto-route 和 TPROXY 的关系
date: 2026-10-22
category: tech/network/proxy/clash
tags: [mihomo, 源码阅读, TUN, sing-tun, 透明代理]
status: resolved
---

## 问题

阶段 10 补完 UDP 与 TPROXY 时，TUN 只提了一句「另行展开」。TUN 是路由器/桌面客户端最常见的入站方式，但它的入口和前面所有入站都不一样——**进来的不是 TCP 连接，是一整包 IP 数据报**。要拆的问题：

1. `/dev/net/tun` 交上来的是裸 IP 包，谁负责把它拼回「TCP 流 / UDP 报文」，又在哪一步变成 tunnel 认识的 `Metadata`？
2. `stack: mips / gvisor / system / mixed` 四个值到底差在哪？为什么默认构建下 `gvisor` 会直接启动失败？
3. `auto-route` 和 `auto-redirect` 打开后内核里多了什么？它们和阶段 10 读的 TPROXY 是同一个东西吗？
4. `dns-hijack` 是怎么做到「不管 DNS 发往哪个 IP 都被接管」的？TUN 模式为什么几乎总要开它？

## 结论

**TUN 是 L3 入站，但出口和别的入站完全相同**：sing-tun 的 stack 把 IP 包重组为 TCP 连接或 UDP 报文后，经 `listener/sing` 的 `ListenerHandler` 调 `tunnel.HandleTCPConn` / `HandleUDPPacket`，`Metadata.Type = C.TUN`——**从这一行往后，TUN 流量和 SOCKS、TPROXY 流量走同一段代码**（阶段 2 的九步、阶段 5 的规则、阶段 10 的 UDP 会话全部复用）。

**四个 stack 的定位**（`sing-tun/stack.go` 的 `NewStack` 分发）：

| stack | TCP | UDP | 构建条件 | 实测特征 |
| --- | --- | --- | --- | --- |
| `mips`（配置默认） | metacubex 自研 mipstack，用户态 | 同左 | 无需 tag，永远可用 | — |
| `gvisor` | gvisor netstack，纯用户态 | 同左 | **必须 `-tags with_gvisor`** | `ss -tlnp` 在 TUN 地址上**没有任何监听 socket** |
| `system` | **真实内核 TCP 栈**（在 TUN 地址上开监听 + 用户态 NAT 改写） | sing-tun 自己转发 | 无需 tag | `ss` 能看到 `198.18.0.1:<随机端口>` 的 LISTEN |
| `mixed` | 复用 system | 复用 gvisor | 随 `with_gvisor` | TCP 像 system、UDP 像 gvisor |

**`gvisor` 不是默认能力**：不带 tag 编译时 `stack_gvisor_stub.go`（`//go:build !with_gvisor`）提供的是一个只会报错的桩。实测启动报错原文：

```text
Start TUN listening error: gVisor is not included in this build, rebuild with -tags with_gvisor
```

重新 `go build -tags with_gvisor` 后 `-v` 输出 `Use tags: with_gvisor`，同一份配置立刻启动成功。

**实验（不劫持默认路由的保守做法）**：`auto-route: false` 时 mihomo 完全不碰系统路由表，手工 `ip route add <目标>/32 dev tunlab` 就能把指定流量送进 TUN。gvisor 与 system 两个栈都实测打通：`dig @8.8.8.8` 被 `dns-hijack` 劫持并正确应答，`curl` 走 `[TCP] 198.18.0.1:xxxxx --> 172.66.147.243:80 match Match using DIRECT` 拿到 200。**必须配 `interface-name: <物理网卡>`**，否则 DIRECT 出站去连「已被路由进 tun 的目标」会自己绕回 TUN——这就是真实部署里 `auto-detect-interface` 存在的意义。

**`auto-route` 和 `auto-redirect` 不是 TPROXY，是「TUN + 自动路由/自动标记」**：`auto-route` 让 sing-tun 往系统路由表里批量添加「目标 → tun」条目（iproute2 默认 table `2022`、rule `9000`）；`auto-redirect` 在此基础上用 nftables/iptables 的 fwmark（默认 `0x2023` / `0x2024`）把**本机进程**发出的流量也兜住（否则本机出站不会经过路由表选路）。阶段 10 的 TPROXY 是「没有 TUN 的透明」——用 mangle 表把包重定向到本地监听端口；两者最终都只是为了把流量交给同一套 tunnel 逻辑。

**`dns-hijack: [0.0.0.0:53]`** 的判定在 `sing_tun/dns.go` 的 `ShouldHijackDns`：地址是 `0.0.0.0`（unspecified）时**只要目标端口是 53 就劫持**，与目标 IP 无关。命中后 TCP 走 `resolver.RelayDnsConn`、UDP 走 `relayDnsPacket`，直接进 mihomo 内部 resolver——实测 `dig @8.8.8.8 example.com` 打出 `[DNS] hijack udp:8.8.8.8:53 from 198.18.0.1:xxxxx`，随后由配置里的 `223.5.5.5` 应答。没有这一条，客户端发往任意公共 DNS 的查询都会真的发到公网，fake-ip 体系也就接不上。

## 详细分析

### 一、启动链：`tun:` 配置变成设备 + stack

```
listener.ReCreateTun (listener/listener.go:528)
  └─ sing_tun.New(options LC.Tun, tunnel)          (listener/sing_tun/server.go:139)
       ├─ 设备名：显式 device 就用；否则 CalculateInterfaceName("Meta") → tun0/tun1…
       ├─ 地址：config.go parseTun 给的 Inet4Address
       │    └─ 默认 = fake-ip 段（198.18.0.1/16）再 mask 成 /30 —— system 栈要求「前缀里还有下一个地址」
       ├─ dns-hijack → DnsAddrPorts；每个接口地址的 Next():53 也被加进去（如 198.18.0.2:53）
       ├─ tunNew(tunOptions)  → 创建/配置 TUN 设备（此处 auto-route 的条目也是它加的）
       ├─ tun.NewStack(strings.ToLower(stack), stackOptions)   (server.go:512)
       └─ tunStack.Start()
```

几个默认值都是实测对得上的：

- **MTU 默认 9000**（`server.go`：`if tunMTU == 0 { tunMTU = 9000 }`），日志尾巴能看到 `mtu: 9000`；
- 接口地址默认 `198.18.0.1/30`（日志 `tunlab([198.18.0.1/30],[])`）——**在 fake-ip 网段里**，所以 `skipPingForwardingByAddr` 对 fake-ip 地址直接跳过 ICMP 转发；
- `DNSMode` 为空时走 native；日志 `dns mode:` 后为空正是这个默认。

### 二、四个 stack：用户态重组 vs 内核 TCP 栈

`sing-tun/stack.go` 的 `NewStack` 一目了然：

```go
switch stack {
case "", "mips":   return NewMipstack(options)
case "gvisor":     return NewGVisor(options)
case "mixed":      return NewMixed(options)     // 需要 with_gvisor
case "system":     return NewSystem(options)
default:           return nil, E.New("unknown stack: ", stack)
}
```

配置默认值是 `C.TunMips`（`config/config.go` 的默认 `RawTun.Stack: C.TunMips`）。

**`system` 栈的做法最值得读**（`sing-tun/stack_system.go`），因为它解释了「为什么 TUN 也能用上内核 TCP」：

```go
// Start() 里先在 TUN 地址上开一个真实的 TCP 监听（端口 0 = 随机）
tcpListener, err = listener.Listen(s.ctx, "tcp4", "198.18.0.1:0")
s.tcpPort = ...
go s.acceptLoop(tcpListener, s.tcpNat4)

// tunLoop 读 /dev/net/tun 的 IP 包，首包做一次用户态 NAT：
natPort, err := s.tcpNat4.Lookup(source, destination)
rewriteIPv4TCP(..., s.inet4NextAddress, natPort, true,      // 新源 = 198.18.0.2:随机
                    s.inet4Address, s.tcpPort, true)        // 新目的 = 198.18.0.1:监听端口
// 改写后的包写回 tun → 内核网络栈把它当普通本地连接接住 → accept()
// acceptLoop 用 LookupBack(localPort) 找回原始 target，再交给 handler.NewConnection
```

所以 `system` 栈 = **用户态只做「首包 SNAT 改写」，TCP 状态机完全交给内核**；UDP 没有连接状态可借，sing-tun 自己转发。`mixed` 就是「TCP 用 system、UDP 用 gvisor」的组合（`stack_mixed.go`：`System.Start()` + gvisor endpoint 的 UDP handler）。

**实测可观测差异**（同一份配置只改 stack）：

```text
# stack: gvisor
$ ss -tlnp | grep 198.18.0.1
（空——纯用户态，内核里没有监听 socket）

# stack: system
$ ss -tlnp | grep 198.18.0.1
LISTEN 0 4096 198.18.0.1:41021 0.0.0.0:* users:(("mihomo-lab-gvis",pid=3670,fd=11))
```

这个差异直接对应源码里的两条路径：gvisor 自己维护 TCP 状态机；system 借内核的，因此在 TUN 地址上真有 socket。

### 三、从 IP 包到 Metadata：`listener/sing` 的桥

`sing_tun` 只负责「配置设备 + 起 stack」，真正把 stack 事件翻译成 tunnel 调用的是 `listener/sing`（TUN 与 sing-box 系入站共用）：

```go
// listener/sing/sing.go
func (h *ListenerHandler) NewConnection(ctx, conn net.Conn, metadata M.Metadata) error {
    cMetadata := &C.Metadata{ NetWork: C.TCP, Type: h.Type }   // Type = C.TUN
    ...
    inbound.ApplyAdditions(cMetadata, inbound.WithDstAddr(...), inbound.WithSrcAddr(...), inbound.WithInAddr(conn.LocalAddr()))
    h.Tunnel.HandleTCPConn(conn, cMetadata)     // ← 从这里开始和 SOCKS 入站完全同路
}

func (h *ListenerHandler) NewPacket(...) {       // UDP 每包一次
    cPacket := &packet{ writer: ..., rAddr: metadata.Source.UDPAddr(), buff: buffer }
    if h.Type != C.TUN {                          // TUN 不加自定义 SNAT 键
        cPacket.rAddr = N.NewCustomAddr(h.Type.String(), connID, cPacket.rAddr)
    }
    h.handlePacket(ctx, cPacket, metadata.Source, metadata.Destination)  // → Tunnel.HandleUDPPacket
}
```

两个细节：

1. **TCP 的 `conn` 是 stack 给的真流**（gvisor 的虚拟连接 / system 栈 accept 出来的内核连接），后面 tunnel 的双向 io copy 原样复用——TUN 不需要任何特殊处理。
2. **UDP 的 SNAT 键**：`packet.LocalAddr()` 返回 `rAddr`。TUN 场景它就是 IP 包里客户端真实的 `源IP:源端口`；非 TUN 场景（socks/tproxy 之类多客户端共用监听）才需要 `NewCustomAddr(handlerId:key)` 合成一个——阶段 10 `HandleUDPPacket` 里 `key = packet.LocalAddr().String()` 分片，TUN 下分的正是客户端 socket。这也解释了 `if h.Type != C.TUN` 那个反向判断。

实测里阶段 2 的插桩行原样出现，只是 `type` 变成了 `Tun`：

```text
DEBU [LAB] step1 enter handleTCPConn network=tcp type=Tun dnsMode=normal src=198.18.0.1:43922 dst=172.66.147.243:80
INFO [TCP] 198.18.0.1:43922 --> 172.66.147.243:80 match Match using DIRECT
```

### 四、DNS 劫持：为什么「任意 IP 的 53」都能接管

`sing_tun/dns.go`：

```go
func (h *ListenerHandler) ShouldHijackDns(targetAddr netip.AddrPort) bool {
    for _, addrPort := range h.DnsAddrPorts {
        if addrPort == targetAddr || (addrPort.Addr().IsUnspecified() && targetAddr.Port() == 53) {
            return true          // ← 0.0.0.0:53 = 任何目标 IP，只要端口 53
        }
    }
    return false
}
```

`h.DnsAddrPorts` 来自两处：配置的 `dns-hijack:` 列表，以及**每个接口地址的下一个地址 :53**（`server.go` 里给每个 `Inet4Address` 加 `Addr().Next()` 的 53 端口，并 `resolver.AddSystemDnsBlacklist(...)` 防止把 TUN 自己的 DNS 地址当上游）。

命中后的分流：

| 协议 | 处理 | 日志 |
| --- | --- | --- |
| TCP :53 | `resolver.RelayDnsConn(ctx, conn, ...)` | `[DNS] hijack tcp:<目标>` |
| UDP :53 | goroutine `relayDnsPacket(...)` 直接进 resolver | `[DNS] hijack udp:<目标> from <源>` |

**实测**（`dns-hijack: [0.0.0.0:53]`，DNS 发往 8.8.8.8）：

```text
[DNS] hijack udp:8.8.8.8:53 from 198.18.0.1:45108
[DNS] resolve example.com A from udp://223.5.5.5:53
[DNS] example.com --> [104.20.23.154 172.66.147.243] A from udp://223.5.5.5:53
```

第一条证明「目的 IP 不参与判定」，第二条证明 resolver 用的是配置里的 nameserver——TUN 场景的 DNS 闭环就是这两步。

### 五、auto-route / auto-redirect 与 TPROXY 的定位

`auto-route: false` 的实验中 mihomo 完全没碰路由表，流量靠手工 `/32` 路由送进来。打开 `auto-route` 后 sing-tun 改成**自己批量写路由**：

| 配置 | 内核侧动作 | 目的 |
| --- | --- | --- |
| `auto-route: true` | 在指定路由表（默认 table `2022`、rule `9000`）里添加「目标网段 → tun」 | 让系统按目标选路时自动进 TUN |
| `auto-redirect: true` | 额外用 nftables（或 iptables）按 fwmark `0x2023`/`0x2024` 标记并重定向 | 把**本机进程主动发出**的流量也兜住；依赖 auto-route（源码里直接报 `` `auto-route` is required by `auto-redirect` ``） |
| 阶段 10 的 TPROXY | mangle 表 `TPROXY --on-port` + fwmark，无 TUN 设备 | 网关模式下「不建 TUN 的透明」 |

三者是**同一目的的三条实现路径**：都是把「用户本来要直连的流量」改道交给 tunnel。TUN 的好处是跨平台（Linux/macOS/Windows 都有设备接口，Windows 用 wintun），TPROXY 只在 Linux netfilter 上存在。

**`auto-route` 实测**（`stack: system`、`interface-name: ens17`、`route-address: [172.66.147.243/32]` 只接管一个测试 IP，不劫持默认路由）：

```text
# 启动后（auto-route 写进内核的三样东西）
$ ip rule show | grep -E '9000|9002'
9000:   from all to 198.18.0.0/30 lookup 2022          ← auto-redirect 的兜底规则位
9002:   not from all iif lo lookup 2022                ← 本机进程发出的流量也查 table 2022
9002:   from 0.0.0.0 iif lo lookup 2022
9002:   from 198.18.0.0/30 iif lo lookup 2022

$ ip route show table 2022
172.66.147.243 via 198.18.0.2 dev tunlab2              ← 只有 route-address 里那一个 /32

$ curl -I http://172.66.147.243/ -H 'Host: example.com'        # 未加任何手工路由
HTTP/1.1 200 OK
INFO [TCP] 198.18.0.1:51712 --> 172.66.147.243:80 match Match using DIRECT

$ curl -I http://104.20.23.154/ -H 'Host: example.com'         # 同一域名另一个 IP，不在 route-address
HTTP/1.1 200 OK                                        # 200 但不产生 [TCP] 日志 —— 没进 TUN

# 停止进程后
$ ip rule show | grep -E '9000|9002'    → 空
$ ip route show table 2022              → 空
$ ip link show tunlab2                  → Device does not exist
```

三处对应关系：**网关地址 `198.18.0.2`** 正是 TUN 接口地址（`198.18.0.1`）的下一个地址，也是 `dns-hijack` 自动加进劫持列表的那个地址；**rule 9002** 是 `iif lo`（本机发出）也要查 table 2022 的原因——没有它，本机进程的流量不会按 table 2022 选路；**关闭时全量回收**由 sing-tun 的 `Close` 完成，所以调试时崩进程留下的残留可以用 `ip rule del prio 9002` / `ip route flush table 2022` 手工清。

还有一个只在这个实验里才会踩的坑：**`auto-route` 关掉后，DIRECT 出站会把 TUN 的路由当成默认路由再走一遍**——目标 IP 已经被指向 tun，DIRECT 拨号又按路由表选路，形成环路。解法是给全局加 `interface-name: <物理网卡>`（代码里对应 `dialer.DefaultInterface` 绑定，`SO_BINDTODEVICE` 强制从物理网卡出去）。生产环境的 `auto-detect-interface: true` 就是自动把这个绑定做了：监听默认网卡变化并随时更新。

### 数据流小结

```text
应用/网关流量
   │  （auto-route 写的路由条目 / 手工 ip route / auto-redirect 的 fwmark）
   ▼
/dev/net/tun  ── sing-tun stack ──┬─ gvisor/mips：用户态重组 TCP/UDP
                                  └─ system：首包 SNAT → 内核 TCP 栈 accept；UDP 自转发
   │
   ▼ listener/sing.ListenerHandler
NewConnection  → C.Metadata{Type: TUN} → tunnel.HandleTCPConn        （阶段 2 九步）
NewPacket      → C.Metadata{Type: TUN} → tunnel.HandleUDPPacket      （阶段 10 分片/NAT）
   │
   ├─ :53 命中 ShouldHijackDns → resolver.RelayDnsConn / relayDnsPacket → 内部 DNS（阶段 7）
   └─ 其余 → 规则匹配（阶段 5）→ 出站（阶段 6）；DIRECT 需绑物理网卡否则环路
```

## 参考资料

- 前置：[UDP 全链路](2026-10-22-UDP全链路-哈希分片队列与NAT映射-SOCKS5-UDP-ASSOCIATE实测与透明代理对照.md)（TPROXY 与 UDP 会话；本篇的 TUN UDP 最终汇入同一个 `HandleUDPPacket`）、[入站 listener 如何把 TCP 连接变成 Metadata](2026-10-22-入站listener-如何把TCP连接变成Metadata-mixed协议探测与HTTP-SOCKS入站对照.md)（「入站只负责构造 Metadata」这个抽象的另外三个实例）、[一条 TCP 连接在 tunnel 里的生命周期](2026-10-22-一条TCP连接在tunnel里的生命周期-插桩验证handleTCPConn九步.md)（`[LAB] type=Tun` 那行插桩的出处）
- 相互：[DNS 模块与 fake-ip](2026-10-22-DNS模块与fake-ip-中间件链与双上游并发和fake-ip池反查还原.md)（TUN 的 `dns-hijack` 最终接到这里的 resolver）、[配置如何变成内核状态](2026-10-22-配置如何变成内核状态-main.go到executor.ApplyConfig的启动链.md)（`ReCreateTun` 在 updateListeners 里的位置）
- 源码：`listener/listener.go:528`（ReCreateTun → sing_tun.New）、`listener/sing_tun/server.go:139-560`（设备名/地址/stack 创建全链）、`listener/sing_tun/dns.go:20-60`（ShouldHijackDns 与两种劫持）、`listener/sing/sing.go:130-250`（NewConnection / NewPacket / handlePacket 桥接）、`config/config.go:273`（RawTun 字段）、`config/config.go:1687-1692`（地址默认取 fake-ip 段并 mask /30）、sing-tun 模块 `stack.go`（NewStack 分发）、`stack_system.go:65-160,419-450`（system 栈监听 + NAT 改写）、`stack_mixed.go`（mixed 组合）、`stack_gvisor_stub.go`（不带 tag 时的报错桩）、`tun.go:71-72`、`redirect.go:13-14`（路由表/rule/fwmark 默认值）

## 自测题

1. TUN 流量进入 tunnel 后，`Metadata.Type` 是什么？从 `NewConnection` 的第一个参数看，为什么说「TUN 入站之后和 SOCKS 入站没有区别」？
2. `stack: system` 在 `198.18.0.1` 上开的那个随机端口监听是干什么的？首包被改写成什么源/目的，`LookupBack` 又是靠哪个字段找回原始目标？
3. 为什么 `gvisor` 需要 `-tags with_gvisor`，而 `mips` 不需要？不带 tag 时配置里写 `stack: gvisor` 会在启动的哪一步报什么错？
4. `dns-hijack` 写 `0.0.0.0:53` 与写 `8.8.8.8:53` 的判定条件差在哪一行代码？TUN 接口地址的 Next:53 为什么也要加进劫持列表？
5. `auto-route`、`auto-redirect`、TPROXY 三者分别在内核的哪一层动手？为什么在 `auto-route: false` 的手工路由实验里必须加 `interface-name`？
