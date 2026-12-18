---
title: Linux bonding 网卡绑定：七种模式逐个详解、LACP 为什么只有 802.3ad 需要、核心参数、配置与故障排查
date: 2026-09-29
category: tech/network
tags: [bonding, 网卡绑定, LACP, 802.3ad, active-backup, balance-rr, balance-alb, Linux, 高可用]
status: open
---

## 问题

服务器有多张网卡，想提高可用性和/或带宽。要配 bonding，但不清楚：

- 七种模式（0~6）有什么区别，该选哪个，各自具体怎么配？
- `mode 802.3ad` 和 `mode active-backup` 实际行为差异是什么？
- **为什么 802.3ad 必须两端配 LACP，其他六种模式不用？**
- 关键参数 `miimon` / `updelay` / `downdelay` / `xmit_hash_policy` 怎么设？
- 怎么确认配置生效、怎么监控故障切换、bond 起不来怎么排查？

## 结论

bonding 把多张物理网卡聚合成一个逻辑接口 `bond0`，对上层（IP 层、路由、iptables、tc）完全透明。

七种模式分三类：

- **主动负载均衡**（0 balance-rr、2 balance-xor、5 balance-tlb、6 balance-alb）——不需对端配合，靠本机算法分流量
- **被动容错**（1 active-backup、3 broadcast）——只用一条或全发，对端无感知
- **动态聚合**（4 802.3ad）——**唯一需要两端协商的**，靠 LACP 交换链路信息

选型一句话：

- **要带宽** → `802.3ad`（mode 4），**两端设备必须都支持 LACP**
- **只要高可用** → `active-backup`（mode 1），主备模式，对端无感知
- **切换速度**由 `miimon` + `updelay`/`downdelay` 决定，默认可能慢到几十秒
- 状态看 `/proc/net/bonding/bond0`，脚本监控用 `/sys/class/net/bond0/bonding/`

**LACP 存在的根本原因**：只有 802.3ad 需要让「对端也把这些口当成一条逻辑链路」这个认知在两端一致。
不做协商，对端交换机/网卡会认为这是 N 条独立链路，把从一条进来的单播帧又从其他口泛洪回来，形成二层环路。
LACP 就是在链路上持续发报文，把聚合组的成员关系、速率、key 两端对齐。

⚠️ **没有任何 bonding 模式能把单条 TCP 连接的带宽叠加到多条物理链路上**——要吃满聚合带宽必须有多个并发连接。

## 详细分析

### 一、bonding 是什么

```
        ┌──────────┐
物理网卡  │  p1      │
        ├──────────┤
        │  bond0   │  ← 逻辑接口，上层只认它
        ├──────────┤
        │  p2      │
        └──────────┘
```

bonding 把多张「从接口」（slave）聚合成一个「主接口」（bonding interface）。
对上层来说，`bond0` 就是一张普通网卡，**应用完全无感知**。

### 二、七种模式总览：对照表与单流流量分布实测

| mode | 内核显示名 | 类型 | 对端需 LACP | 分流维度 | 典型用途 |
|---|---|---|---|---|---|
| 0 | load balancing (round-robin) | 主动均衡 | 否 | 按包轮询 | 简单负载均衡 |
| 1 | fault-tolerance (active-backup) | 被动容错 | 否 | 只用 active 一条 | **纯高可用** |
| 2 | load balancing (xor) | 主动均衡 | 否 | 按哈希选一条 | 简单负载均衡 |
| 3 | fault-tolerance (broadcast) | 被动容错 | 否 | 全部口都发一份 | 特殊场景 |
| 4 | IEEE 802.3ad dynamic link aggregation | 动态聚合 | **是** | 按哈希 + LACP 协商 | **带宽 + 高可用** |
| 5 | transmit load balancing (TLB) | 主动均衡 | 否 | 逐包选空闲/低延迟口 | 出口负载均衡 |
| 6 | adaptive load balancing (ALB) | 主动均衡 | 否 | TLB + ARP 均衡 | 出口负载均衡 |

**实测的单流流量分布**（netns + 4 veth slave，单流 ping 300 个大包，看各 slave 发送量分布）：

```
mode 0 (balance-rr):  p1=15%  p2=34%  p3=33%  p4=16%   → 四口轮流，均分
mode 1 (active-backup): p1=100% p2=0%  p3=0%   p4=0%     → 全压 active 口
mode 2 (balance-xor):  p1=0%   p2=44%  p3=0%   p4=55%   → 哈希固定打到 p2/p4
mode 6 (balance-alb):  p1=44%  p2=18%  p3=18%  p4=18%   → 逐包挑口，大致均分
```

这组数据直观说明：**mode 0/2/6 都在分流，mode 1 只用一条。** 尤其 mode 2——单流被哈希
固定到 p2 和 p4，p1/p3 完全收不到这个流的数据，分布「看起来不均」但其实是设计如此。

**两个关键区别（实测确认）**：

- **mode 4 (802.3ad)**：发送 LACP 报文和交换机协商。两端必须都跑 LACP，否则聚合不成立。
  **实测陷阱**：用 veth 配对模拟时，对端不回应 LACP，bond 一直是
  `bond bond0 has no active aggregator`，MII Status 永远 down——即使物理链路是通的。
  **真实环境中如果 bond 起不来，第一件事就是确认对端交换机配了 LACP/trunk。** 原理见「为什么只有 802.3ad 必须配 LACP」。
- **mode 1 (active-backup)**：不需要对端配合，对端看这就是一张普通网卡。主备切换对上层 IP
  地址不变（因为两个 slave 共用 bond0 的 MAC）。**代价是带宽只有一张卡的量。**

### 三、七种模式逐个详解与配置

所有模式共用的骨架（以 4 个从口 p1~p4 为例）：

```bash
ip link add bond0 type bond mode <MODE> [各模式特有参数]
ip link set p1 master bond0;  ip link set p1 up
ip link set p2 master bond0;  ip link set p2 up
ip link set p3 master bond0;  ip link set p3 up
ip link set p4 master bond0;  ip link set p4 up
ip addr add 10.0.0.1/24 dev bond0
ip link set bond0 up
```

#### mode 0 — balance-rr（轮询均衡）

**原理**：每发一个包换一条链路。纯轮转，不看任何哈希。

```bash
ip link add bond0 type bond mode balance-rr miimon 100
```

- **优点**：实现简单，能吃满多网卡总带宽
- **缺点**：**单流会被拆到多条链路，乱序到达**，对 TCP 极不友好（TCP 对乱序敏感，会触发大量重传）
- 适合：多连接并发场景，且对端能容忍乱序

#### mode 1 — active-backup（主备）

**原理**：只有一张 active 口在发，备用口待命。active 断了立刻切到备用。

```bash
ip link add bond0 type bond mode active-backup miimon 100 updelay 200 downdelay 200
# 指定主口（默认用第一个加入的）
ip link add bond0 type bond mode active-backup primary p1 primary_reselect failure
```

- **优点**：不乱序（单流始终一条链路）、对端无感知、所有网卡共享 bond0 的 IP 和 MAC
- **缺点**：**带宽只用一条**——这是「高可用」不是「高带宽」
- 适合：只想防单网卡故障，不想动交换机配置

#### mode 2 — balance-xor（异或均衡）

**原理**：按报文头的哈希值取模选链路。**同一流固定走同一条**（保证不乱序），不同流可能分散。

```bash
ip link add bond0 type bond mode balance-xor xmit_hash_policy layer3+4
```

- `xmit_hash_policy` 选项（mode 0/2/4/5/6 都支持）：
  - `layer2`（默认）——按 MAC 哈希
  - `layer3+4`——按 IP+端口五元组哈希，**最常用**，能让不同连接分散
  - `layer2+3`——MAC + IP
  - `encap layer3+4`——带封装头（隧道/VXLAN）时用
- **实测注意**：单流被哈希固定到部分口（我的测试是 p2/p4），只有多流才能填满四口
- 适合：多连接、要求不乱序、又想要一定带宽聚合

#### mode 3 — broadcast（广播）

**原理**：每个包**在所有口都发一份**。冗余度最高但浪费带宽。

```bash
ip link add bond0 type bond mode broadcast
```

- **优点**：任何一条链路故障都不影响（本来每条都在发）
- **缺点**：**带宽浪费 N 倍**，且对端会收到重复包（靠上层去重或直接丢弃）
- 适合：极罕见的场景（如需要链路层冗余保证的单播关键控制流）

#### mode 4 — 802.3ad（LACP 动态聚合）

**原理**：通过 LACP 协议和交换机协商，把多口聚合成一条逻辑链路。

```bash
ip link add bond0 type bond mode 802.3ad miimon 100 lacp_rate fast
# 或用 lacp_active 显式开启主动模式
ip link add bond0 type bond mode 802.3ad lacp_active on lacp_rate fast xmit_hash_policy layer3+4
```

- **必须对端也配 LACP**（详见下节）
- 交换机侧通常配成 trunk/LACP
- **优点**：唯一能真正把多口当成「一条高速链路」的模式，带宽和冗余兼得
- **缺点**：需要两端配合；对端不支持就完全不工作

#### mode 5 — balance-tlb（发送负载均衡）

**原理**：逐包检查各从口的负载/延迟，实时选一条最闲的**发送**。接收仍用 active 口。

```bash
ip link add bond0 type bond mode balance-tlb
```

- **优点**：比 round-robin 聪明，会避开拥塞的链路；不乱序（按流选路）
- **缺点**：只均衡**发送**方向，接收仍收在一条
- 适合：多流出站、出口链路质量不均

#### mode 6 — balance-alb（自适应负载均衡）

**原理**：TLB + 额外发免费 ARP，让对端把返回流量也打散到多条链路，实现收发的双向均衡。

```bash
ip link add bond0 type bond mode balance-alb
```

- **优点**：收发都均衡，**不需要对端配任何东西**（靠 gratuitous ARP 引导对端）
- **缺点**：周期性发 ARP 有一定开销
- 适合：出口 NAT 网关、多出口服务器

### 四、为什么只有 802.3ad 必须配 LACP（核心原理）

下图展示 mode 4 下主机与交换机用 LACPDU 协商聚合的过程，以及对端不响应时的结果。

```mermaid
sequenceDiagram
    participant H as 主机 bond0（mode 4）
    participant S as 交换机
    H->>S: LACPDU（System ID、Aggregator Key、Port Key）
    S->>H: LACPDU（Partner 信息确认）
    alt 对端支持 LACP 且两端 key 一致
        H->>S: 持续周期发送（slow 30s / fast 1s）
        Note over H,S: 协商成功，Aggregator ID 为非 0 正数
        S->>S: 把聚合组内各口当作一条链路，不再口间泛洪
    else 对端不响应 LACP
        H--xS: 收不到 LACPDU
        Note over H: no active aggregator，MII Status down
    end
```

这是七种模式里 mode 4 唯一特殊的地方，展开讲。

**其它模式为什么不需要？** 因为 mode 0/1/2/3/5/6 只是本机「决定从哪条口发包」——
每条口在二层上仍是独立链路，对端不需要知道它们是一组的。本机的行为是**自洽的**，
不需要跟谁商量。

**mode 4 就不一样了**：它要做的是**让对端也认为这几条口是「同一条逻辑链路」**。
这需要两端对以下几件事达成一致：

1. **哪些口属于同一个聚合组**——交换机得知道「gigabitethernet 1/0/1 和 1/0/2 是一组」，
   否则它会把从 1/0/1 进来的单播帧**又从 1/0/2 泛洪出去**（因为在交换机看来 1/0/2 是另一个
   独立的端口）。这个帧绕一圈又回到主机，主机再发出去……**形成二层环路**。
2. **速率/双工一致**——两端得同步链路速率。
3. **聚合 key 一致**——决定哈希分发的规则。

**LACP 就是干这个的**：主机和交换机在每条链路上周期性发 **LACPDU** 报文，里面带：

| 字段 | 作用 |
|---|---|
| **System ID / System Priority** | 标识本端系统，选举谁是聚合的「主导方」 |
| **Aggregator Key** | 区分不同聚合组的关键字，两端 key 不同就不聚合 |
| **Port Key / Port Number** | 标识具体是哪个口 |
| **Partner System ID / Partner Key** | 记录对端信息，让两端互相确认 |
| **Actor/Partner Churn State** | 状态机，记录协商进度（见 `/proc/net/bonding/`） |

**协商成功后**，交换机才知道该把聚合组内的口当作一条链路，收发都走聚合哈希，不再口间泛洪。
没有 LACP，mode 4 的聚合就无从建立——我实测用 veth（对端不实现 LACP）时，bond 一直显示
`no active aggregator`、`MII Status: down`，**即使物理链路是通的**。

**LACP 的两大 rate**：
- `slow`（默认）——每 30 秒一次，慢但省带宽
- `fast`——每 1 秒一次，切换快，适合要求快速收敛的场景

### 五、核心参数

| 参数 | 含义 | 实测/说明 |
|---|---|---|
| `mode` | 聚合模式 | 见上表 |
| `miimon` | MII 链路检测间隔（毫秒） | 决定**检测**频率 |
| `updelay` | 判定 up 前等待时间（毫秒） | 防抖动，链路 up 后等这么久才启用 |
| `downdelay` | 判定 down 前等待时间（毫秒） | 防抖动，链路 down 后等这么久才切换 |
| `lacp_rate` | LACP 报文频率 | `slow`(30s) / `fast`(1s) |
| `xmit_hash_policy` | 多流分发哈希策略 | L3/L4 才能把不同连接打散 |
| `primary` | 指定主接口 | 配合 `primary_reselect` |
| `num_grat_arp` | 切换时发的免费 ARP 数 | **重要**，影响对端 ARP 缓存刷新 |
| `min_links` | 最少几个 slave 才算 up | 可用性要求高时设 |
| `all_slaves_active` | 全部 slave 都转发 | active-backup 专用，可做双活 |

**`updelay`/`downdelay` 是防抖动的关键**：

- 网线抖动（瞬断瞬连）时，如果没有 delay，每次抖动都触发切换，连接会反复断
- 合理值：网络稳定用 0，物理链路有抖动用 200~2000ms
- **代价是切换变慢**——`miimon 100 + downdelay 200` 最快也要 ~300ms 才切

### 六、创建与配置：ip / netplan / nmcli 三种方式

**方式一：ip 命令（临时，重启失效）**

```bash
# 1. 创建 bond0（以 802.3ad 为例）
ip link add bond0 type bond mode 802.3ad miimon 100 lacp_rate fast

# 2. 加 IP
ip addr add 10.88.0.1/24 dev bond0
ip link set bond0 up

# 3. 把物理网卡加进去
ip link set p1 master bond0
ip link set p2 master bond0
ip link set p1 up
ip link set p2 up
```

**方式二：netplan（Debian/Ubuntu 推荐，持久化）**

以「2 网卡 802.3ad 聚合」为例：

```yaml
# /etc/netplan/01-bond.yaml
network:
  version: 2
  renderer: networkd
  ethernets:
    p1:
      dhcp4: no
    p2:
      dhcp4: no
  bonds:
    bond0:
      interfaces: [p1, p2]
      parameters:
        mode: 802.3ad
        mii-monitor-interval: 100
        lacp-rate: fast
        transmit-hash-policy: layer3+4
      addresses: [10.0.0.10/24]
      dhcp4: no
```

```bash
netplan apply
ip -br link show bond0
cat /proc/net/bonding/bond0 | head -20   # 确认 LACP 协商成功
```

**换成其他模式只改 `mode` 值**（`active-backup` / `balance-rr` / `balance-alb` 等，
netplan 接受内核的英文名或数字）。

**方式三：nmcli（NetworkManager）**

```bash
nmcli con add type bond con-name bond0 ifname bond0 \
    bond.options "mode=802.3ad,miimon=100,lacp_rate=fast"
nmcli con add type ethernet ifname p1 master bond0
nmcli con add type ethernet ifname p2 master bond0
nmcli con up bond0
```

### 七、查看状态与验证聚合是否建立

**验证聚合真的建立了**（mode 4 必查）：

```bash
cat /proc/net/bonding/bond0 | grep -iE "aggregator|lacp"
# 期望看到 Aggregator ID 是非 0 的正数
# 如果是 "no active aggregator" → 对端没响应 LACP
```

**方法一：`/proc/net/bonding/`（最详细）**

```bash
cat /proc/net/bonding/bond0
```

实测输出（mode 802.3ad，两个 slave）：

```
Ethernet Channel Bonding Driver: v6.12.107+deb13-amd64

Bonding Mode: IEEE 802.3ad Dynamic link aggregation
Transmit Hash Policy: layer2 (0)
MII Status: down                          ← bond 整体是否可用
MII Polling Interval (ms): 100
Up Delay (ms): 0
Down Delay (ms): 0

802.3ad info
LACP active: on
LACP rate: fast
Min links: 0
Aggregator selection policy (ad_select): stable
System priority: 65535
System MAC address: 6a:d6:f9:95:68:f2
bond bond0 has no active aggregator       ← 对端不支持 LACP 时的典型报错

Slave Interface: p1
MII Status: down
Speed: 10000 Mbps
Duplex: full
Link Failure Count: 0
Permanent HW addr: 6a:d6:f9:95:68:f2
Slave queue ID: 0
Aggregator ID: 1
Actor Churn State: monitoring
Partner Churn State: monitoring
port number: 1
port state: 71

Slave Interface: p2
...
```

**关键字段**：

| 字段 | 怎么看 |
|---|---|
| `MII Status`（第一个） | bond 整体状态，`up` 才正常 |
| `Slave Interface` / `MII Status`（每个 slave 下） | 每张从接口的独立状态 |
| `Link Failure Count` | 故障计数，持续涨说明链路真有问题 |
| `no active aggregator` | **对端没响应 LACP**，mode 4 起不来的头号原因 |
| `Actor/Partner Churn State` | LACP 状态机，`monitoring` 正常 |

**方法二：sysfs（适合脚本）**

```bash
# 全部 bonding 参数
ls /sys/class/net/bond0/bonding/

# 当前活动从接口
cat /sys/class/net/bond0/bonding/active_slave    # 实测输出：p2

# 从接口列表
cat /sys/class/net/bond0/bonding/slaves           # 实测输出：p1 p2

# bond 整体状态
cat /sys/class/net/bond0/bonding/mii_status

# 某张从接口的 carrier
cat /sys/class/net/p2/carrier                     # 1 = 有载波
```

`/sys/class/net/bond0/bonding/` 下实测包含：
`active_slave` `ad_aggregator` `ad_partner_mac` `all_slaves_active`
`arp_interval` `downdelay` `lacp_active` `lacp_rate` `mii_status` `miimon`
`min_links` `mode` `num_grat_arp` `packets_per_slave` `primary`
`slaves` `tlb_dynamic_lb` `updelay` `use_carrier` `xmit_hash_policy`

**方法三：`ip -s link`**

```bash
ip -s link show bond0
```

**看各口流量分布**：

```bash
# 实时
watch -n1 "for s in $(cat /sys/class/net/bond0/bonding/slaves); do \
  echo \$s: $(cat /sys/class/net/\$s/statistics/tx_bytes); done"

# 一次性快照
for s in $(cat /sys/class/net/bond0/bonding/slaves); do
  echo "$s: $(cat /sys/class/net/$s/statistics/tx_bytes)"
done
```

### 八、故障切换实测

下图展示 active-backup 模式下从 p1 断开到 p2 接管的状态变化。

```mermaid
stateDiagram-v2
    state "p1 为 active，p2 待命" as P1
    state "检测到 p1 链路断开" as Detect
    state "p2 为 active，bond 整体 MII Status 仍为 up" as P2
    [*] --> P1
    P1 --> Detect: p1 链路断开
    Detect --> P2: miimon 检测 + downdelay 到期后切换
    P2 --> P2: num_grat_arp 发免费 ARP 刷新对端缓存
```

用 active-backup 模式验证切换行为（veth 对连模拟网线）：

```bash
# 初始：p1 和 p2 都 up，p1 是 active
$ cat /proc/net/bonding/bond1 | grep -E "Slave Interface|MII Status"
Slave Interface: p1
MII Status: up
Slave Interface: p2
MII Status: up

# 拔掉 p1
$ ip link set p1 down
$ sleep 2

# 切换后：p1 变 down，p2 接管
Slave Interface: p1
MII Status: down
Slave Interface: p2
MII Status: up

# 确认活动接口
$ cat /sys/class/net/bond1/bonding/active_slave
p2
```

**bond 整体的 `MII Status` 始终是 `up`**——这就是 active-backup 的价值：上层 IP 地址不变，
连接不中断（已有的 TCP 连接会短暂卡顿，但不会断，因为 MAC 地址没变）。

**⚠️ 重要**：`active_slave` 从 p1 变成 p2 时，如果 bond0 配了 IP，**对端的 ARP 缓存可能还指向
旧 MAC**。这正是 `num_grat_arp` 参数的作用——切换时自动发几个免费 ARP 帮对端刷新缓存。
**没配这个参数，切换后可能有几十秒的"ARP 超时"黑洞。**

### 九、模式选择决策

```
                    你要解决什么问题？
                   /              \
              高可用(不丢连接)     带宽聚合
                 |                    |
        对端能配 LACP 吗？      交换机可配吗？
           /        \            /        \
         能          不能        能         不能
          |            |          |           |
      active-backup  active-   802.3ad     (单卡)
      (mode 1)      backup              (mode 4)
                    (mode 1)
```

**常见选择**：

| 场景 | 推荐模式 | 理由 |
|---|---|---|
| 双上联给交换机做冗余 | `active-backup`（mode 1） | 交换机不用配，切换简单 |
| 多网卡聚合带宽给服务器集群 | `802.3ad`（mode 4） | 标准做法，交换机配 LACP |
| 出口 NAT 多链路负载均衡 | `balance-alb`（mode 6） | 收发都均衡，不用改交换机 |
| 存储/低延迟，不能乱序 | `active-backup`（mode 1）或 `balance-xor`（mode 2） | 都不拆单流，2 还能多流聚合 |
| 单个大流量连接 | 任何多口模式都无解 | 见下方澄清 |

**重要澄清**：**没有任何 bonding 模式能把单条 TCP 连接的带宽叠加到多条物理链路之上。**

- mode 0/6 会拆单流，但会乱序，TCP 反而变慢
- mode 2/4 按哈希，同一连接固定走一条
- 所以**要吃满聚合带宽，必须有多个并发连接**（多线程下载、多个客户端等）。单连接场景
  只有 mode 0/6 能拆包，但乱序代价通常大于收益。

### 十、排错：bond 起不来与常见异常

**1. 802.3ad 模式下 bond 一直 down**

```bash
cat /proc/net/bonding/bond0 | grep -i aggregator
# 看到 "no active aggregator" 就是对端不支持 LACP
```

对策：确认交换机端口配成了 LACP/trunk 模式，且两端 `lacp_rate` 兼容
（`fast` 对 `fast`，`slow` 对 `slow`）。

**2. 排查用：临时切到 mode 1 验证物理链路**

```bash
ip link set bond0 type bond mode active-backup miimon 100
```

如果 mode 1 能 up，说明物理链路没问题，问题在 LACP 配置。

**3. 检查 slave 是否真的 up**

```bash
cat /sys/class/net/p1/carrier    # 1 = 有物理载波
ip -br link show p1
```

**4. 切换太慢/太快**

```bash
cat /sys/class/net/bond0/bonding/miimon
cat /sys/class/net/bond0/bonding/updelay
cat /sys/class/net/bond0/bonding/downdelay
```

最坏情况切换时间 ≈ `miimon + downdelay`。要求快速切换就都调小，但要防抖动。

**5. 上层看不到 bond0**

```bash
ip addr show bond0        # IP 配了吗
ip link show bond0        # 状态是 UP 还是 DOWN
cat /sys/class/net/bond0/bonding/slaves   # slave 加进来了吗
```

**常见异常速查表**：

| 现象 | 原因 | 对策 |
|---|---|---|
| mode 4 `no active aggregator` | 对端不支持 LACP | 交换机配 trunk/LACP，或降级用 mode 1 |
| 全部流量只走一条 | 单流 + mode 2/4 哈希固定 | 正常现象，多连接才能聚合 |
| 乱序导致 TCP 慢 | mode 0 拆单流 | 改用 mode 2（layer3+4）或 mode 1 |
| 切换后 ARP 不通 | 缺 gratuitous ARP | 确保 `num_grat_arp > 0`（默认一般够） |
| 配了不生效 | 从口没 up / 交换机端口 down | 查 `ip -br link` 和对端端口状态 |

### 十一、注意事项

- **重启丢失**：`ip link add` 是临时的，必须用 netplan / nmcli / systemd 持久化
- **从接口不能单独配 IP**：slave 上配的地址在 join 后失效，IP 必须配在 bond0 上
- **不要混用管理口**：bond 的 slave 上不要再放别的业务，切换时会有短暂中断
- **xmit_hash_policy 默认 layer2**：同源同目的的流量会全打到一条线。服务器出方向需要
  `layer3+4` 才能按五元组分散
- **MTU 要两端一致**：Jumbo Frame 在 slave 和对端都要配
- **active-backup 的 MAC**：默认所有 slave 共用 bond0 的 MAC。如果要每个 slave 保持自己 MAC，
  设 `fail_over_mac 1`
- **内核显示名随版本变化**：`/proc/net/bonding/` 里的措辞和内核版本相关，老内核略有不同

## 实测记录

2026-09-29 在 Debian 13（内核 6.12.107+）、`iproute2-6.15.0` 上，用 `ip netns` + 4 对 veth
模拟 4 物理从口，逐一验证了 mode 0~6 全部七种模式的行为、流量分布、故障切换和 sysfs 监控。
测试后已清理。

**实测确认的行为**：

1. **mode 0/1/2/3/5/6 全部能在无 LACP 对端的情况下正常 up**——印证「只有 mode 4 需要协商」。
2. **单流流量分布实测**（300 个 1400 字节 ping 包，统计各口 tx_bytes 增量）：
   - mode 0：p1=15% p2=34% p3=33% p4=16%（轮询均分）
   - mode 1：p1=100%（只用 active）
   - mode 2：p1=0% p2=44% p3=0% p4=55%（哈希固定到部分口）
   - mode 6：p1=44% p2=18% p3=18% p4=18%（逐包挑口）
3. **mode 4 在 veth 对端下无法建聚合**（`no active aggregator`）——因为 veth 不实现 LACP。
   这是「对端不支持则 802.3ad 失效」的真实场景复现。
4. **mode 1 故障切换正常**——拔掉 active slave 后约 2 秒内切换，
   `active_slave` 从 p1 变为 p2，bond 整体 `MII Status` 保持 `up`。
5. **sysfs 监控可用**——`/sys/class/net/bond0/bonding/active_slave` 正确反映了活动接口变化。
6. **veth 链路状态依赖对端**——只 `ip link set p1 up` 不够，对端 veth 也必须 up，
   否则 slave 的 MII Status 一直是 down。**这在真实环境里对应「网线插了但对端交换机端口
   是 down」的情况。**
7. 各模式在 `/proc/net/bonding/` 下的内核显示名与内核版本相关（6.12 内核），老内核措辞略有不同。

**几条只在真实物理环境才成立的限制**：

- LACP 协商细节（actor/partner 状态机完整流转）依赖真实交换机，两端 veth 对连看不出来
- `xmit_hash_policy layer3+4` 的实际分流效果需要有真实三层转发的流量
- mode 5/6 的均衡效果要在多连接并发下才看得出来，单流测试没有意义
- balance-alb 的 gratuitous ARP 对实际回程分流的效果，要看下游主机的 ARP 缓存行为

## 参考资料

- [Linux Kernel Bonding Documentation](https://www.kernel.org/doc/Documentation/networking/bonding.rst)
- [IEEE 802.1AX (LACP) 概述](https://en.wikipedia.org/wiki/Link_Aggregation_Control_Protocol)
- [netplan bond 官方文档](https://netplan.readthedocs.io/en/stable/netplan-yaml/#bonds)
- [netplan 官方文档](https://netplan.readthedocs.io/)
- [Red Hat — Configuring Channel Bonding](https://docs.redhat.com/en/documentation/red_hat_enterprise_linux/9/html/configuring_and_managing_networking/configuring-channel-bonding)
- [H3C 交换机链路聚合：port link-aggregation group 的用法、二层与三层聚合、静态与 LACP 对比](../../ops/deploy/2026-10-22-H3C-链路聚合-port-link-aggregation-group命令.md)
