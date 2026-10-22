---
title: H3C 交换机 port link-aggregation group 1 是干什么的：成员口入组、二层与三层聚合的完整配置、静态与 LACP 动态聚合对比
date: 2026-10-22
category: ops/deploy
tags: [H3C, 链路聚合, link-aggregation, Bridge-Aggregation, Route-Aggregation, LACP, 交换机, 高可用, 负载分担]
status: open
---

## 问题

H3C 交换机配置里出现 `port link-aggregation group 1`，这条命令到底做了什么？只配这一条能不能形成链路聚合？二层聚合和三层聚合有什么区别？静态聚合和 LACP 动态聚合怎么选？

## 结论

**这条命令的唯一作用：把「当前所在的物理端口」加入编号为 1 的链路聚合组。**

它只是一步「入组」，**不创建聚合接口、不配置聚合模式、不配置 VLAN、也不启用 LACP**。

一条可用的聚合链路 = 下面四件事都做到：

1. **创建聚合接口**：`interface bridge-aggregation 1`（二层）或 `interface route-aggregation 1`（三层）；
2. **成员口入组**：在每个物理口下执行 `port link-aggregation group 1`；
3. **两端配置一致**：速率/双工、链路类型、VLAN、STP 都要对齐；
4. **选聚合模式**：默认静态；要 LACP 就在聚合接口下加 `link-aggregation mode dynamic`。

聚合带来的收益：**总带宽叠加 + 链路冗余**。注意是总带宽——单条 TCP 流仍然只走一条成员链路，跑不到 N 倍。

## 详细分析

### 一、链路聚合解决什么问题

把多条物理链路捆成一条逻辑链路：

```
        ┌── 物理口 1 ──┐
交换机A ─┼── 物理口 2 ──┼─ 交换机B
        └── 物理口 3 ──┘
              ↓
        一条逻辑链路（聚合口）
        · 总带宽 = 各成员之和
        · 任一成员断开，流量自动切到剩余链路
        · 对上层表现为一个接口、一个 MAC、一个 IP
```

三个实际价值：

| 价值 | 说明 |
|---|---|
| **带宽叠加** | 3 条 10G 捆成 30G 的逻辑链路（总带宽，非单流） |
| **链路冗余** | 一条成员断了，业务不中断，STP 也不会重新收敛 |
| **简化管理** | 对端看到的是一个接口，VLAN/路由只需配一份 |

### 二、这条命令到底做了什么、没做什么

命令位置：**物理接口视图**下。

```bash
[Switch] interface gigabitethernet 1/0/1
[Switch-GigabitEthernet1/0/1] port link-aggregation group 1
```

| 项 | 说明 |
|---|---|
| `port` | 表示操作对象是「端口」 |
| `link-aggregation group` | 链路聚合组 |
| `1` | **聚合组编号**，和聚合接口的编号一一对应（组 1 ↔ Bridge-Aggregation1 或 Route-Aggregation1） |

**它做的**：把当前物理口标记为「1 号聚合组的成员」。

**它不做的**：

- 不创建 `Bridge-Aggregation 1` / `Route-Aggregation 1` 这个逻辑接口；
- 不决定这个组是二层还是三层（由聚合接口的类型决定）；
- 不启用 LACP（默认静态聚合）；
- 不配置 VLAN、IP、STP；
- 不保证对端也做了聚合。

> 多数 Comware V7 版本在引用一个不存在的组时会自动创建二层聚合组，但**显式创建聚合接口更稳妥**——可以先把 VLAN、模式、描述配好，再逐个加成员口。不同版本对「组不存在时是否自动创建」的行为可能不同，显式创建能规避这个差异。

**与其他厂商/系统的对应关系：**

| 系统 | 等价动作 |
|---|---|
| H3C | `port link-aggregation group 1` |
| 华为 | `interface Eth-Trunk 1` 后 `eth-trunk 1`（成员口视图） |
| Cisco | `channel-group 1 mode active/on` |
| Linux | 把网卡加入 bond：`ip link set eth1 master bond0` |

### 三、二层聚合完整配置（Bridge-Aggregation）

最典型的服务器接入 / 交换机互联场景。**两端都要配，且配置对称。**

交换机 A：

```bash
# 1. 创建二层聚合接口
[SwitchA] interface bridge-aggregation 1

# 2. 在聚合接口上配二层属性（不要在成员口上各配各的）
[SwitchA-Bridge-Aggregation1] port link-type trunk
[SwitchA-Bridge-Aggregation1] port trunk permit vlan 10 20

# 3. 选聚合模式：动态 = LACP
[SwitchA-Bridge-Aggregation1] link-aggregation mode dynamic
[SwitchA-Bridge-Aggregation1] quit

# 4. 物理成员口入组
[SwitchA] interface gigabitethernet 1/0/1
[SwitchA-GigabitEthernet1/0/1] port link-aggregation group 1
[SwitchA-GigabitEthernet1/0/1] quit
[SwitchA] interface gigabitethernet 1/0/2
[SwitchA-GigabitEthernet1/0/2] port link-aggregation group 1
```

交换机 B 做同样的配置（接口编号可以不同，组号建议一致，便于对照）。

**要点：VLAN、链路类型配在聚合接口上，成员口保持默认。** 成员口单独配 VLAN 很容易和聚合接口不一致，结果就是端口 `Unselected`。

### 四、三层聚合完整配置（Route-Aggregation）

聚合口需要直接配 IP、跑路由时用三层聚合：

```bash
[Switch] interface route-aggregation 1
[Switch-Route-Aggregation1] ip address 10.0.0.1 30
[Switch-Route-Aggregation1] quit

[Switch] interface gigabitethernet 1/0/1
[Switch-GigabitEthernet1/0/1] port link-aggregation group 1
[Switch] interface gigabitethernet 1/0/2
[Switch-GigabitEthernet1/0/2] port link-aggregation group 1
```

二层聚合 vs 三层聚合：

| | 二层聚合 | 三层聚合 |
|---|---|---|
| 聚合接口 | `Bridge-Aggregation N` | `Route-Aggregation N` |
| 承载 | 以太网帧，按 VLAN 转发 | IP，直接作为路由接口 |
| 上面能配 | `port link-type` / `port trunk permit vlan` | `ip address` |
| 典型用途 | 交换机互联、服务器多网卡接入 | 三层互联、需要聚合带宽的路由口 |

**同一个组号不能同时是二层和三层**——组的类型由先创建的聚合接口决定。

### 五、静态聚合 vs 动态聚合（LACP）

H3C 默认是**静态聚合**；在聚合接口下加 `link-aggregation mode dynamic` 才启用 LACP。

| | 静态聚合 | 动态聚合（LACP） |
|---|---|---|
| 协商报文 | 无 | LACP PDU |
| 对端要求 | 也必须静态聚合 | 也必须动态聚合 |
| 故障检测 | 只看物理层 up/down | 能发现「物理层 up 但对端已不可用」 |
| 单向故障 | **可能黑洞** | 能检测并摘除成员 |
| 配置 | 默认，无需额外命令 | `link-aggregation mode dynamic` |
| 推荐度 | 对端不支持 LACP 时用 | **优先选它** |

**两端模式必须一致**：

- 一端静态、一端动态 → 动态侧收不到 LACP PDU，成员口不会被选中，聚合起不来；
- 两端都动态但一端是 passive、另一端也 passive（部分实现）→ 需要至少一端 active。

LACP 相关调优（按需）：

```bash
[Switch] lacp system-priority 32768          # 系统优先级，越小越优先
[Switch-GigabitEthernet1/0/1] lacp port-priority 32768   # 成员口优先级
[Switch-GigabitEthernet1/0/1] lacp period short          # 快速检测（约 1 秒）
```

成员口数量有上限：**通常最多 8 个端口处于 Selected（转发）状态**，超出的作为备份成员（Unselected），具体看平台型号。

### 六、成员口能不能加入：一致性要求

一个物理口想从 `Unselected` 变成 `Selected`，必须和聚合接口保持一致：

| 检查项 | 不一致的后果 |
|---|---|
| **速率 / 双工** | 不能加入，或加入后不选中 |
| **链路类型**（access / trunk / hybrid） | 不选中 |
| **VLAN 放行列表** | 不选中 |
| **STP 设置**（边缘口、BPDU 保护等） | 不选中 |
| **MTU / Jumbo Frame** | 可能出现大包不通 |
| **端口是否被镜像等特殊功能占用** | 不能加入 |

另外两个硬性条件：

- 成员口必须是**物理口**，不能是已经聚合过的逻辑口；
- 同一成员口只能属于**一个**聚合组。

### 七、验证：三条 display 命令

```bash
# 1. 聚合组总览：组号、模式、成员数、Selected/Unselected
display link-aggregation summary

# 2. 详细状态：每个成员口是否 Selected，以及未选中的原因
display link-aggregation verbose

# 3. 成员口逐个看
display link-aggregation member-port

# 4. 聚合接口本身的状态和流量
display interface bridge-aggregation 1
```

`display link-aggregation verbose` 是最有用的一条，输出里会直接写出成员口的状态和原因，例如：

```
Port                Status     Reason
GE1/0/1             Selected
GE1/0/2             Unselected  The port's link type is different from the aggregate interface
```

**排查聚合问题，先看这一条**，比逐条猜配置快得多。

### 八、负载分担：哈希算法与单流限制

聚合组内部按哈希把流量分到各成员链路：

```bash
# 全局配置负载分担模式（不同平台支持的关键字不同）
[Switch] link-aggregation global load-sharing mode source-ip destination-ip
```

| 层次 | 常见默认哈希 |
|---|---|
| 二层转发 | 源 MAC + 目的 MAC |
| 三层转发 | 源 IP + 目的 IP |
| 四层 | 可加入源/目的端口（部分平台） |

**关键认知：哈希是按「流」算的，不是按「包」轮询。**

- 一条 TCP 连接的五元组固定 → 永远落同一条成员链路 → **单流上限 = 单条链路带宽**；
- 想跑满总带宽，必须**多流并发**（如 `iperf3 -P 8`）；
- 流数量少时，哈希可能不均，出现「一条链路满、另一条空闲」。

这和 ECMP、Linux bonding 的哈希限制是同一回事。

### 九、排错：聚合起不来怎么按顺序查

**现象**：聚合接口 up，但业务不通；或带宽没有叠加；或成员口一直是 Unselected。

**排查步骤：**

1. **看成员口状态**
   ```bash
   display link-aggregation verbose
   ```
   先确认是 `Selected` 还是 `Unselected`，以及 Reason 列写的原因。

2. **对齐两端模式**
   ```bash
   display link-aggregation summary
   ```
   一端静态、一端动态是最常见的错配。

3. **对齐成员口属性**
   速率/双工、链路类型、VLAN 放行列表、STP。重点是「聚合接口上配了，成员口上又单独配了不一样的」。

4. **确认对端也做了聚合**
   一端聚合、一端当普通口用，可能部分通、部分不通，或直接环路/黑洞。

5. **查物理层**
   ```bash
   display interface gigabitethernet 1/0/1
   ```
   看有没有错包、CRC、光功率告警。

6. **查 STP**
   聚合口参与 STP 时，成员口不应再被 STP 独立阻塞；边缘口/根保护配置要一致。

**修复命令（常见三类）：**

```bash
# 模式不一致：统一改成动态
[Switch-Bridge-Aggregation1] link-aggregation mode dynamic

# 成员口有残留配置：清掉再入组
[Switch-GigabitEthernet1/0/1] undo port link-aggregation group 1
[Switch-GigabitEthernet1/0/1] default
[Switch-GigabitEthernet1/0/1] port link-aggregation group 1

# VLAN 不一致：统一在聚合接口上配
[Switch-Bridge-Aggregation1] port link-type trunk
[Switch-Bridge-Aggregation1] port trunk permit vlan 10 20
```

**验证方案：**

```bash
display link-aggregation verbose          # 全部成员 Selected
display interface bridge-aggregation 1    # 接口 up，速率是成员之和
# 拔掉一条成员链路，业务应不中断，剩余成员继续转发
```

### 十、和 Linux bonding 的对应关系

| H3C | Linux bonding | 说明 |
|---|---|---|
| 动态聚合（LACP） | `mode 4`（802.3ad） | 都靠 LACP 协商，最接近 |
| 静态聚合 | 无完全等价模式 | 最接近 `balance-xor`：纯哈希、无协商 |
| 主备需求 | `mode 1`（active-backup） | H3C 侧可用「只保留一个 Selected 成员」实现类似效果 |

LACP 的协议细节（为什么只有 802.3ad 必须配 LACP、报文交互过程）见
[Linux bonding 网卡绑定](../../tech/network/2026-09-29-Linux-bonding-网卡绑定详解.md)。

### 十一、六个常见坑

1. **只配了 `port link-aggregation group 1`，没建聚合接口** —— 逻辑接口不存在，业务无从谈起。
2. **两端模式不一致**（静态 vs 动态）—— 动态侧永远选不上成员。
3. **在成员口上单独配 VLAN** —— 和聚合接口不一致，成员口 Unselected。
4. **以为单流能跑 N 倍带宽** —— 哈希按流固定，单流只走一条成员链路。
5. **静态聚合下的单向故障** —— 物理层还 up，但对端已不转发，静态聚合检测不到，流量被黑洞。
6. **聚合口和成员口都配 STP 相关参数** —— 两边不一致会导致成员口不选中，或聚合口状态异常。

## 参考资料

- [H3C 文档中心：以太网链路聚合配置指导](https://www.h3c.com/cn/Service/Document_Software/Document_Center/)
- [IEEE 802.1AX — Link Aggregation](https://standards.ieee.org/ieee/802.1AX/10582/)
- [Linux bonding 网卡绑定：七种模式逐个详解、LACP 为什么只有 802.3ad 需要、核心参数、配置与故障排查](../../tech/network/2026-09-29-Linux-bonding-网卡绑定详解.md)
- [华为接入交换机配置归纳：IRF 堆叠、VPN 实例、BFD MAD 与两种接入场景对比](./2026-10-08-华为接入交换机配置归纳.md)
- [华为交换机查看端口流量：实时速率、历史峰值 Peak rate、利用率与采样窗口](./2026-10-10-华为交换机查看端口流量与峰值.md)
