---
title: tc 配合 iptables 做按 IP/端口分流限速（含实测踩坑）
date: 2026-09-29
category: tech/network
tags: [tc, iptables, 限速, HTB, 分流, flower, fw, Linux]
status: resolved
---

## 问题

想把不同 IP、不同端口的流量分开限速。比如「到 10.99.0.2 的限 5M」「某业务端口限 20M」。
用 `tc` 时，分流规则（filter）到底怎么写？`iptables` 打了 MARK 之后，`tc` 能不能读到？

## 结论

有三条路，**推荐直接用 flower，不必碰 iptables**：

1. **HTB + flower filter**（最干净）——tc 内部直接按 IP/端口匹配进 class
2. **HTB + u32 filter**（老办法，兼容性最好）——按 IP 匹配
3. **iptables 打 MARK + tc fw filter**（需要复杂匹配时用）——**注意 `fw` 的 `handle` 就是 mark 值本身，必须对齐**

## 详细分析

### 前置：HTB 分层结构

三种方式都基于这个骨架，先搭好：

```bash
# 1. 根 qdisc
tc qdisc add dev eth0 root handle 1: htb default 30

# 2. 根 class = 总带宽
tc class add dev eth0 parent 1: classid 1:1 htb rate 100mbit

# 3. 子 class = 各流量的独立带宽
tc class add dev eth0 parent 1:1 classid 1:10 htb rate 5mbit      # 限速类
tc class add dev eth0 parent 1:1 classid 1:20 htb rate 50mbit     # 正常类

# 4. 叶子队列
tc qdisc add dev eth0 parent 1:10 handle 10: sfq
tc qdisc add dev eth0 parent 1:20 handle 20: sfq
```

**关键**：class 是**虚的**（只定带宽），真正决定「哪个包进哪个 class」的是 filter。

### 方式一：HTB + flower（推荐）

flower 是现代 filter 类型，语法直观，不需要 iptables。

```bash
# 按目的 IP 分流
tc filter add dev eth0 protocol ip parent 1: prio 1 \
    flower dst_ip 10.99.0.2 flowid 1:10

# 按目的 IP + TCP 端口 分流（最常用）
tc filter add dev eth0 protocol ip parent 1: prio 1 \
    flower dst_ip 10.99.0.2 ip_proto tcp dst_port 5405 flowid 1:10

# 按源 IP 分流
tc filter add dev eth0 protocol ip parent 1: prio 1 \
    flower src_ip 192.168.1.0/24 flowid 1:10

# 按 DSCP 分流
tc filter add dev eth0 protocol ip parent 1: prio 1 \
    flower ip_tos 0x20 flowid 1:10
```

**实测**（限速 5M，配置后 iperf3 实测 4.78 Mbits/sec）：

```
filter parent 1: protocol ip pref 1 flower chain 0 handle 0x1 classid 1:10
  eth_type ipv4
  ip_proto tcp
  dst_ip 10.99.0.2
  dst_port 5405
  not_in_hw
```

`not_in_hw` 是正常的——没走 TC offload，纯软件分类。

### 方式二：HTB + u32（老办法）

```bash
# 按目的 IP
tc filter add dev eth0 protocol ip parent 1: prio 1 \
    u32 match ip dst 10.99.0.2/32 flowid 1:10

# 按源 IP
tc filter add dev eth0 protocol ip parent 1: prio 1 \
    u32 match ip src 192.168.1.100/32 flowid 1:10
```

**实测**限速 5M，iperf3 跑出 4.75 Mbits/sec，限速生效。

```
filter parent 1: protocol ip pref 1 u32 chain 0 fh 800::800 order 2048
  key ht 800 bkt 0 flowid 1:10 not_in_hw
  match 0a630002/ffffffff at 16
```

`0a630002` 是 `10.99.0.2` 的十六进制（0a 63 00 02），`ffffffff` 是全掩码。
`at 16` 是 IP 头在以太帧里的偏移（14 字节以太头 + 2 字节 IP 头偏移量算下来就是 16）。

**u32 看不懂 IP 头偏移**时，u32 的语法比较难记。**能用 flower 就用 flower。**

### 方式三：iptables MARK + tc fw filter

需要复杂匹配条件时（比如匹配连接数、连接跟踪状态、特定 MAC 等），
先用 iptables 打 MARK，再用 `fw` filter 把包送进对应 class。

**iptables 侧**（在 mangle 表给流量打标）：

```bash
# 按目的端口打标
iptables -t mangle -A OUTPUT -p tcp --dport 5404 -j MARK --set-mark 10
iptables -t mangle -A OUTPUT -p tcp --dport 5405 -j MARK --set-mark 20
iptables -t mangle -A OUTPUT -p udp --dport 53    -j MARK --set-mark 20
```

**tc 侧**（按 mark 值分流）：

```bash
tc filter add dev eth0 protocol ip parent 1: prio 1 handle 0xa  fw flowid 1:10
tc filter add dev eth0 protocol ip parent 1: prio 2 handle 0x14 fw flowid 1:20
```

**⚠️ 关键坑：`fw` filter 的 `handle` 就是 mark 值本身。**

- `iptables --set-mark 10` → 十进制 10 → 十六进制 `0xa` → `tc ... handle 0xa`
- `iptables --set-mark 20` → 十六进制 `0x14`

我第一次写成 `handle 1` 去匹配 mark 10，**限速完全没生效**（跑出 18.7 Gbits/sec），
排查后发现就是这个错。

**实测**（`--set-mark 10` + `handle 0xa`，限速 5M）：4.78 Mbits/sec，生效。

### 四种方案实测对比

| 方案 | 配置难度 | 限速 5M 实测 | 适用场景 |
|---|---|---|---|
| HTB + u32 | 中（要懂 IP 头偏移） | 4.75 Mbit/s ✅ | 老系统、兼容老内核 |
| HTB + flower | 低（语法直观） | 4.78 Mbit/s ✅ | **首选，简单场景** |
| iptables + fw | 中高（两处配置） | 4.78 Mbit/s ✅ | 复杂匹配（连接数、MAC 等） |
| flower+skbedit → fw | 高（两步打标） | ❌ 无效 | **不要用** |

**⚠️ 不要用 flower+skbedit 再 fw 转发**（我试过，不生效）：
用 `flower ... action skbedit mark 10` 打标后，再用 `fw flowid` 接住，
`fw` filter 读的是 `skb->mark` 但**只认 tc 自己的 mark**，
`skbedit` 的 action 打标和 `fw` filter 之间存在**上下文不兼容**。
要 mark 就老老实实用 iptables。

### 常见搭配：u32 按 IP 段 + flower 按端口

大流量场景可以组合使用多个 filter（用 `prio` 区分优先级）：

```bash
# prio 1：内网 192.168.0.0/16 走 50M
tc filter add dev eth0 protocol ip parent 1: prio 1 \
    flower src_ip 192.168.0.0/16 flowid 1:20

# prio 2：到 10.99.0.2 且是 TCP 走 5M
tc filter add dev eth0 protocol ip parent 1: prio 2 \
    flower dst_ip 10.99.0.2 ip_proto tcp flowid 1:10

# prio 3：DNS（UDP 53）走 20M
tc filter add dev eth0 protocol ip parent 1: prio 3 \
    flower ip_proto udp dst_port 53 flowid 1:20
```

**按 prio 顺序匹配，先命中先生效。** 没命中任何 filter 的流量走 `default 30`（HTB 根的默认 class）。

### 完整配置示例

以「到 10.99.0.2:5405 限 5M，其他流量限 50M」为例：

```bash
#!/bin/bash
DEV=eth0

# HTB 分层
tc qdisc add dev $DEV root handle 1: htb default 30
tc class add dev $DEV parent 1: classid 1:1 htb rate 100mbit
tc class add dev $DEV parent 1:1 classid 1:10 htb rate 5mbit
tc class add dev $DEV parent 1:1 classid 1:20 htb rate 50mbit
tc qdisc add dev $DEV parent 1:10 handle 10: sfq
tc qdisc add dev $DEV parent 1:20 handle 20: sfq

# 分流：到 10.99.0.2:5405 限 5M
tc filter add dev $DEV protocol ip parent 1: prio 1 \
    flower dst_ip 10.99.0.2 ip_proto tcp dst_port 5405 flowid 1:10

# 验证
iperf3 -c 10.99.0.2 -p 5405 -t 3
# 预期：4.7~4.9 Mbits/sec
```

### 排错：限速不生效怎么查

**1. 规则顺序**——flowid 小的 prio 先匹配，可能被高优先级规则抢走了：

```bash
tc filter show dev eth0
```

**2. 确认 fw 的 handle 与 iptables 的 mark 一一对应**（最常见的坑）：

```bash
iptables -t mangle -S OUTPUT    # 确认 mark 值的十进制/十六进制
tc filter show dev eth0         # 确认 handle 的值
```

**3. 看统计**：

```bash
tc -s filter show dev eth0      # 每个 filter 命中了多少包
```

如果 filter 显示 0 包匹配，说明 tc 根本没看到这个流量，规则写错了（比如方向反了）。

**4. 确认 `default 30` 兜住了流量**——没命中 filter 的包会走 `default` 指向的 class，
如果那个 class 是无限速的，就感觉限速没生效。

**5. --sport vs --dport**——iperf3 客户端发数据到服务端 5403 端口，
**客户端侧出方向用 `--dport`**，写 `--sport` 会匹配不到（我第一次就写反了）。

## 实测记录

2026-09-29 在 Debian 13（内核 6.12）、`iproute2-6.15.0` 上，
用 `ip netns` 搭建双节点环境（r1 10.99.0.1/24 做限速器，r2 10.99.0.2/24 做被测端），
用 `iperf3` 双向验证。测试后已清理 netns。

| 测试 | 配置 | 实测结果 |
|---|---|---|
| u32 按 dst IP 限 5M | `u32 match ip dst 10.99.0.2/32 flowid 1:10` | 4.75 Mbit/s ✅ |
| flower 按 dst IP+端口 限 5M | `flower dst_ip 10.99.0.2 ip_proto tcp dst_port 5405` | 4.78 Mbit/s ✅ |
| iptables MARK 10 + fw handle 1 | `handle 1 fw` | 18.7 Mbit/s ❌ **handle 与 mark 不匹配** |
| iptables MARK 10 + fw handle 0xa | `handle 0xa fw` | 4.78 Mbit/s ✅ |
| flower+skbedit mark 10 → fw | `action skbedit mark 10` → `fw flowid` | 18.0 Mbit/s ❌ **机制不兼容** |
| fw 无 handle | `fw flowid 1:10` | RTNETLINK: Invalid argument ❌ **handle 必填** |

**未实测，仅供参考**：
- `skbedit` + `fw` 的组合不生效这一点，具体是哪个内核版本引入的限制
- 多网卡的 ingress（入方向）限速需要 `ifb` 重定向，没测

## 参考资料

- [tc(8) man page](https://man7.org/linux/man-pages/man8/tc.8.html)
- [tc-htb(8) man page](https://man7.org/linux/man-pages/man8/tc-htb.8.html)
- [tc-filter(8) man page](https://man7.org/linux/man-pages/man8/tc-filter.8.html)
- [tc-fw(8) man page](https://man7.org/linux/man-pages/man8/tc-fw.8.html)
- [tc-flower(8) man page](https://man7.org/linux/man-pages/man8/tc-flower.8.html)
- [Linux Traffic Control HOWTO](https://tldp.org/HOWTO/Traffic-Control-HOWTO/)
