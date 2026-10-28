---
title: VXLAN over WireGuard 的 CPE 二层链路：六层分工、wg1432/VXLAN1400/实测1382 的 MTU 逐字节账、nolearning+禁泛洪下的 EVPN 转发与 Type-2/Type-3 精确语义
date: 2026-10-28
category: tech/network
status: resolved
tags: [SDN, SD-WAN, CPE, VXLAN, WireGuard, EVPN, BGP, FRR, Type-2, Type-3, FDB, BUM, MTU, MSS, iptables, nolearning, 网桥]
---

## 问题

一套 CPE 的二层 Overlay 链路分六层：

1. CPE 节点：WAN 口、LAN 口；
2. WireGuard 隧道（wg0）；
3. VXLAN + 网桥（vxlan100 / br100）；
4. FRR（BGP EVPN）；
5. 防火墙（iptables）；
6. 系统自动联动（自动建 peer、自动加 BGP 邻居、自动放行公网 IP）。

模板里的固定参数：**wg0 MTU = 1432，vxlan100/br100 MTU = 1400，mangle 表统一 TCP MSS = 1200**；VXLAN 建口带 `nolearning`，FRR 配置带 `flooding disable`。

要回答的问题：

- 机房 C 的服务器访问机房 A 的服务器，报文到底怎么封装、怎么解封装？
- 1432 / 1400 这组数够不够？MSS 1200 兜住了什么、没兜住什么？
- `nolearning` 和 `flooding disable` 分别关掉了什么？没有泛洪时二层靠什么通？
- EVPN Type-2 与 Type-3 各自的准确含义是什么？

## 结论

- **报文路径是两次 UDP**：内层以太帧先被 VXLAN 封进 UDP 4789，整个 VXLAN 包再被 WireGuard 加密后装进 UDP 51820 发往公网。解密与拆封装严格反序。
- **MTU 账**：wg0 的 1432 是 WireGuard 能承载的内层 IP 包上限；VXLAN 相对内层 IP 增加 50 字节（外层 IP 20 + UDP 8 + VXLAN 8 + 内层以太头 14），所以内层上限是 **1432 − 50 = 1382**，不是 1400。实测中 Linux 直接拒绝在 1432 的 underlay 上把 vxlan 设成 1400（`RTNETLINK: Invalid argument`），内核自动取 1382；`ping -M do -s 1354`（内层 IP 1382）通，`-s 1355`（1383）本地报 `Message too long, mtu=1382`。
- **MSS 1200 兜住的是 TCP**：1200 的 MSS 产生的 IP 包约 1240 字节，远小于 1382，所以网页/SSH/数据库这些 TCP 业务安全；它**不覆盖 UDP 与 ICMP**，大 UDP 包仍会撞 MTU。
- **`nolearning` 只关源 MAC 学习，不关泛洪**：FDB 只能来自静态条目或 EVPN 下发的 `extern_learn` 条目；BUM 复制是另一个开关。
- **`flooding disable` 关掉的是 BUM 复制**：未知单播不再泛洪而是直接丢弃；广播/ARP/DHCP 必须靠 EVPN ARP 抑制、anycast 网关或 DHCP relay 解决。因此在这套配置里，第 4 层不是可选项，而是转发的前置条件。
- **Type-3（IMET）是成员通告**：「我这个 VTEP 属于 VNI 100」，用于发现同 VNI 的远端 VTEP 集合；它不是「往哪里泛洪」的指令。接收方若启用头端复制，才会用这个集合导出复制列表。**Type-2 是 MAC/IP ↔ VTEP 的绑定**，才是单播转发与 ARP 抑制的依据。

## 详细分析

### 一、六层各自解决什么问题

| 层 | 组件 | 职责 | 关键点 |
| --- | --- | --- | --- |
| 1 | CPE WAN/LAN 口 | WAN 接 underlay，LAN 接业务侧 | WAN 提供 WireGuard endpoint 与出口；LAN 是网桥接入侧 |
| 2 | WireGuard（wg0） | 站点间加密 L3 隧道 | VXLAN 的 underlay；VTEP 地址就是 wg0 地址，不是公网地址 |
| 3 | VXLAN + 网桥 | 二层延伸，VNI 区分广播域 | FDB 记录「MAC 在哪个 VTEP 后面」；VNI 两端必须一致 |
| 4 | FRR BGP EVPN | 控制面学习 MAC/IP 与 VTEP 的映射 | Type-2 做绑定、Type-3 做成员发现；可抑制 ARP |
| 5 | iptables | 放行、NAT、MSS 钳制、ACL | 有状态；mangle 表做 MSS 兜底 |
| 6 | 系统自动联动 | 建 peer、建邻居、放行公网 IP | 本质是幂等的期望状态对账；只覆盖自己这端 |

### 二、报文路径：内层以太帧如何变成公网上的双层 UDP

同网点位（A、C 两台服务器处于同一 VNI 的二层网段）：

```text
① 服务器 C 发 IP 包：目的 IP = A 服务器，目的 MAC = A 服务器（或网关 MAC）
② CPE-C 网桥 br100 查 FDB：
   命中（EVPN Type-2 已下发）→ 转发到 vxlan100
   未命中 → 丢弃（nolearning + 禁泛洪下不泛洪）
   ARP 阶段：本地 ARP 抑制按 Type-2 代答；否则 ARP 广播被禁泛洪拦住
③ VXLAN 封装：
   [外层 IP: wg0 地址][UDP 4789][VXLAN 头 8B][内层以太帧（14B + 内层 IP 包）]
④ WireGuard 把整个 VXLAN UDP 包当载荷加密：
   [公网 IP][UDP 51820][WG 头][加密(VXLAN 包)]
⑤ 公网传输；NAT 只看到 UDP 51820，看不到 VXLAN 结构
⑥ CPE-A：WG 解密 → 拆 VXLAN → 内层以太帧
⑦ CPE-A 网桥按目的 MAC 转发到 LAN 口 → A 服务器
```

抓包分工：

```bash
tcpdump -ni <wan> udp port 51820     # 公网侧：只见 WG 头，内层不可见
tcpdump -ni wg0 udp port 4789        # 隧道内：可见 VXLAN 头与 VNI
tcpdump -ni br100 -e arp             # 内层广播/ARP；禁泛洪+抑制时通常看不到跨站 ARP
```

### 三、MTU 逐字节账：1432 → 1382，为什么 1400 设不上

**1432 的来源**（两种常见算法，结果相同）：

```text
PPPoE：1492（PPPoE 有效载荷）− 60（WG：外 IP 20 + UDP 8 + 加密头 32）= 1432
以太  ：1500 − 60 = 1440，再留 8 字节余量 = 1432
```

**VXLAN 的开销**（按内层 IP 包 N 计）：

```text
内层以太帧        = 14 + N
VXLAN 外层 IP 包 = 20(外 IP) + 8(外 UDP) + 8(VXLAN) + (14 + N) = N + 50

要求 N + 50 ≤ 1432  →  N ≤ 1382
```

所以 **vxlan100 / br100 的理论上限是 1382，不是 1400**。这不是纸面推算：

- 在 underlay MTU 1432 的 veth 上创建 VXLAN 并尝试 `mtu 1400`，内核返回 `RTNETLINK answers: Invalid argument`；
- 不设 MTU 时，内核按 lower dev 自动算出 **1382**（`ip link` 显示 `mtu 1382`）；
- `ping -M do -s 1354`（内层 IP 1382）通；`-s 1355`（内层 IP 1383）本地直接报 `Message too long, mtu=1382`；
- 抓包确认正常大包的外层长度为 **1432**，且 DF 位被继承下来。

如果模板里 1400 看起来「生效了」，通常只有两种可能：设置失败但被配置系统忽略（内核实际仍是 1382），或现场的 wg0 实际 MTU 大于 1450。以 1400 为目标时，**必须保证 wg0 ≥ 1450**（内层 1400 + 50）。在 wg0 1432 的前提下，三种选择：

| 选择 | 做法 | 结果 |
| --- | --- | --- |
| 对齐链路 | vxlan100/br100 MTU 设 1382（或保守 1350） | 内层不再超限，UDP/ICMP 也安全 |
| 保持 1400 + MSS 兜底 | 只保证 TCP；UDP 大包由应用控制（QUIC 默认约 1200） | 业务多数可用，但 iperf UDP、探测大包会失败 |
| 提高 wg0 MTU | 仅当 underlay 确定支持（非 PPPoE、无额外封装） | 1500 underlay 时 wg0 最多 1440，对应内层 1390，仍不到 1400 |

边界自测方法（把 `-s` 换算成内层 IP 包 = `-s` + 28）：

```bash
ping -M do -s 1354 <对端>   # 内层 1382 → 外层 1432，应该通
ping -M do -s 1355 <对端>   # 内层 1383 → 外层 1433，应该被拒
tcpdump -ni wg0 -vv 'udp port 4789'   # 核对外层包长与 DF 位
```

### 四、iptables mangle MSS 1200：兜住了 TCP，兜不住 UDP/ICMP

规则（mangle 表、只匹配纯 SYN）：

```bash
# 转发流量
iptables -t mangle -A FORWARD -p tcp --tcp-flags SYN,RST SYN -j TCPMSS --set-mss 1200
# 想同时覆盖本机发起/终结的流量，用 POSTROUTING
iptables -t mangle -A POSTROUTING -p tcp --tcp-flags SYN,RST SYN -j TCPMSS --set-mss 1200
```

为什么 1200 安全：MSS 1200 协商出的 IP 包约 1200 + 20(TCP) + 20(IP) = 1240 字节，小于 1382 的内层上限。代价是 TCP 吞吐会略降（包更小、头部占比更高），换来的是跨运营商、跨 NAT 的稳定。

四个容易踩的点：

1. **只改 SYN**：MSS 在握手中协商，`--tcp-flags SYN,RST SYN` 表示「SYN 置位且 RST 未置位」，即只匹配纯 SYN。
2. **两个方向都要覆盖**：每条 TCP 连接两个方向各有一个 SYN（或 SYN-ACK），只在一个方向钳制只解决一半问题；两端 CPE 都配最稳。
3. **不覆盖 UDP/ICMP**：这正是 18 字节差值仍然存在的原因；大量 UDP 应用（iperf、部分 VPN、探测）需要自己控制报文尺寸。
4. **别拦掉 PMTU 发现**：策略为 DROP 时，要放行 ICMP `fragmentation-needed`，否则路径 MTU 变小后表现为「小包通、大包黑洞」：

   ```bash
   iptables -A FORWARD -p icmp --icmp-type fragmentation-needed -j ACCEPT
   ```

5. **确认后端**：`iptables -V` 显示 `(nf_tables)` 或 `(legacy)`；两者语法一致，规则可用 `iptables-save` 与 `nft list ruleset` 分别查看。

### 五、nolearning 与 flooding disable：一个管学习，一个管复制

| 配置 | 作用 | 关掉之后 | 没有关掉什么 |
| --- | --- | --- | --- |
| VXLAN `nolearning` | 不从收到的帧学习源 MAC | FDB 只能来自静态条目或 EVPN 下发（`extern_learn`） | 不关闭泛洪（复制是另一回事） |
| FRR `flooding disable` | 不把 BUM（广播/未知单播/组播）复制给远端 VTEP | 未知单播直接丢弃；BUM 不再跨站 | 不改变已学到的单播 FDB |

建口示例：

```bash
ip link add vxlan100 type vxlan id 100 dev wg0 dstport 4789 nolearning
ip link set vxlan100 up
bridge fdb show dev vxlan100       # 条目来源：permanent（静态）或 extern_learn（EVPN）
```

这套组合把 EVPN 变成二层转发的**唯一事实来源**，行为随之改变：

- **未知单播 = 丢弃**：目的 MAC 不在 FDB 就不会泛洪出去，等待 Type-2 收敛；
- **ARP 必须代答**：ARP 请求是广播帧，禁泛洪后到不了对端，需要 EVPN ARP 抑制（或 anycast 网关/静态邻居）；
- **DHCP 等广播业务**要配 DHCP relay/helper；
- **收敛窗口内业务不通**：Type-2 到达前首包必丢；
- **MAC 移动**依赖 Type-2 的序列号更新，数据面不会自己重新学。

排障命令：

```bash
bridge fdb get <mac> dev vxlan100                 # 有没有条目、是不是 extern_learn
vtysh -c "show bgp l2vpn evpn route type 2"       # MAC/IP 绑定
vtysh -c "show bgp l2vpn evpn route type 3"       # VTEP 成员
vtysh -c "show evpn mac vni 100"                  # 本 VNI 学到的 MAC
```

### 六、EVPN Type-2 与 Type-3 的精确语义

| 路由 | 路由键 | 表达的意思 | 用途 |
| --- | --- | --- | --- |
| Type-2（MAC/IP Advertisement） | RD + Ethernet Tag + MAC +（可选）IP | 「这个 MAC/IP 挂在我这个 VTEP 后面」 | 单播转发、ARP 抑制、MAC 移动 |
| Type-3（Inclusive Multicast Ethernet Tag） | RD + Ethernet Tag + Originating Router IP（VTEP） | 「我这个 VTEP 属于这个 VNI」 | 成员发现；仅当允许泛洪时，才据此导出头端复制列表 |

一句话区分：**Type-3 回答「谁和我同属一个 VNI」，Type-2 回答「某个 MAC/IP 在哪里」**。把 Type-3 描述成「告诉对端往哪里泛洪」是不准确的——成员集合是它通告的内容，泛洪与否由数据面策略（如 `flooding disable`）决定。

### 七、排障顺序：从公网到内层

1. **公网与 WG 握手**：`wg show wg0` 看 latest handshake 与 endpoint；不通先查 UDP 51820 与防火墙。
2. **wg0 内层 MTU**：`ping -M do -s <边界>`；wg0 本身通但大包不通，多半是 MTU。
3. **VXLAN 外层**：`tcpdump -ni wg0 udp port 4789` 是否有包；没有说明隧道或路由问题。
4. **FDB 与 EVPN**：`bridge fdb get`、`show bgp l2vpn evpn route type 2`；禁泛洪时这一步是硬门槛。
5. **ARP/ND**：`ip neigh`、ARP 抑制是否生效；广播业务是否配了 relay。
6. **TCP MSS 与 PMTU**：`iptables -t mangle -L -n -v` 看命中；确认没有拦 ICMP frag-needed。

## 实测记录

环境：Linux 6.12，两个 netns 用 veth 相连，veth MTU 1432（模拟 wg0 的内层上限），VXLAN id 100、`nolearning`、`df inherit`，两端 vxlan100。

- 创建时指定 `mtu 1400`：`RTNETLINK answers: Invalid argument`（两次，两端均被拒）；不指定时内核自动设置 **mtu 1382**。
- `ping -c 2 10.200.0.2`：0% 丢包（两端 vxlan 接口 up 后）。
- `ping -M do -s 1354`（内层 IP 1382）：0% 丢包。
- `ping -M do -s 1355`（内层 IP 1383）：`ping: sendmsg: Message too long`，`mtu=1382`，100% 丢包。
- 外层抓包：正常大包 `IP ... length 1432`，flags `[DF]`，VXLAN VNI 100。
- `nolearning` 且配置 `remote` 时，FDB 自动存在默认条目：`00:00:00:00:00:00 dst 192.0.2.2 via va0 self permanent`。

## 参考资料

- [一套 SD-WAN 控制器的技术栈逐项介绍：管理面/控制面/数据面各组件职责与最小示例](./2026-10-24-SD-WAN控制器技术栈-管理面控制面数据面各组件职责与最小示例.md)
- [SDN 的 VXLAN Overlay 怎么读：VNI 与 VTEP、远端 ARP 抑制、BGP 下一跳递归，以及面板字段逐项对照](./2026-10-20-SDN-VXLAN-Overlay-面板字段解读.md)
- [WireGuard VPN 介绍与配置](./2026-10-08-WireGuard-VPN-介绍与配置.md)
- [用 netns + WireGuard + BIRD 在一台机器上最小化模拟 SD-WAN](./2026-10-21-netns-WireGuard-BIRD-最小化模拟SD-WAN组网.md)
- [Linux 路由表为什么分多个表：local/main/default 与策略路由（ip rule）详解](./2026-10-08-Linux-路由表-为什么分多个表与策略路由.md)
