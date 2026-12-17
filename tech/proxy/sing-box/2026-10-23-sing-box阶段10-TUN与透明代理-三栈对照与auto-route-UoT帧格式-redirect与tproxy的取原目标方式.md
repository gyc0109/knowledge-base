---
title: "sing-box 阶段 10：TUN 与透明代理——system/gvisor/mixed 三栈、auto_route 装的 table 2022 与 9000 段规则、auto_redirect 的 nftables 前提、UoT 的 magic 地址与帧格式、redirect 与 tproxy 各自怎么取回原目标"
date: 2026-10-23
category: tech/proxy/sing-box
tags: [sing-box, 源码阅读, TUN, 透明代理, gvisor, auto-route, UoT, redirect, tproxy, Go]
status: resolved
---

## 问题

sing-box 的 TUN 入站把「一个 IP 包」还原成「一条连接 / 一个 UDP 会话」，中间要穿过好几层：

- `tun` inbound 的配置字段这么多，哪些已经删了、哪些只在特定组合下生效？`check` 通过是否代表能启动？
- `stack` 的 `system`、`gvisor`、`mixed` 到底差在哪？不写 `stack` 时默认选谁？
- `auto_route` 打开后内核里多了哪些路由和策略规则？为什么很多配置还要同时写 `auto_detect_interface` 或 `default_mark`，少写一个就回环？
- `auto_redirect` 和 `auto_route` 是什么关系？为什么前者要求后者先打开？
- `redirect` 和 `tproxy` 都是透明代理入站，一个只能 TCP、一个 TCP/UDP 都行，差别在取原始目标的方式上具体是什么？
- UoT（UDP over TCP）的 magic 地址、请求头、每个数据报的帧格式分别是什么？为什么自己拼客户端时地址族字节写 `0x00` 会失败？
- 这一套和 mihomo 的 `tun` + `auto-route` 是同一套东西吗？迁移配置时哪些字段只是换了个写法？

## 结论

- **`tun` inbound 的启动分成两段**：`StartStateStart` 打开 TUN 网卡、创建协议栈；`StartStatePostStart` 才真正 `Start()` 协议栈、网卡和 auto-redirect。`check` 只跑到 `box.New`，所以 `stack` 写错、`auto_redirect` 缺前提这类问题可能 `check` 通过、`run` 才报。
- **三栈的分工**：`system` 用内核协议栈，在 TUN 地址上开一个 TCP listener，靠 `TCPNat` / `UDPNat` 把连接映射回原始五元组；`gvisor` 在用户态完整实现 TCP/IP；`mixed` = system 处理 TCP + gvisor 的 UDP forwarder 处理 UDP。`stack` 留空时不是固定默认值：`IncludeAllNetworks` 为真选 gvisor，否则构建带 `with_gvisor` 且 GSO 关闭时选 mixed，其余选 system；而 GSO 在 `StartStateStart` 还可能被任意 `FlowOutbound` 出站重新打开，所以「留空」的最终结果要看完整装配后的状态。
- **`auto_route` 的产物是固定的两张东西**：路由表 `2022`（默认 `default via <tun 网关> dev tun`）和优先级 `9000` 起步的一组 `ip rule`（默认 `9000`–`9010`），把本机流量导进表 2022，同时用 `suppress_prefixlength 0`、`iif lo`、`dport 53` 等条件保留本地网段、DNS 和 TUN 自身流量的旁路。表号和起始优先级可分别用 `iproute2_table_index`、`iproute2_rule_index` 改。
- **回环的根因是「出站自己的 socket 也被 auto_route 导进 TUN」**。两条正路：`route.auto_detect_interface: true` 让出站绑定物理网卡；或者 `route.default_mark` 给出站打 fwmark，并**自己补一条 `ip rule fwmark <mark> lookup main`**——sing-tun 的普通 auto_route 分支不会替你装这条 mark 规则（只有 `auto_redirect` 的 mark 模式会装它自己那套）。
- **`auto_redirect` 是 `auto_route` 之上的 nftables 层**：它要求 `auto_route: true`、仅 Linux，注册 output mark，用 nftables 表 `sing-box` 处理本机输出流量的重定向和旁路；`tun` 的 `autoRedirectHandler.NewPacketConnectionEx` 直接 `panic("unexcepted")`，这条路径只处理 TCP 连接。
- **`redirect` 只支持 TCP**：listener 写死 `Network: []string{"tcp"}`，连接进来后用 `getsockopt(SOL_IP, SO_ORIGINAL_DST)` 取回被 NAT 改写的原目标。UDP 没有对应的「已连接 socket 原目标」可取，所以 UDP 要用 `tproxy`。
- **`tproxy` 的取法分两条**：TCP 直接读 `conn.LocalAddr()`（`IP_TRANSPARENT` socket 的本地地址就是原目标）；UDP 从 `recvmsg` 的 OOB 控制消息里读 `IP_RECVORIGDSTADDR`，再把数据报交给 `tun.UDPNat`，回包时按目标各开一个带 `IP_TRANSPARENT` 的 UDP socket 写回，源地址保持为原目标。
- **UoT 用 magic FQDN 做多路复用入口**：v2 是 `sp.v2.udp-over-tcp.arpa`，legacy 是 `sp.udp-over-tcp.arpa`。v2 请求 = 1 字节 `isConnect` + 一个 SOCKS 风格地址端口；后续每个数据报 = （非 connect 模式下才有）地址 + 2 字节大端长度 + 负载。请求里的地址族用 SOCKS 编号（`0x01` IPv4 / `0x03` 域名 / `0x04` IPv6），帧里的地址族是另一套编号（`0x00` IPv4 / `0x01` IPv6 / `0x02` 域名），两者不能混用。
- **和 mihomo 的关系**：mihomo 用的是同一个 `sing-tun` 库，所以三栈、`auto-route` 的 table/rule 机制在两边是同一套实现；差异主要在配置字段名、默认值和「谁负责装规则」。迁移时把 `stack` 显式写死，比依赖默认值稳。

## 详细分析

先看 TUN 在协议栈里的位置：TUN 在**三层**交 IP 包，TAP 在**二层**交以太网帧——这篇讲的是前者（`tun` inbound）：

```mermaid
flowchart TB
    subgraph STACK["内核协议栈"]
        direction TB
        L7["应用层"] --> L4["传输层"] --> L3["网络层（IP 包）"] --> L2["数据链路层（以太网帧）"] --> L1["物理层"]
    end
    L3 <-->|"TUN：一次一个 IP 包"| TUN["/dev/net/tun（tun 模式）"]
    L2 <-->|"TAP：一次一个以太网帧"| TAP["/dev/net/tun（tap 模式）"]
    TUN --> USR["用户态程序：sing-box 的 tun inbound"]
    TAP --> USR
```

### 一、配置面：`tun` inbound 的字段与三层校验

`option.TunInboundOptions`（`option/tun.go`）可以按用途分成六组：

| 组 | 字段 | 作用 |
| --- | --- | --- |
| 网卡 | `interface_name`、`mtu`、`address`、`netns` | 设备名、MTU、TUN 上的地址（IPv4/IPv6 都放 `address`）、在哪个网络命名空间里创建 |
| DNS | `dns_mode`、`dns_address`、`loopback_address` | `disabled` / `native` / `hijack`；不配 `dns_address` 时由代码算出劫持地址 |
| 路由 | `auto_route`、`iproute2_table_index`、`iproute2_rule_index`、`strict_route`、`route_address`、`route_exclude_address`、`route_address_set`、`route_exclude_address_set` | 自动路由装表装规则，以及只把部分网段送进 TUN |
| 过滤 | `include_interface`、`exclude_interface`、`include_uid(_range)`、`exclude_uid(_range)`、`include_mac_address`、`exclude_mac_address`、`include_package`、`exclude_package` | 按接口 / UID / MAC / Android 包名决定哪些流量进 TUN |
| 透明代理 | `auto_redirect`、`auto_redirect_input_mark`、`auto_redirect_output_mark`、`auto_redirect_reset_mark`、`auto_redirect_nfqueue`、`auto_redirect_iproute2_fallback_rule_index` | nftables 重定向模式及其 mark / 队列参数 |
| UDP NAT | `udp_timeout`、`udp_mapping`、`udp_filtering`、`udp_nat_max` | UDP NAT 会话的超时、映射/过滤行为、表大小 |

已被移除但仍在结构体里保留（为了给出可读报错）的字段，触发的是构造期错误，`check` 就会失败：

```text
legacy tun address fields are deprecated in sing-box 1.10.0 and removed in sing-box 1.12.0
GSO option in tun is deprecated in sing-box 1.11.0 and removed in sing-box 1.12.0
legacy inbound fields are deprecated in sing-box 1.11.0 and removed in sing-box 1.13.0, checkout migration: ...
```

也就是说 `inet4_address` / `inet6_address` / `inet4_route_address` 等旧写法已经不能用了，统一并到 `address` / `route_address` / `route_exclude_address`；`gso` 字段移除，GSO 改由代码按栈和 MTU 自动决定；老的 inbound 公共字段（`sniff`、`sniff_override_destination` 之类）迁到 rule action。

**MTU 与 GSO 的默认逻辑**（`protocol/tun/inbound.go:63` 起）：

1. `mtu == 0` 时：Network Extension 环境用 `4064`（超过 4064 性能会明显下降），Android 用 `9000`（部分设备 65535 会 `ENOBUFS`），其余 `65535`。
2. 初始 GSO 只在「Linux + 非 platform interface + `stack == "gvisor"` + MTU < 49152」时为真。
3. 到 `StartStateStart` 还有一次机会：如果 GSO 仍为假，会遍历所有 outbound 和 endpoint，只要有一个实现 `adapter.FlowOutbound` 且 `PreMatchFlow` 返回 `PreMatchFlow`，就把 GSO 打开。`direct` 出站就实现了这个接口，所以「配了 direct」通常会走到这里。
4. 因为 `NewStack` 是在这次 GSO 调整之后才调的，**`stack` 留空的最终选择会受出站集合影响**，不能只看初始条件。

这里也是「`check` 通过 ≠ 能启动」的第一处：`check` 只做 `box.New`，TUN 网卡和协议栈要到 `StartStateStart` 才创建。实测 `"stack": "bogus"` 时 `check` 返回 0，`run` 才报：

```text
start service: start inbound: start inbound/tun[t]: unknown stack: bogus
```

### 二、启动面：三个阶段各自做什么

`Inbound.Start(stage, scope)`（`protocol/tun/inbound.go:320`）按 `adapter.StartStage` 分三段：

| 阶段 | 动作 |
| --- | --- |
| `StartStateInitialize` | 只在 `dns_mode` 不为 `disabled` 且没配 `dns_address` 时，用 `Inet4DNSAddress()` / `Inet6DNSAddress()` 算出 `dnsHijackAddress`。此时网卡还不存在 |
| `StartStateStart` | 可能打开 GSO；Android 构建包名规则；补默认接口名；解析 `netns` 路径；创建 `tun.NewAutoRedirect`（如果需要）；展开 `route_address_set` 的 IP 集合；`tun.New(tunOptions)` 打开网卡；`tun.NewStack(stack, ...)` 创建协议栈；日志打印 `started at <name>` |
| `StartStatePostStart` | 依次 `tunStack.Start()`、`tunIf.Start()`、`autoRedirect.Start()` |

顺序很关键：先让协议栈挂到网卡的文件描述符上，再启动网卡；auto-redirect 最后启动，因为它要等网卡和规则都就绪。任何一步失败都会让整个 inbound 启动失败，`run` 直接退出。

`route_address_set` / `route_exclude_address_set` 的处理有一个分叉：只有 `autoRedirect == nil` 时，才会把集合里的前缀复制进 `tunOptions.Inet4RouteAddress` / `Inet4RouteExcludeAddress`；启用 auto-redirect 时，集合交给 `NewAutoRedirect`，由 nftables 层使用，并注册 rule-set 更新回调。这解释了为什么同样配 `route_address_set`，开不开 `auto_redirect` 行为不同。

### 三、三栈：`system`、`gvisor`、`mixed` 的分工

`tun.NewStack`（`sing-tun/stack.go:37`）的选择表：

```go
switch stack {
case "":
    if options.IncludeAllNetworks {
        return NewGVisor(options)
    } else if WithGVisor && !options.TunOptions.GSO {
        return NewMixed(options)
    } else {
        return NewSystem(options)
    }
case "gvisor":
    return NewGVisor(options)
case "mixed":
    if options.IncludeAllNetworks { return nil, ErrIncludeAllNetworks }
    return NewMixed(options)
case "system":
    if options.IncludeAllNetworks { return nil, ErrIncludeAllNetworks }
    return NewSystem(options)
default:
    return nil, E.New("unknown stack: ", stack)
}
```

三者的数据路径：

| 栈 | TCP | UDP | 特点 |
| --- | --- | --- | --- |
| `system` | 在 TUN 地址上 `listen("tcp4", <tun 地址>:0)`，内核把进入 TUN 的 TCP 流接到这个 listener，再靠 `TCPNat` 映射回原始五元组 | `tun.UDPNat` 维护会话，数据报从 TUN 读出后按五元组复原 | 最省 CPU，依赖内核；`tcpListener` / `tcpListener6` 就是日志里能看到的本地监听端口 |
| `gvisor` | 用户态 TCP/IP 栈完整处理 | 用户态 UDP 栈处理 | 行为最可控、可拿到完整包信息；CPU 开销高；MTU 较小时可开 GSO |
| `mixed` | 复用 `System` 的 TCP 路径 | gVisor 的 `UDPForwarder` 处理，`ipStack.SetTransportProtocolHandler(udp.ProtocolNumber, ...)` | TCP 走内核、UDP 走用户态，兼顾吞吐和 UDP 可控性 |

`Mixed` 结构体直接内嵌 `*System`，`Start()` 先 `m.System.start()`，再建 gVisor 的 channel endpoint 和 `UDPForwarder`，最后起 `tunLoop()` 把 TUN 里的包分给两个栈。所以 mixed 不是「另一套完整实现」，而是「system 的 TCP + gvisor 的 UDP」拼起来。

实测三栈各跑一遍 TCP + UDP，日志都能看到同一条链路（`inbound/tun` → `outbound/direct`），说明栈的差异在网络层之下，对路由层透明：

```text
inbound/tun[tun-in]: inbound connection from 172.19.0.1:50450
inbound/tun[tun-in]: inbound connection to 10.77.0.2:8080
outbound/direct[d]: outbound connection to 10.77.0.2:8080
inbound/tun[tun-in]: inbound packet connection from 172.19.0.1:54452
inbound/tun[tun-in]: inbound packet connection to 10.77.0.2:9090
outbound/direct[d]: outbound packet connection
```

注意三栈日志里的 `from` 都是 `172.19.0.1`（TUN 自己的地址），而不是发起方在 TUN 网段里的地址。对 system/mixed 的 TCP 路径来说，source 是内核 NAT listener 看到的对端；排查时不要把它当成真实客户端地址，真实来源要看 TUN 抓包或在上游设备上看。

### 四、流判定：`JudgeFlow`、DNS 劫持地址与两条连接构造路径

gVisor 和 mixed 的 UDP 路径不是「每个包建一个连接」，而是先在流级别问一句「这个五元组该怎么处理」。`Inbound.JudgeFlow`（`protocol/tun/inbound.go:528`）：

```go
if slices.Contains(t.dnsHijackAddress, destination.Addr()) {
    if network == uint8(header.UDPProtocolNumber) {
        return tun.FlowVerdict{Action: tun.ActionHijackDNS}
    }
    return tun.FlowVerdict{Action: tun.ActionAccept}
}
return adapter.JudgeFlow(t.router, t.tag, C.TypeTun, network, source, destination, firstPacket)
```

- 目标是 `dnsHijackAddress` 里的地址、且是 UDP → `ActionHijackDNS`，数据报交给 `NewDNSPacket`，构造 `metadata.Protocol = C.ProtocolDNS`，再走 `router.HijackDNSPacket`。这就是 `dns_mode: hijack` 的接缝：TUN 层只负责识别「这是发往劫持地址的 DNS」，真正的 DNS 处理在 DNS 模块（见[阶段 7 笔记](2026-10-23-sing-box阶段7-DNS-type化servers与两套规则引擎-缓存键三要素与fake-ip分配反查还原.md)）。
- 同一地址但是 TCP → `ActionAccept`，进入普通连接路径，只是 metadata 里同样标成 DNS 协议。
- 其他目标 → `adapter.JudgeFlow`，把 flow 交给路由层做预匹配。这允许出站实现 `FlowOutbound`，在真正建连之前就决定「这个流直接放行 / 拒绝 / 由谁处理」。

连接构造有两个入口：

- `NewConnectionEx`（`:551`）：填 `Inbound`、`InboundType = tun`、`Source`、`Destination`；如果目标是劫持地址，补 `Protocol = DNS`；然后 `RouteConnectionEx`。
- `NewPacketConnectionEx`（`:570`）：UDP 版本，字段相同，走 `RoutePacketConnectionEx`。

auto-redirect 模式另有一套 `autoRedirectHandler`，它复用 `JudgeFlow`，但 `NewPacketConnectionEx` 直接：

```go
func (t *autoRedirectHandler) NewPacketConnectionEx(...) {
    panic("unexcepted")
}
```

这不是遗漏，而是设计边界：nftables redirect 这条路径只把 TCP 连接交给 handler，UDP 由 TUN 栈自己的 NAT 处理，不会走到这里。

### 五、`auto_route` 到底装了什么：table 2022 与 9000 段规则

`auto_route: true` 时，sing-tun 在 Linux 上做两件事：

1. 往路由表 `2022`（`tun.DefaultIPRoute2TableIndex`）写路由。IPv4/IPv6 都配了地址时，表里是一条 `default via <tun 网关> dev <tun>`；`route_address` / `route_exclude_address` 会改变写入的前缀集合（`BuildAutoRouteRanges`）。
2. 往 `ip rule` 写一组规则，起始优先级 `9000`（`tun.DefaultIPRoute2RuleIndex`），到 `9010`（`nopPriority = ruleStart + 10`）结束。

在一台只有 TUN、没有其它策略路由的实验命名空间里，实际输出是：

```text
0:      from all lookup local
9000:   from all to 172.20.0.0/30 lookup 2022
9001:   from all lookup 2022 suppress_prefixlength 0
9002:   not from all dport 53 lookup main suppress_prefixlength 0
9002:   from all iif sbtun2 goto 9010
9003:   not from all iif lo lookup 2022
9003:   from 0.0.0.0 iif lo lookup 2022
9003:   from 172.20.0.0/30 iif lo lookup 2022
9010:   from all nop
32766:  from all lookup main
32767:  from all lookup default
```

```text
$ ip route show table 2022
default via 172.20.0.2 dev sbtun2
```

逐条读：

| 规则 | 含义 |
| --- | --- |
| `to 172.20.0.0/30 lookup 2022` | 去往 TUN 自己网段的流量查表 2022，保证本地地址可达 |
| `lookup 2022 suppress_prefixlength 0` | 先查表 2022，但**抑制前缀长度为 0 的默认路由**；表 2022 里只有默认路由时这一条等于「不命中」，继续往下走 |
| `not dport 53 lookup main suppress_prefixlength 0` | 非 DNS 流量先看 main 表的明细路由（本地网段、直连路由），同样抑制 main 的默认路由，避免被物理网卡的默认路由抢走 |
| `iif sbtun2 goto 9010` | 从 TUN 自己出来的流量跳到 9010，不再套娃 |
| `not iif lo lookup 2022` | 从其它接口进来的转发流量查表 2022，进入 TUN |
| `iif lo` + 源地址条件 | 本机 `lo` 上、源地址是 `0.0.0.0` 或 TUN 地址的流量查表 2022 |
| `9010: from all nop` | 空动作，继续走系统规则（32766 main、32767 default） |

这组规则的设计意图是「默认路由进 TUN，但本地网段、DNS、TUN 自身流量保留原路」。`suppress_prefixlength 0` 是理解它的钥匙：它让一条规则可以「只查明细路由、不查默认路由」，从而在多层表之间逐级回退。

`strict_route` 会额外加 `unreachable` 规则，禁止流量从非预期接口泄漏；`include_interface` / `exclude_interface` / UID 过滤则在 9000 段里插入对应的 `iif` / `uidrange` 匹配。表号和规则起点都可以改，排查时先看配置里有没有 `iproute2_table_index` / `iproute2_rule_index`，不要硬编码 2022/9000。

### 六、出站回环：`auto_detect_interface` 与 `default_mark` 的分工

auto_route 把「默认路由」搬进 TUN 后，一个直接的问题出现了：**sing-box 自己的出站 socket 也会命中这组规则**。如果 direct 出站拨号时没有绑定物理网卡、也没有打 mark，它的路由查询会落到表 2022 的默认路由上，于是又被送回 TUN，形成「连接 → 路由 → TUN → 再路由」的循环。

代码里两条出口：

1. `route.auto_detect_interface: true`：`NetworkManager` 把默认物理接口作为 `BindInterface` 传给拨号器，出站 socket 绑定到物理网卡，路由查询天然绕过 TUN。
2. `route.default_mark: <mark>`：`NetworkManager` 把 `RoutingMark` 传给拨号器，出站 socket 打上 `SO_MARK`。但这只是「打标」，**还需要一条 `ip rule fwmark <mark> lookup main` 把带标流量送回 main 表**。普通 auto_route 分支不会自动装这条规则——只有 `auto_redirect` 的 `AutoRedirectMarkMode` 会装它自己那套 input/output mark 规则。

实测对照很直观。同一份 auto_route 配置，只写 `default_mark: "0x2026"`、不补 fwmark 规则时：

```bash
curl -m 5 http://10.77.0.2:8080/
# curl: (28) Operation timed out after 5001 milliseconds with 0 bytes received
```

日志里同一条目标被反复处理，5 秒内 `inbound connection to 10.77.0.2:8080` 出现了一万八千多次：

```text
inbound/tun[tun-auto]: inbound connection from 172.20.0.1:45170
inbound/tun[tun-auto]: inbound connection to 10.77.0.2:8080
outbound/direct[d]: outbound connection to 10.77.0.2:8080
inbound/tun[tun-auto]: inbound connection from 172.20.0.1:45180
inbound/tun[tun-auto]: inbound connection to 10.77.0.2:8080
outbound/direct[d]: outbound connection to 10.77.0.2:8080
...
```

补上规则后立刻恢复：

```bash
ip rule add fwmark 0x2026 lookup main pref 100
curl -sS -m 5 http://10.77.0.2:8080/    # 返回目录页
```

换成 `auto_detect_interface: true`、去掉 `default_mark`，同样能通，而且日志里只有一条 inbound、一条 outbound：

```text
inbound/tun[tun-auto]: inbound connection from 172.20.0.1:49544
inbound/tun[tun-auto]: inbound connection to 10.77.0.2:8080
outbound/direct[d]: outbound connection to 10.77.0.2:8080
```

选择建议：

- 单默认路由、普通桌面/服务器：优先 `auto_detect_interface: true`，少一条需要自己维护的规则。
- 多网卡、多路由表、需要按 mark 分流：用 `default_mark`，但把 `ip rule fwmark ... lookup main` 和 TUN 的规则一起纳入启动脚本，并注意规则顺序（mark 规则要排在 9000 段之前）。
- 用 `auto_redirect`：让 sing-box 自己管 mark 规则，不要再手工叠一套同号规则。

### 七、`auto_redirect`：必须叠在 `auto_route` 上的 nftables 模式

`auto_redirect` 的构造期校验（`protocol/tun/inbound.go:287` 附近）只有三条：

```text
`auto_route` is required by `auto_redirect`
`auto_redirect` is only supported on Linux
```

外加环境变量 `DISABLE_NFTABLES=true` 可以强制走 iptables 后端（`inbound.disableNFTables`）。打开后：

- 非 Android 平台会设 `AutoRedirectMarkMode = true`，并在没有 `netns` 时调用 `networkManager.RegisterAutoRedirectOutputMark(outputMark)`，让网络管理器知道这个 mark 属于 TUN，避免把它当成需要绑定的普通流量。
- `tun.NewAutoRedirect` 拿到 `TableName: "sing-box"`、input/output/reset mark、NFQueue 大小、route address set；启动时在 `PostStart` 阶段安装 nftables 规则。
- 它的 handler 只处理 TCP：`autoRedirectHandler.NewPacketConnectionEx` 是 `panic("unexcepted")`。

和 `auto_route` 的分工可以这样理解：

- `auto_route` 是**路由层**：改内核路由表和 `ip rule`，让「本来就会经过本机路由决策」的流量进入 TUN。
- `auto_redirect` 是**netfilter 层**：在 `auto_route` 的基础上，用 nftables 把本机输出流量重定向到 TUN，并处理 mark、旁路、回环。它依赖 `auto_route`，因为重定向后的包仍然需要一条能回到 TUN 的路由。

排查顺序：先确认 `auto_route` 单独能工作（table 2022 + 9000 段规则存在），再开 `auto_redirect`；如果 nftables 与 Docker、Kubernetes 的规则冲突，先看 `sing-box` 表是否安装成功，再考虑 `DISABLE_NFTABLES=true` 退回 iptables 后端。

### 八、`redirect` inbound：TCP 专用，靠 `SO_ORIGINAL_DST`

`redirect` 的 listener 写死了只监听 TCP（`protocol/redirect/redirect.go:29`）：

```go
redirect.listener = listener.New(listener.Options{
    Network:           []string{N.NetworkTCP},
    Listen:            options.ListenOptions,
    ConnectionHandler: redirect,
})
```

连接进来后（`:57`）：

```go
destination, err := redir.GetOriginalDestination(conn)
...
metadata.Inbound = h.Tag()
metadata.InboundType = h.Type()
metadata.Destination = M.SocksaddrFromNetIP(destination)
h.router.RouteConnectionEx(ctx, conn, metadata, onClose)
```

`GetOriginalDestination`（`common/redir/redir_linux.go`）通过 `getsockopt` 读 `SO_ORIGINAL_DST`（常量 80）：

- IPv4：`syscall.GetsockoptIPv6Mreq(fd, IPPROTO_IP, SO_ORIGINAL_DST)`，从返回的 `Multiaddr` 里取端口和地址；
- IPv6：`syscall.GetsockoptIPv6MTUInfo(fd, IPPROTO_IPV6, SO_ORIGINAL_DST)`，从 `raw.Addr` 里取。

这正是 iptables `REDIRECT` 的工作方式：NAT 把目标改成 sing-box 的监听地址，但内核在 socket 上保留了原始目标，用户态再取回来。实测：

```bash
iptables -t nat -A PREROUTING -i veth-cl -p tcp -d 10.77.0.2 --dport 8080 \
  -j REDIRECT --to-ports 19150
```

```text
inbound/redirect[redir-in]: inbound connection from 10.78.0.2:56548
inbound/redirect[redir-in]: inbound connection to 10.77.0.2:8080
outbound/direct[d]: outbound connection to 10.77.0.2:8080
```

日志里的 `to 10.77.0.2:8080` 就是取回的原目标，不是 listener 的 `0.0.0.0:19150`。

UDP 不能走这条路：`SO_ORIGINAL_DST` 是连接级 socket 选项，UDP 没有连接，NAT 改写后的原目标也不会以同样方式暴露。UDP 透明代理要用 `tproxy`。

### 九、`tproxy` inbound：TCP 看 `LocalAddr`，UDP 看 OOB 并透明回写

`tproxy` 的 listener 带 `TProxy: true` 和 `OOBPacketHandler`（`protocol/redirect/tproxy.go:38`），底层在 socket 上设置：

```go
SO_REUSEADDR
IP_TRANSPARENT
IPV6_TRANSPARENT          // IPv6 时
IP_RECVORIGDSTADDR        // UDP 时
IPV6_RECVORIGDSTADDR      // IPv6 + UDP 时
```

TCP 路径（`:94`）：

```go
metadata.Destination = M.SocksaddrFromNet(conn.LocalAddr()).Unwrap()
```

`IP_TRANSPARENT` 让 socket 能接受目标不是本机地址的连接；接受之后，`LocalAddr()` 就是被 TPROXY 保留下来的原目标，不需要 `getsockopt`。

UDP 路径分三步：

1. `NewPacket(buffer, oob, source)`（`:114`）从 `recvmsg` 的 OOB 里解析原目标：

   ```go
   destination, err := redir.GetOriginalDestinationFromOOB(oob)
   t.udpNat.NewPacket([][]byte{buffer.Bytes()}, source, M.SocksaddrFromNetIP(destination), nil)
   ```

   `GetOriginalDestinationFromOOB` 遍历控制消息，匹配 `SOL_IP + IP_RECVORIGDSTADDR` 或 `SOL_IPV6 + IPV6_RECVORIGDSTADDR`，从数据里取端口和地址。

2. `preparePacketConnection` 给每个 UDP 会话创建 `tproxyPacketWriter`，并记录 `source` 和 `destination`。

3. 回包时 `WritePacket`（`:144`）如果目标没变就复用已有 socket；换了目标就新开一个 UDP socket，带 `TProxyWriteBack()`（设置 `IP_TRANSPARENT`），再 `WriteToUDPAddrPort` 写给原始客户端。这样客户端看到的回包源地址仍是它最初访问的目标，而不是 sing-box 的监听地址。

`NewPacketConnectionEx` 还设置了：

```go
metadata.OriginDestination = t.listener.UDPAddr()
```

保留「数据报实际到达的本地地址」，供路由/日志区分「原目标」和「接入点」。

TPROXY 要在内核里配合策略路由，典型配置：

```bash
iptables -t mangle -A PREROUTING -i veth-cl -p tcp -d 10.77.0.2 --dport 8080 \
  -j TPROXY --on-port 19151 --tproxy-mark 0x1/0x1
iptables -t mangle -A PREROUTING -i veth-cl -p udp -d 10.77.0.2 --dport 9090 \
  -j TPROXY --on-port 19151 --tproxy-mark 0x1/0x1
ip rule add fwmark 0x1 lookup 101 pref 150
ip route add local default dev lo table 101
```

少了最后两行，包会被标记但路由不到本地 socket，表现为「TPROXY 规则计数在涨，sing-box 没日志」。实测 TCP 和 UDP 都拿到了原目标：

```text
inbound/tproxy[tp-in]: inbound connection from 10.78.0.2:38758
inbound/tproxy[tp-in]: inbound connection to 10.77.0.2:8080
outbound/direct[d]: outbound connection to 10.77.0.2:8080
inbound/tproxy[tp-in]: inbound packet connection from 10.78.0.2:60386
inbound/tproxy[tp-in]: inbound packet connection to 10.77.0.2:9090
outbound/direct[d]: outbound packet connection
```

UDP 客户端收到 `b'echo:hello-tproxy'`，说明透明回写的源地址正确，服务端的响应能原路返回。

### 十、UoT：magic FQDN、请求头与两种帧格式

UoT 把 UDP 数据报塞进一条 TCP 连接，解决「上游协议没有 UDP 中继」的问题。入口是一组 magic 域名（`sing/common/uot/protocol.go`）：

```go
const (
    Version            = 2
    LegacyVersion      = 1
    MagicAddress       = "sp.v2.udp-over-tcp.arpa"
    LegacyMagicAddress = "sp.udp-over-tcp.arpa"
)
```

`common/uot.Router` 被 `mixed`、`http`、`socks`、`shadowsocks`、`snell`、`vless`、`vmess`、`tuic`、`anytls`、`naive` 等入站包在真正的 router 外面（`protocol/*/inbound.go` 里的 `uot.NewRouter(router, logger)`）。它只做一件事：在 `RouteConnectionEx` 里看 `metadata.Destination.Fqdn`，命中 magic 地址就改写成 UDP 数据报连接，否则原样透传。

v2 的握手（`ReadRequest`）：

```text
+----------+---------------------------+
| isConnect| destination (Socksaddr)   |
| 1 byte   | ATYP + addr + port        |
+----------+---------------------------+
```

- `isConnect` 是 **bool**，编码成 1 字节，`true` 表示「这条 TCP 上的所有数据报都发往同一个目标」，后续帧省略地址；`false` 表示每个数据报自带目标。
- `destination` 用 `M.SocksaddrSerializer`，也就是 SOCKS 的地址格式：`0x01` IPv4、`0x03` 域名、`0x04` IPv6。**不是**帧格式里那套 `0x00/0x01/0x02`。

之后的每个数据报帧（`sing/common/uot/conn.go` 的 `ReadFrom` / `WriteTo`）：

```text
+------------------+----------------+------------------+
| destination      | length         | payload          |
| 仅 isConnect=false| uint16 大端    | length 字节       |
+------------------+----------------+------------------+
```

非 connect 模式的地址用 `uot.AddrParser`，编号是 `0x00` IPv4、`0x01` IPv6、`0x02` FQDN——和请求头的 SOCKS 编号**正好错位**。这是自己实现客户端时最容易踩的坑。

legacy 地址 `sp.udp-over-tcp.arpa` 没有请求头：`RouteConnectionEx` 直接把目标设成 `0.0.0.0:0`，所有帧都必须带地址，等价于 `isConnect=false` 的 v2。

实测客户端（SOCKS5 CONNECT 到 magic 地址，然后发请求和帧）：

```python
s.sendall(b'\x05\x01\x00\x03' + bytes([len(name)]) + name + struct.pack('>H', 0))
rep = s.recv(10)
# UoT 请求：isConnect=true + SOCKS 地址
s.sendall(b'\x01\x01' + socket.inet_aton(dst_ip) + struct.pack('>H', dst_port))
# 一个数据报：长度 + 负载
s.sendall(struct.pack('>H', len(payload)) + payload)
```

```text
reply: b'echo:hello-uot'
inbound/mixed[in]: inbound UoT connect connection to 10.77.0.2:9090
outbound/direct[d]: outbound packet connection
```

第一次尝试把请求里的地址族写成 `0x00`（错用了帧格式的 IPv4 编号），服务端报：

```text
UoT read request: unknown address family: 0
```

改成 `0x01` 后通过。这个错误信息直接对应 `SocksaddrSerializer` 的注册表，看到它就知道是请求头而不是帧头写错了。

### 十一、与 mihomo 的 TUN / 透明代理对照

两边都用 `sing-tun`，所以底层行为高度一致，差异集中在配置层：

| 概念 | sing-box | mihomo |
| --- | --- | --- |
| TUN 入站 | `inbounds[].type: "tun"` | `tun:` 段 |
| 地址 | `address`（IPv4/IPv6 混写） | `inet4-address` / `inet6-address` |
| 栈 | `stack: system/gvisor/mixed` | `stack: system/gvisor/mixed` |
| 自动路由 | `auto_route` | `auto-route` |
| 自动绑定出站接口 | `route.auto_detect_interface` | `auto-detect-interface` |
| 出站 mark | `route.default_mark` | `routing-mark` |
| 严格路由 | `strict_route` | `strict-route` |
| 透明代理入站 | `redirect` / `tproxy` | `tproxy` listener（redirect 由 REDIRECT 规则 + `redir-port` 等实现） |
| DNS 劫持 | `dns_mode: hijack` + 自动算地址 | `dns-hijack` 显式列地址 |

迁移时注意三点：

1. **默认 `stack` 不要赌**。sing-box 的 `""` 分支受 `IncludeAllNetworks` 和运行时 GSO 影响；mihomo 有自己的默认值。配置文件里显式写 `stack`，两边行为才可预期。
2. **auto_route 的规则是同一套**，但「谁装 fwmark 规则」不同。sing-box 的普通 auto_route 不会替你装 `default_mark` 对应的 `ip rule`，需要自己补（或改用 `auto_detect_interface`）；mihomo 侧按它自己的 `routing-mark` 实现管理，迁移时以对应笔记里的实测为准，不要假设两边规则完全等价。
3. **透明代理的原目标取法不同**：sing-box 的 `redirect` 只 TCP、`tproxy` 支持 TCP/UDP；mihomo 的 tproxy 细节见[对照笔记](../clash/2026-10-22-TUN与sing_tun-IP包到Metadata的三栈对照-gvisor与system实测-auto-route与TPROXY关系.md)，不要假设字段一一对应就直接搬。

### 十二、一份能跑的最小配置与排错顺序

```json
{
  "log": { "level": "debug" },
  "inbounds": [
    {
      "type": "tun",
      "tag": "tun-in",
      "interface_name": "sbtun0",
      "address": ["172.19.0.1/30"],
      "mtu": 1500,
      "stack": "mixed",
      "auto_route": true,
      "strict_route": true
    }
  ],
  "outbounds": [ { "type": "direct", "tag": "d" } ],
  "route": {
    "auto_detect_interface": true,
    "final": "d"
  }
}
```

排错顺序：

1. `sing-box check -c config.json`：先排除 legacy 字段、`auto_redirect` 缺 `auto_route`、未知字段。
2. `sing-box run` 看启动日志：`started at sbtunX` 出现才算网卡和栈都建好；`unknown stack` 只会在这一步暴露。
3. `ip link show sbtunX`、`ip addr show sbtunX`：确认地址和 MTU。
4. `ip rule show`、`ip route show table 2022`：确认 auto_route 的规则和默认路由都在。
5. `ip route get <目标>`：确认本机流量确实命中表 2022。
6. 如果不通且日志里同一条连接反复出现：先查回环，优先试 `auto_detect_interface: true`，再查 `default_mark` 有没有配套的 fwmark 规则。
7. UDP 不通但 TCP 通：确认 `stack` 不是 `system` 的 UDP NAT 特例，检查 `udp_timeout`、`udp_mapping`、`udp_filtering`；用 `tcpdump -ni sbtunX udp` 看包有没有进 TUN。
8. 透明代理：`iptables -t nat -L -v` / `iptables -t mangle -L -v` 看规则计数；`redirect` 只 TCP，UDP 必须用 `tproxy`，且 tproxy 要配 `ip rule` + `local default dev lo` 表。

## 实测记录

### 1. 实验拓扑

三台网络命名空间通过 veth 连接，服务端在独立命名空间里提供 HTTP（`10.77.0.2:8080`）和 UDP echo（`10.77.0.2:9090`）；客户端命名空间用来产生真实流量；sing-box 跑在根命名空间。TUN 实验用 `172.19.0.1/30`，auto_route 实验用 `172.20.0.1/30`。所有策略路由、iptables 规则和命名空间在实验结束后删除。

### 2. 三栈跑通 TCP 与 UDP

`stack` 分别为 `gvisor`、`system`、`mixed`，`auto_route: false`，手工把目标网段路由到 TUN。三份日志都出现完整的 `inbound/tun` → `outbound/direct` 链路，TCP 返回 HTTP 目录页，UDP 收到 `echo:` 前缀的响应。三栈的差异没有泄漏到路由层，metadata 字段一致。

### 3. auto_route 实际安装的规则

在只跑 sing-box 的命名空间里，`auto_route: true`、地址 `172.20.0.1/30` 时：

```text
$ ip rule show
0:      from all lookup local
9000:   from all to 172.20.0.0/30 lookup 2022
9001:   from all lookup 2022 suppress_prefixlength 0
9002:   not from all dport 53 lookup main suppress_prefixlength 0
9002:   from all iif sbtun2 goto 9010
9003:   not from all iif lo lookup 2022
9003:   from 0.0.0.0 iif lo lookup 2022
9003:   from 172.20.0.0/30 iif lo lookup 2022
9010:   from all nop
32766:  from all lookup main
32767:  from all lookup default

$ ip route show table 2022
default via 172.20.0.2 dev sbtun2
```

### 4. `default_mark` 少一条 fwmark 规则会回环

配置 `route.default_mark: "0x2026"`、没有 `ip rule fwmark 0x2026 lookup main`：

```text
$ ip netns exec tunauto curl -m 5 http://10.77.0.2:8080/
curl: (28) Operation timed out after 5001 milliseconds with 0 bytes received
```

5 秒内日志里 `inbound connection to 10.77.0.2:8080` 出现 18855 次。补规则后同一命令返回 HTTP 目录页。

### 5. `auto_detect_interface` 的干净路径

去掉 `default_mark`，改 `route.auto_detect_interface: true`，重启后同一 curl 成功，日志只有一条 inbound、一条 outbound，没有重复连接。

### 6. `redirect`：iptables REDIRECT + 原目标还原

```bash
iptables -t nat -A PREROUTING -i veth-cl -p tcp -d 10.77.0.2 --dport 8080 \
  -j REDIRECT --to-ports 19150
ip netns exec clins curl -sS -m 5 http://10.77.0.2:8080/
```

返回 HTTP 目录页；日志中的目标为 `10.77.0.2:8080`，不是 `0.0.0.0:19150`。NAT 规则计数为 1。

### 7. `tproxy`：TCP 与 UDP 都拿到原目标

```bash
iptables -t mangle -A PREROUTING -i veth-cl -p tcp -d 10.77.0.2 --dport 8080 \
  -j TPROXY --on-port 19151 --tproxy-mark 0x1/0x1
iptables -t mangle -A PREROUTING -i veth-cl -p udp -d 10.77.0.2 --dport 9090 \
  -j TPROXY --on-port 19151 --tproxy-mark 0x1/0x1
ip rule add fwmark 0x1 lookup 101 pref 150
ip route add local default dev lo table 101
```

TCP 返回目录页；UDP 客户端打印：

```text
reply: (b'echo:hello-tproxy', ('10.77.0.2', 9090))
```

日志中 TCP 和 UDP 的目标都还原为 `10.77.0.2:8080` / `10.77.0.2:9090`。

### 8. UoT 端到端与首次失败的 atyp

```bash
python3 /tmp/sb10/uot_client.py 127.0.0.1 19140 10.77.0.2 9090 hello-uot
```

第一次请求头地址族用 `0x00`：

```text
inbound/mixed[in]: process connection from 127.0.0.1:57246: UoT read request: unknown address family: 0
```

改成 `0x01` 后：

```text
inbound/mixed[in]: inbound UoT connect connection to 10.77.0.2:9090
outbound/direct[d]: outbound packet connection
reply: b'echo:hello-uot'
```

### 9. 校验错误的准确原文

```text
# auto_redirect: true, auto_route 未开
initialize inbound[0]: `auto_route` is required by `auto_redirect`

# 旧字段 inet4_address
initialize inbound[0]: legacy tun address fields are deprecated in sing-box 1.10.0 and removed in sing-box 1.12.0

# stack: "bogus"（check 通过，run 失败）
start service: start inbound: start inbound/tun[t]: unknown stack: bogus
```

### 10. 清理清单

实验结束后删除：客户端/服务端/auto_route 三个命名空间、所有 veth、`sbtun*` 网卡、mangle/nat/FORWARD 规则、`fwmark` 策略规则和 table 101/100 的路由，以及所有 sing-box、HTTP、UDP echo 进程。`ip rule show` 回到只剩 `local`、`main`、`default` 三条。

## 自测题

1. `stack` 留空、编译带 `with_gvisor`、配置里有一个 `direct` 出站。最终会选哪个栈？请按 `NewStack` 的判断顺序和 `StartStateStart` 里 GSO 的二次调整推一遍。
2. `auto_route: true` 之后，`ip rule` 里 `9001: lookup 2022 suppress_prefixlength 0` 和 `9003: not iif lo lookup 2022` 分别负责什么？如果删掉 9003，本机普通 TCP 流量还能进 TUN 吗？
3. 配了 `default_mark` 但没配 `auto_detect_interface`，也没有手工加 fwmark 规则，为什么 direct 出站会回环？日志上会看到什么特征？两种修法各是什么？
4. `redirect` 为什么只能处理 TCP？如果把它换成 `tproxy`，TCP 和 UDP 各自从哪里拿原目标？UDP 回包时为什么要新开带 `IP_TRANSPARENT` 的 socket？
5. UoT v2 的请求头地址族和帧地址族编号分别是什么？把请求头的 IPv4 写成 `0x00` 会得到什么错误？如果 `isConnect=false`，帧格式会多出哪一段？

## 参考资料

- 源码：`protocol/tun/inbound.go`（字段校验、MTU/GSO、三阶段 Start、JudgeFlow、连接构造）、`option/tun.go`、`protocol/redirect/{redirect,tproxy}.go`、`common/redir/{redir_linux,tproxy_linux}.go`、`common/uot/router.go`、`route/network.go`
- sing-tun：`stack.go`（默认栈选择）、`stack_system.go`、`stack_mixed.go`、`tun_linux.go`（`routes()` / `rules()` 的 table 2022 与 9000 段规则）、`udp_nat.go`
- sing：`common/uot/{protocol,conn}.go`、`common/metadata/socksaddr.go`（SOCKS 地址族编号）
- sing-box 官方文档：TUN inbound <https://sing-box.sagernet.org/configuration/inbound/tun/>
- sing-box 官方文档：Route <https://sing-box.sagernet.org/configuration/route/>
- 同系列：[阶段 7 DNS](2026-10-23-sing-box阶段7-DNS-type化servers与两套规则引擎-缓存键三要素与fake-ip分配反查还原.md)、[阶段 9 控制面](2026-10-23-sing-box阶段9-控制面-clashapi的REST与v2rayapi的gRPC统计-鉴权与clash-mode规则化-流式三通道与typed-nil崩溃.md)
- mihomo 侧对照：[TUN 与 sing_tun：IP 包到 Metadata 的三栈对照、gvisor 与 system 实测、auto-route 与 TPROXY 关系](../clash/2026-10-22-TUN与sing_tun-IP包到Metadata的三栈对照-gvisor与system实测-auto-route与TPROXY关系.md)、[UDP 全链路：哈希分片队列与 NAT 映射、SOCKS5 UDP ASSOCIATE 实测与透明代理对照](../clash/2026-10-22-UDP全链路-哈希分片队列与NAT映射-SOCKS5-UDP-ASSOCIATE实测与透明代理对照.md)
