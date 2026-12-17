---
title: 华为交换机 RoCE 功能是什么：无损以太网里的 PFC、ECN、ETS、Buffer、PFC 死锁与风暴防护，DCQCN 如何配合，RoCEv1 与 RoCEv2 的区别及配置排错
date: 2026-12-16
category: tech/network
tags: [RoCE, RoCEv2, RDMA, 华为, 交换机, CloudEngine, 无损网络, PFC, ECN, DCQCN, ETS, 拥塞控制, 无损队列]
status: resolved
---

## 问题

华为交换机上的「RoCE 功能」到底是什么？开了它是不是就能跑 RDMA？PFC、ECN、DCQCN、ETS 分别是谁在做什么？为什么 RoCE 需要「无损网络」？怎么配、怎么看、常见故障怎么排？

## 结论

**RoCE = RDMA over Converged Ethernet**（融合以太网上的远程直接内存访问）。它让服务器网卡（RNIC）绕过 CPU，直接读写远端内存，要求**低时延、不能丢包**。

**交换机本身不执行 RDMA 应用**。华为交换机上的「RoCE 功能」是一套**无损以太网能力包**，让 RoCEv2 流量在交换机里不因为拥塞丢包：

| 能力 | 作用 | 一句话 |
|---|---|---|
| **PFC**（802.1Qbb） | 按优先级逐队列反压上游 | **防丢包**：队列快满就让上游暂停发 |
| **ECN** | 出方向队列拥塞时给 IP 包打 ECN 标记 | **通知降速**：让网卡端的 DCQCN 降发送速率 |
| **ETS**（802.1Qaz） | 优先级组带宽分配 | 给无损队列保带宽 |
| **Buffer 管理** | 入口/出口缓冲、Headroom | 给 PFC 留出反应时间，防止来不及暂停就丢包 |
| **PFC 死锁检测/恢复** | 检测 PFC 循环等待并恢复 | 防止无损队列互相卡死 |
| **PFC 风暴抑制** | 限制 PFC 帧泛洪 | 防止一个坏网卡把整网拖死 |
| **优先级映射** | 802.1p / DSCP → 队列 | 保证 RoCE 流量进的是无损队列 |

**三个关键认知：**

1. **PFC 和 ECN 不是二选一**：PFC 兜底防丢包，ECN + DCQCN 做常态拥塞控制；只有 PFC 没有 ECN，容易触发频繁反压甚至死锁。
2. **RoCE 需要端到端一致**：服务器网卡、接入交换机、核心交换机都要对同一个优先级/RoCE 队列做同样配置；只开一段等于没开。
3. **RoCEv2 是 UDP/IP（目的端口 4791），可以跨三层路由；RoCEv1 是二层以太网（EtherType 0x8915），不能路由。**

## 详细分析

### 一、先分清：RoCE 是网卡的事，交换机提供无损网络

```
服务器 A                     接入交换机                  核心交换机                  服务器 B
RNIC ── RoCE 流 ──►  PFC/ECN/Buffer ── 路由 ──  PFC/ECN/Buffer ── RoCE 流 ──► RNIC
 │
 ├── 发送端：DCQCN 按 ECN 降速
 └── 接收端：收到包往内存写，不经过 CPU
```

- **服务器侧**：RoCE 网卡（Mellanox ConnectX、华为 IN200/SP 系列等）+ 驱动；
- **交换机侧**：提供无损队列，保证包在交换机里不丢、时延可控；
- **应用侧**：RDMA 程序（NCCL、AllReduce、分布式存储、NVMe-oF、数据库等）；
- **管理侧**：华为 iMaster NCE-Fabric 或交换机 CLI 做 RoCE 网络编排、监控。

**所以「华为交换机开启了 RoCE 功能」不等于「网卡自动跑 RDMA」**——它只是把网络的 PFC、ECN、队列、缓冲配好，让 RDMA 流量具备无损条件。

### 二、为什么 RDMA 需要无损网络

| | TCP/IP | RoCE（RDMA） |
|---|---|---|
| 通信路径 | 内核协议栈，CPU 参与收发 | 网卡直接读写内存，绕过 CPU |
| 时延 | 几十微秒到毫秒 | 微秒级 |
| 丢包恢复 | TCP 重传，能忍 | **RDMA 对丢包极敏感**，重传代价高、时延抖动大 |
| 拥塞控制 | TCP 拥塞窗口 | DCQCN（依赖交换机 ECN 标记） |
| 网络要求 | 尽力而为即可 | **无损**：不能因队列溢出丢包 |

RDMA 的吞吐和时延建立在「包能按序到达、交换机不丢包」的前提上。一旦交换机出口队列满，传统交换机会尾丢弃，RDMA 性能会断崖式下降。

所以无损网络干两件事：

1. **PFC 兜底**：队列快满时，向上游发暂停帧，让上游别再发；
2. **ECN + DCQCN 常态控速**：在队列真正满之前，给包打拥塞标记，让发送端网卡主动降速。

### 三、PFC：按优先级逐队列反压

PFC（Priority-based Flow Control，IEEE 802.1Qbb）是 802.3x 流控的升级版：

| | 802.3x 流控 | PFC |
|---|---|---|
| 粒度 | 整个端口 | **按 802.1p 优先级**（8 个队列） |
| 影响 | 一暂停全端口停 | 只暂停某一个优先级 |
| 用途 | 防止端口缓冲溢出 | 给 RoCE 这类无损流量单独开 |

工作过程：

```
下游交换机端口队列快满
  → 向上游发 PFC Pause（针对 priority 3）
    → 上游停止发送 priority 3 的帧
      → 其他优先级（普通业务）不受影响
```

几个关键点：

- **PFC 是按优先级开的**，RoCE 通常规划在某个优先级（常见 priority 3），普通流量走其他队列；
- **PFC 需要 Headroom 缓冲**：从发出 pause 到上游真正停发有时间差，这期间到达的包要能放下；Headroom 不够仍会丢包；
- **PFC 会传播反压**：下游一停，上游也停，再上游也停，可能形成 Head-of-Line 阻塞；
- **PFC 死锁**：多个交换机/端口互相等待对方释放缓冲，形成循环依赖，无损队列全部卡死。华为交换机提供 **PFC 死锁检测与自动恢复**；
- **PFC 风暴**：某块网卡或链路故障，疯狂发 pause 帧，可能把整网拖慢。需要 **PFC 风暴抑制/告警**。

### 四、ECN + DCQCN：主动降速

**ECN（Explicit Congestion Notification）** 是 IP 层的拥塞标记：

1. 交换机出方向队列超过阈值时，不丢包，而是把 IP 头的 ECN 位从 `ECT(0)` 改成 `CE(1)`；
2. 接收端网卡看到 CE 标记，通过拥塞通知消息（CNP）告诉发送端；
3. 发送端网卡的 **DCQCN** 算法降低发送速率；
4. 队列回落后，再逐步恢复速率。

| | PFC | ECN + DCQCN |
|---|---|---|
| 触发点 | 队列快满 | 队列超过较早的阈值 |
| 动作 | 反压上游，暂停发送 | 标记拥塞，让发送端降速 |
| 粒度 | 端口/优先级 | 单条流（端到端） |
| 风险 | 反压传播、死锁、风暴 | 阈值设置不当会降速过度或来不及降速 |
| 角色 | **兜底** | **常态拥塞控制** |

**ECN 阈值怎么设**：太低，流量稍大就降速，吞吐上不去；太高，等标记时队列已经接近满，PFC 被频繁触发。华为部分交换机提供 **AI ECN**（智能无损网络/iLossless）按流量动态调整阈值，减少手工调参。

### 五、ETS 与 Buffer：带宽和缓冲

- **ETS（Enhanced Transmission Selection，802.1Qaz）**：把 8 个优先级队列分成优先级组，给每组分配带宽比例。给 RoCE 队列保底带宽，避免被普通流量挤占。
- **Buffer 管理**：交换机缓冲按队列/优先级分配，RoCE 队列需要足够大的 **Headroom** 和动态缓冲；缓冲太小，PFC 来不及生效就丢包；全给 RoCE，普通流量又容易丢包。
- 华为交换机通常通过 **缓存水线/Headroom 配置** 或 RoCE 一键模板来设置，不是只开一个开关。

### 六、RoCEv1 与 RoCEv2

| | RoCEv1 | RoCEv2 |
|---|---|---|
| 封装 | 以太网二层，EtherType `0x8915` | UDP/IP，目的端口 **4791** |
| 能否跨三层路由 | **不能** | **能** |
| 依赖 | 纯二层，同一广播域 | IP 可达即可，可跨 leaf/spine |
| DSCP | 无 | 可打 DSCP（常见规划如 26），供 QoS 映射 |
| 现代数据中心 | 基本不用 | **主流** |

RoCEv2 让无损网络可以跨三层组网（比如 VXLAN/EVPN 数据中心），但也带来新问题：**DSCP 映射、MTU、ECN 标记必须端到端一致**。

### 七、华为交换机 RoCE 功能具体包含什么

华为 CloudEngine 数据中心交换机上的 RoCE/无损网络能力，通常包括：

| 功能 | 说明 |
|---|---|
| PFC | 按优先级开启 PFC；可配置 PFC 优先级、PFC 死锁检测、PFC 风暴抑制 |
| ECN | 队列 ECN 标记；部分型号支持 AI ECN 动态阈值 |
| ETS | 优先级组带宽调度 |
| Buffer/水线 | 缓存分配、Headroom、动态缓冲 |
| QoS 映射 | 802.1p / DSCP 到队列的映射，保证 RoCE 进无损队列 |
| 监控 | PFC 帧统计、ECN 计数、队列丢包、Telemetry |
| 组网 | RoCEv2 over 三层/VXLAN、EVPN 等 |

部分华为交换机支持 **iLossless 智能无损网络**：通过 AI ECN、动态 PFC 阈值等减少人工调参，通常配合 iMaster NCE-Fabric 使用。

### 八、配置思路（以华为 CloudEngine 为例）

不同 CloudEngine 型号和 VRP 版本的命令差异较大，下面是**配置对象**和典型写法，实际以设备 `?` 和对应版本配置指南为准：

| 步骤 | 配什么 | 典型命令/位置（示例） |
|---|---|---|
| 1 | 规划 RoCE 优先级 | 例：802.1p priority 3，DSCP 26（按网卡和业务统一） |
| 2 | 优先级映射 | 把该 DSCP/802.1p 映射到队列 3 |
| 3 | 接口开 PFC | 接口视图：`priority-flow-control enable`、`priority-flow-control priority 3` |
| 4 | 队列开 ECN | 队列视图：`qos queue 3 ecn`（部分版本写法不同） |
| 5 | 缓存/Headroom | 按型号的 RoCE 模板或水线配置，保证 PFC 反应时间 |
| 6 | PFC 保护 | 开 PFC 死锁检测/恢复、PFC 风暴抑制与告警 |
| 7 | ETS | 给无损队列保底带宽（按需） |
| 8 | 端到端 | 接入、核心、服务器网卡用同一优先级/DSCP/ECN 配置 |

**最容易漏的是第 8 步**：只在接入交换机开 PFC，核心没开，或者服务器网卡把 RoCE 流量发了另一个优先级，无损链路就断了。

VXLAN/EVPN 场景还要注意：

- RoCEv2 的 UDP 4791 端口要在 VXLAN 外层封装下保持可达；
- **MTU**：VXLAN 加 50 字节封装头，RoCE 大包容易触发分片/丢包，要统一规划；
- DSCP 在隧道内外层的映射要一致（outer DSCP 常按 inner 复制）。

### 九、怎么验证和监控

交换机侧（命令名随版本略有差异）：

```bash
display priority-flow-control                  # PFC 开关与优先级
display priority-flow-control statistics       # PFC pause 帧计数
display qos queue-statistics interface 100GE1/0/1   # 队列收发/丢弃
display interface 100GE1/0/1                   # 错包、丢包、速率
display ecn statistics                         # ECN 标记计数（部分版本）
```

关注：

- **PFC pause 帧是否持续增长**：偶发正常，持续大量增长说明拥塞或 PFC 传播；
- **队列 Discard 是否增长**：Headroom/缓冲不够，或 PFC 没覆盖到；
- **ECN 标记数**：有标记说明 DCQCN 在工作；标记暴增可能阈值太低；
- **PFC 死锁告警 / 风暴告警**：有则先处理，否则可能整片无损队列卡死。

服务器侧（以 Mellanox/RoCE 网卡为例）：

```bash
ethtool -S ens1f0 | grep -iE 'pause|pfc|prio3|ecn'
mlnx_qos -i ens1f0                             # 看网卡 PFC/ECN 配置
cat /sys/class/net/ens1f0/ecn/roce_np/enable/3 # 网卡 ECN 开关（OFED）
ibv_devinfo                                    # RDMA 设备状态
ib_write_bw -d mlx5_0 --report_gbits           # 打流测吞吐
```

**验证顺序**：先确认网卡和交换机对同一优先级开了 PFC/ECN，再确认链路无丢包，再压测看吞吐和 PFC/ECN 计数。

### 十、常见坑

1. **只开 PFC，不开 ECN**——拥塞只能靠 PFC 硬反压，容易传播和死锁；
2. **只开 ECN，不开 PFC**——流量突发超过缓冲仍会丢包；
3. **优先级不一致**——网卡发 priority 3，交换机把 3 映射到普通队列，无损配置白做；
4. **只在一段开**——接入开了、核心没开，端到端仍会丢；
5. **把普通流量也放进无损队列**——普通 TCP 流量被 PFC 反压，导致 Head-of-Line 阻塞；
6. **Headroom 不够**——PFC 发出到上游停发的时间差内，包仍然溢出；
7. **不配 PFC 死锁检测**——PFC 循环依赖时整个无损队列卡死，业务全停；
8. **ECN 阈值拍脑袋**——太低吞吐上不去，太高来不及降速；
9. **VXLAN 下 MTU 没算**——RoCE 大包被分片，性能骤降；
10. **NIC 没开 RoCE/ECN/PFC**——交换机全配好，服务器网卡默认是 lossy 队列，照样跑不出 RDMA 性能。

## 排错：RoCE 跑不起来 / 性能差

**现象**：RDMA 建链失败、吞吐远低于线速、时延抖动大、PFC 计数暴涨、或偶发丢包重传。

**排查步骤**：

1. **先确认 RDMA 本身正常**

   ```bash
   ibv_devinfo
   ib_write_bw -d mlx5_0 --report_gbits
   ```

   单机/直连能跑满 → 网络配置问题；直连也跑不满 → 网卡/驱动/RoCE 模式问题。

2. **确认网卡侧 PFC/ECN 配置**

   ```bash
   mlnx_qos -i ens1f0
   ethtool -S ens1f0 | grep -i pause
   ```

3. **确认交换机侧优先级映射**

   RoCE 用的 DSCP/802.1p 是否映射到开了 PFC/ECN 的队列。

4. **确认 PFC 覆盖端到端每一跳**

   接入、核心、服务器网卡是否同一优先级；中间有没有普通交换机/路由器没开 PFC。

5. **看 PFC/ECN/丢弃计数**

   ```bash
   display priority-flow-control statistics
   display qos queue-statistics interface 100GE1/0/1
   display interface 100GE1/0/1
   ```

   - 队列 Discard 增长 → 缓冲/Headroom 或 PFC 覆盖问题；
   - PFC pause 持续增长 → 某处拥塞或 PFC 传播；
   - ECN 标记为 0 → 队列没开 ECN 或阈值太高。

6. **查 MTU / VXLAN**

   RoCEv2 走 VXLAN 时确认外层 MTU 足够，分片会严重拖慢 RDMA。

7. **查 PFC 死锁/风暴告警**

   先处理告警，再谈调优。

**修复方向**：

| 原因 | 修复 |
|---|---|
| 优先级映射错 | 统一 DSCP/802.1p → 队列映射 |
| 某跳没开 PFC | 端到端补齐 |
| 缓冲/Headroom 不足 | 按型号配置 RoCE 缓存模板或增大 Headroom |
| ECN 阈值不当 | 调阈值或开 AI ECN |
| 普通流量进无损队列 | 重新规划队列，只让 RoCE 进无损队列 |
| MTU 不够 | 调大外层 MTU 或减小 RoCE 包长 |
| 网卡未开 PFC/ECN | 网卡侧开启对应优先级（`mlnx_qos` / OFED 参数） |

**验证方案**：

```bash
# 压测
ib_write_bw -d mlx5_0 --report_gbits
# 观察交换机 PFC/ECN/丢包计数稳定
display priority-flow-control statistics
display qos queue-statistics interface 100GE1/0/1
```

## 参考资料

- [IEEE 802.1Qbb — Priority-based Flow Control](https://standards.ieee.org/ieee/802.1Qbb/5178/)
- [IEEE 802.1Qaz — Enhanced Transmission Selection](https://standards.ieee.org/ieee/802.1Qaz/5179/)
- [RFC 3168 — The Addition of Explicit Congestion Notification (ECN) to IP](https://www.rfc-editor.org/rfc/rfc3168)
- [RoCEv2 协议规范（IBTA）](https://www.infinibandta.org/)
- [华为 CloudEngine 交换机 RoCE 配置指南](https://support.huawei.com/enterprise/zh/doc/EDOC1100086551)
- [华为 iMaster NCE-Fabric 智能无损网络](https://support.huawei.com/enterprise/zh/doc/EDOC1100086552)
- [VPC 网络是什么：云上虚拟私有云的 CIDR 与 VXLAN Overlay](./2026-11-30-VPC网络是什么-云上虚拟私有云的CIDR子网路由网关对等连接与安全组-以及和Cisco-vPC的区别.md)
- [SDN 的 VXLAN Overlay 怎么读：VNI 与 VTEP、ARP 抑制与 BGP 下一跳递归](./2026-10-20-SDN-VXLAN-Overlay-面板字段解读.md)

## 一句话总结

华为交换机上的 RoCE 功能不是「跑 RDMA 的协议」，而是给 RDMA 流量铺一条**无损以太网**：PFC 按优先级反压防丢包，ECN 标记拥塞让网卡 DCQCN 降速，ETS 和 Buffer 保证带宽与缓冲，PFC 死锁检测/风暴防护兜住异常；只有服务器网卡、接入、核心端到端都按同一个优先级配齐，RoCEv2 才能稳定跑出微秒级时延。
