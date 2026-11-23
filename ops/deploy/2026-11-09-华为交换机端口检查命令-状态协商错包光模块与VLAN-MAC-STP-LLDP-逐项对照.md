---
title: 华为交换机端口检查命令：从 display interface brief 判断 up/down，到错包 CRC、光模块收发光、VLAN 与 MAC/STP/LLDP，以及 interface range 批量开关端口与 virtual-cable-test 线缆测试
date: 2026-11-09
category: ops/deploy
tags: [华为, 交换机, 端口检查, display interface, CRC, 错包, 光模块, transceiver, VLAN, MAC地址, STP, LLDP, Eth-Trunk, error-down, interface-range, port-group, virtual-cable-test, 线缆测试, 排障]
status: resolved
---

## 问题

华为交换机上检查一个端口，应该按什么顺序敲命令？`display interface brief` 里的 `PHY` 和 `Protocol` 分别代表什么？端口 up 但业务不通、错包持续增长、光口收不到光，分别看哪几条命令？

## 结论

**入口永远是 `display interface brief`**——一眼看到所有端口的物理状态、协议状态、利用率和双向错包数，先定位是哪个口、坏在哪一层。

然后按「先粗后细、先物理后逻辑」的顺序钻进去：

| 要看什么 | 命令 |
|---|---|
| **所有端口概览**（up/down、利用率、错包） | `display interface brief` |
| **单个端口全字段**（速率、双工、协商、最后 up/down 时间、错包明细） | `display interface GigabitEthernet0/0/1` |
| **光模块信息与收发光** | `display transceiver interface GE0/0/1 verbose`、`display transceiver diagnosis interface GE0/0/1` |
| **端口属于哪个 VLAN、放行了哪些 VLAN** | `display port vlan` |
| **端口学到了哪些 MAC** | `display mac-address interface GigabitEthernet0/0/1` |
| **STP 角色与状态** | `display stp brief` |
| **对端是谁、接在哪个口** | `display lldp neighbor brief` |
| **聚合组成员状态** | `display eth-trunk 1` |
| **端口被 error-down 了没有** | `display error-down recovery` |
| **端口下到底配了什么** | `display current-configuration interface GigabitEthernet0/0/1` |

**判断口诀：`PHY` 看物理层（线、光、模块、对端），`Protocol` 看链路层（协商、VLAN、聚合、STP）。两个都 up 还不通，问题就在 VLAN / MAC / STP / 上层策略。**

**先分清 down 的类型**：`display interface brief` 里裸的 `down` 是链路没起来，`*down` 是**被人为 `shutdown`**。看到 `*down` 先去查配置，别换网线。

## 详细分析

### 一、先看概览：display interface brief

```
display interface brief
```

输出：

```
Interface            PHY   Protocol InUti OutUti   inErrors  outErrors
GigabitEthernet0/0/1 up    up          0%     0%          0          0
GigabitEthernet0/0/2 down  down        0%     0%          0          0
GigabitEthernet0/0/3 up    down        0%     0%          0          0
XGigabitEthernet0/0/1 up   up         12%    35%          0          0
```

| 列 | 含义 | 异常时先查 |
|---|---|---|
| `PHY` | **物理层**链路状态（有没有载波） | 网线/光纤、光模块、对端是否开机、端口是否 `shutdown` |
| `Protocol` | **链路层**协议状态 | 速率双工协商、链路类型、聚合、STP、VLAN |
| `InUti` / `OutUti` | 入/出方向带宽利用率 | 拥塞、环路、广播风暴 |
| `inErrors` / `outErrors` | 收/发方向累计错包 | 物理层劣化、双工不匹配、MTU 不一致 |

**四种组合的读法：**

| PHY | Protocol | 说明 |
|---|---|---|
| up | up | 物理和链路都正常，问题在更上层 |
| down | down | 物理层没起来，从线缆/模块/对端查 |
| up | down | 物理通了但链路层协商不上——最常见的是速率双工、链路类型、聚合或 STP 状态不匹配 |
| down | up | 极少见，通常是状态刷新瞬间，重新 `display` 一次 |

#### 状态前缀标记

`display interface brief` 的输出上方会打印一段图例，每个前缀都对应一种**被主动抑制**的状态，不是普通的物理故障：

| 标记 | 全称 | 含义 | 怎么处理 |
|---|---|---|---|
| **`*down`** | administratively down | **配置里有 `shutdown`** | 查配置；需要就 `undo shutdown`，不需要就保持 |
| `#down` | LBDT down | 环路检测（Loopback Detection）触发 | 查环路，处理后再恢复 |
| `-down` | link flap down | 链路频繁震荡被抑制 | 查光衰/线缆，恢复后 `undo shutdown` |
| `(l)` | loopback | 接口处于环回模式 | 测试用，生产环境要关掉 |
| `(s)` | spoofing | 源 IP 欺骗检测 | 查攻击源 |
| `(b)` | BFD down | BFD 会话 down | 查对端 BFD 配置 |
| `(e)` | ETHOAM down | 以太网 OAM 故障 | 查链路 OAM 状态 |
| `(dl)` | DLDP down | 单向链路检测到单向故障 | 查光纤收发是否单向 |
| `(lb)` | LBDT block | 环路检测阻塞 | 查环路 |
| `(o)` | Observe-port forwarding down | 观测口转发被关闭 | 查端口镜像配置 |

**最常用的是第一条**：`*down` 说明端口是**人为关闭**的。现场看到一排 `*down`，先确认是「规划内保留的空口」还是「有人误关」，不要当成链路故障去换线。

**批量过滤**（`|` 后面支持 `include` / `exclude` / `begin`）：

```
display interface brief | exclude up        # 只看非 up 的端口
display interface brief | include down      # 只看 down
display interface description               # 带端口描述，快速认出业务
```

### 二、单口详情：display interface

```
display interface GigabitEthernet0/0/1
```

重点看这几段：

```
GigabitEthernet0/0/1 current state : UP
Line protocol current state : UP
Description : to-core-sw1
Switch Port, PVID : 10, TPID : 8100(Hex), The Maximum Frame Length is 9216
Port Mode: COMMON COPPER
Speed : 1000, Loopback: NONE
Duplex: FULL, Negotiation: ENABLE
Mdi: AUTO, Flow-control: DISABLE
Last physical up time   : 2026-11-09 09:12:33
Last physical down time : 2026-11-08 23:41:07
```

| 字段 | 看什么 |
|---|---|
| `current state` | 物理层状态，对应 brief 的 `PHY` |
| `Line protocol current state` | 链路层状态，对应 brief 的 `Protocol` |
| `Description` | 端口描述，确认是不是接错了口 |
| `PVID` | 端口默认 VLAN，access 口的归属就看它 |
| `Maximum Frame Length` | 最大帧长，和 MTU / Jumbo Frame 相关 |
| `Speed` / `Duplex` / `Negotiation` | 速率、双工、是否自协商——**双工不匹配的根源就在这三行** |
| `Last physical up/down time` | 最后一次物理 up/down 的时间，判断是否频繁闪断 |

**`Last physical down time` 是排「间歇性断网」的利器**：业务反馈「偶尔断一下」，看这个时间点能不能和日志、业务侧现象对上。

### 三、错包怎么读：CRC 与各类错误计数

继续往下翻 `display interface` 的统计段：

```
Input: 1234567 packets, 987654321 bytes
  Unicast: 1200000, Multicast: 30000, Broadcast: 4567
  Jumbo: 0, Discard: 12, Total Error: 345
  CRC: 300, Giants: 0, Jabbers: 0, Fragments: 0
  Runts: 5, DropEvents: 20, Alignment: 20, Symbols: 0
  Ignoreds: 0, Frames: 0
Output: ...
```

| 计数器 | 含义 | 典型原因 |
|---|---|---|
| **CRC** | 帧校验和错误 | **物理层劣化**：网线质量/长度、水晶头、光模块、光衰、电磁干扰 |
| **Alignment** | 帧未按字节对齐 | 物理层，常与 CRC 同时增长 |
| **Symbols** | 编码错误 | 光口/电口物理层问题 |
| **Runts** | 小于 64 字节的残帧 | 冲突、**双工不匹配** |
| **Giants** | 超过接口允许长度的超长帧 | **MTU / Jumbo Frame 两端不一致** |
| **Jabbers** | 超长且 CRC 错的帧 | 物理层或网卡故障 |
| **Fragments** | 小于 64 字节且 CRC 错的碎片帧 | 物理层 |
| **Discard** | 队列满导致的丢弃 | **拥塞**、QoS 队列、突发流量 |
| **DropEvents** | 缓冲区不足丢包 | 拥塞 |
| **Ignoreds** | 接口主动忽略的帧 | 通常是 VLAN / 过滤规则 |
| **Frames** | 帧长度非法 | 物理层 |

**两条最实用的判据：**

1. **CRC 持续增长 = 物理层问题**。换跳线、换模块、换端口，三段排除法最快。
2. **Runts + Late collisions 增长 = 双工不匹配**。一端强制全双工、另一端自协商成半双工，是经典故障。

**注意「累计值」和「增长速率」的区别**：一个端口累计 CRC 有几百，可能是三年前插拔网线留下的；真正要判断的是**现在还在不在涨**——隔 1~5 分钟再 `display` 一次，对比数字。

### 四、光模块：收发光功率与温度

电口看不了光，光口必须看模块诊断信息：

```
display transceiver interface GigabitEthernet0/0/1 verbose
```

输出里有厂商、型号、序列号、波长、传输距离、光纤类型：

```
Vendor Name       : HUAWEI
Part Number       : SFP-GE-LX-SM1310
Serial Number     : 1234567890
Wavelength(nm)    : 1310
Transfer Distance : 10km
Fiber Type        : SMF
```

真正判断链路质量的是诊断值：

```
display transceiver diagnosis interface GigabitEthernet0/0/1
```

```
Temperature(C)      : 41
Voltage(V)          : 3.29
Bias Current(mA)    : 6.12
TX Power(dBm)       : -5.21
RX Power(dBm)       : -15.40
```

| 项 | 正常范围（以模块 datasheet 为准） | 异常含义 |
|---|---|---|
| **TX Power** | 一般在 -9 ~ -3 dBm（1000BASE-LX 类） | 无输出或偏低 → 模块发射端故障 |
| **RX Power** | 高于接收灵敏度、低于过载点 | **偏低 → 光衰过大**：脏、弯折、接头松、距离超限；**无光 → 对端没发光或光纤断** |
| **Temperature** | 通常 0~70℃ | 过高 → 散热/模块故障 |
| **Voltage** | 3.3V 附近 | 偏离 → 供电异常 |
| **Bias Current** | 几 mA 到几十 mA | 异常 → 模块老化 |

**收发光排查的黄金组合**：本端 `TX` 正常但 `RX` 无光 → 先查对端有没有发光、光纤是否接反（TX 接对端 RX）；两端 `RX` 都偏低 → 光衰或接头问题，清洁端面、检查弯折半径。

还可以看告警和厂商信息：

```
display transceiver alarm interface GigabitEthernet0/0/1
display transceiver manuinfo interface GigabitEthernet0/0/1
```

### 五、协商与双工：up 但慢、丢包的隐形原因

`display interface` 里这三行决定链路怎么协商：

```
Speed : 1000, Loopback: NONE
Duplex: FULL, Negotiation: ENABLE
```

| 配置方式 | 结果 |
|---|---|
| 两端都自协商 | 通常正常，推荐 |
| 两端都强制且一致 | 正常，但要**两端同时**改 |
| **一端强制、一端自协商** | 自协商侧可能降成半双工 → **Runts、冲突、速率骤降** |
| 一端 1000M 强制、一端自协商 | 千兆口自协商失败时可能直接 down |

**规则：要么两端都 `auto`，要么两端都强制成相同的 `speed` + `duplex`。** 只改一端是最常见的坑。

端口下相关配置：

```
interface GigabitEthernet0/0/1
 undo negotiation auto
 speed 1000
 duplex full
```

### 六、VLAN 与 MAC：链路层归属

#### 看端口 VLAN

```
display port vlan
display port vlan interface GigabitEthernet0/0/1
```

输出包含 `PVID`、`Port Link Type`、`Trunk VLAN List`。**access 口看 PVID 对不对，trunk 口看放行列表有没有业务 VLAN。**

```
display vlan 10        # 这个 VLAN 有哪些端口（含 tagged/untagged）
```

#### 看 MAC 地址表

```
display mac-address                                  # 全部
display mac-address interface GigabitEthernet0/0/1   # 某端口学到的
display mac-address 5489-98xx-xxxx                   # 某个 MAC 从哪来
```

| 观察 | 结论 |
|---|---|
| 端口学不到 MAC | 对端没发包、VLAN 不对、端口被隔离 |
| **同一 MAC 在两个端口间反复漂移** | **环路或双网卡/双上联**，配合 STP 和日志看 |
| 一个接入口学到成百上千 MAC | 可能下挂交换机，或**广播风暴/环路** |

MAC 漂移的系统日志：

```
display logbuffer | include MAC
```

### 七、STP：端口为什么不通或时通时断

```
display stp brief
```

```
MSTID   Port                        Role  STP State   Protection
0       GigabitEthernet0/0/1        DESI  FORWARDING  NONE
0       GigabitEthernet0/0/2        ALTE  DISCARDING  NONE
```

| 状态 | 含义 | 是不是故障 |
|---|---|---|
| `FORWARDING` + `DESI`/`ROOT` | 正常转发 | 否 |
| `DISCARDING` + `ALTE` | 被 STP 阻塞，防环 | **正常设计**，不是故障 |
| `DISCARDING` + `DESI` | 该转发却被阻塞 | 异常，查 BPDU 保护/边缘口配置 |
| 端口频繁 `FORWARDING ↔ DISCARDING` | 拓扑震荡 | 查环路、BPDU 攻击、链路闪断 |

接终端/服务器的端口建议配成边缘口，避免每次插拔等 30 秒收敛：

```
interface GigabitEthernet0/0/1
 stp edged-port enable
```

### 八、LLDP：确认「这根线到底接到哪」

```
display lldp neighbor brief
display lldp neighbor interface GigabitEthernet0/0/1
```

输出对端的设备名、端口号、系统描述。**机房理线混乱、标签缺失时，这是最快确认对端的方式**——比拔线看谁报警安全得多。

前提是全局和接口都开了 LLDP：

```
lldp enable
interface GigabitEthernet0/0/1
 lldp enable
```

### 九、链路聚合：成员口是不是 Selected

华为的聚合叫 **Eth-Trunk**（H3C 叫 Bridge-Aggregation，概念相同）：

```
display eth-trunk 1
display eth-trunk 1 verbose
```

重点看成员口的 `Status`：

| 状态 | 含义 |
|---|---|
| `Selected` | 参与转发 |
| `Unselected` | 未选中，原因通常是速率/双工、链路类型、VLAN 不一致 |
| `Down` | 物理层 down |

**成员口只配 `eth-trunk 1` 是不够的**——聚合口的模式、VLAN、LACP 要在 Eth-Trunk 接口上配。完整概念和与 Linux bonding 的对应关系见
[H3C 链路聚合 port link-aggregation group 命令](./2026-10-22-H3C-链路聚合-port-link-aggregation-group命令.md)。

### 十、端口被 error-down 了怎么办

端口检测到异常会自动关闭并置为 `error-down`，常见触发原因：链路震荡（link-flap）、BPDU 保护、环路检测、风暴抑制。

```
display error-down recovery
```

输出里能看到哪些端口处于 error-down、由什么原因触发、是否配置了自动恢复。

手工恢复：

```
interface GigabitEthernet0/0/1
 shutdown
 undo shutdown
```

配置自动恢复（例如链路震荡 30 秒后自动拉起）：

```
error-down auto-recovery cause link-flap interval 30
```

**先修根因再恢复**：如果是光衰或环路导致的 error-down，直接拉起来会再次触发。

### 十一、外围与日志：别漏了设备本身

| 命令 | 看什么 |
|---|---|
| `display device` | 单板/子卡是否正常注册 |
| `display version` | 软件版本、运行时长（判断是否刚重启过） |
| `display current-configuration interface GigabitEthernet0/0/1` | 该端口下所有配置 |
| `display logbuffer` | 系统日志（端口 up/down、STP、error-down） |
| `display trapbuffer` | 告警缓冲区 |
| `display interface brief \| include down` | 快速列出所有异常端口 |

**排查端口问题时，`display logbuffer | include GigabitEthernet0/0/1` 往往能直接给出时间线**：什么时候 down、什么时候 up、有没有触发保护。

### 十二、实战：批量开端口、LLDP 核对、关掉空口

典型场景：一台 24×GE + 2×10GE 的 PoE 接入交换机，一批端口处于 `*down`。目标是把该开的打开、确认每个口接的是什么、再把没接设备的空口关回去。

#### 第 1 步：确认是「被关掉」而不是「坏了」

```
display interface brief
```

如果一排端口显示 `*down`，含义是配置里有 `shutdown`，不是链路故障。判断反了会白换网线和模块。

#### 第 2 步：interface range 批量进入

```
system-view
interface range GigabitEthernet 0/0/6 to GigabitEthernet 0/0/7 GigabitEthernet 0/0/10 to GigabitEthernet 0/0/12 GigabitEthernet 0/0/14 to GigabitEthernet 0/0/17
```

进入后提示符变成 `[...-port-group]`，此时配置命令会**作用到组内所有端口**。多个不连续区间用空格分隔；`int ran`、`G` 这类缩写只要不产生歧义，CLI 都接受。

#### 第 3 步：批量 undo shutdown

```
undo shutdown
```

两种反馈要分清：

- 端口变成 `up/up`：有设备，协商成功；
- 返回 `Info: Interface GigabitEthernet0/0/6 is not shutdown.`：**只表示该口的管理状态已经是开启的，不代表链路 up**。没接设备的口 PHY 仍然是 `down`（没有星号）。

#### 第 4 步：用 LLDP 核对每个口接了什么

```
display lldp neighbor brief
```

按 `Local Intf → Neighbor Dev → Neighbor Intf` 看，直接确认「这个口接的是哪台 AP、对端是哪个口」。

#### 第 5 步：把没接设备的空口关回去

```
interface range GigabitEthernet 0/0/6 GigabitEthernet 0/0/15 to GigabitEthernet 0/0/17
shutdown
```

空口保持 `shutdown` 是安全习惯：避免有人插上设备就自动接入，同时 `display interface brief` 里 `*down` 能一眼区分「规划内空口」和「异常 down」。

#### 第 6 步：display 命令在 port-group 视图下不受组限制

这是 `interface range` 最容易误会的一点：**进入 port-group 只影响配置命令，`display` 仍然查整台设备**。所以在 `[...-port-group]` 下敲 `display interface`，输出的是全部接口（第一条往往是 Eth-Trunk），不是只显示组内那几个口。

要逐个看，还是明确指定接口：

```
display interface GigabitEthernet 0/0/7
```

### 十三、LLDP 邻居的坑：刚 up 时看到的不一定是现在

同一批端口，刚 `undo shutdown` 后查 LLDP 显示的是 A 组设备名，过一分钟再查变成了 B 组设备名。两次输出都真实，只是**时间点不同**。

原因：LLDP 邻居表按 TTL 老化，**端口 down 掉不会立刻清空表项**。端口重新 up 后旧条目还在，直到：

1. 收到对端新的 LLDP PDU，覆盖旧条目；或
2. `Exptime(s)` 倒计时到 0，条目老化删除。

`Exptime(s)` 就是**剩余存活时间**（华为默认 hello 30 秒、TTL 120 秒）：接近 120 说明刚收到，接近 0 说明快要老化。**判断邻居新不新鲜，看这一列。**

实践含义：

- 端口刚起来时查到的邻居，**可能是上一次这口接的设备**，等 1~2 个 TTL 周期再确认；
- 如果新邻居和预期布线不符（比如 3 楼交换机的口显示地下 2 楼的 AP），先等它刷新；**持续不符才是串线/错接**；
- 需要更硬的证据时，用 `display mac-address interface ...`、`display lldp neighbor interface ... verbose` 和对端设备名交叉验证。

### 十四、virtual-cable-test：验证铜缆的八根线

```
interface GigabitEthernet 0/0/7
virtual-cable-test
```

先提示 `Warning: The command will stop service for a while. Continue? [Y/N]`——**测试期间端口会短暂断链**，接在这口上的 AP 会掉线重连（PoE 供电一般不断）。业务高峰别做。

结果形如：

```
Pair A length: Unknown
Pair B length: Unknown
Pair C length: Unknown
Pair D length: Unknown
Pair A state: Ok
Pair B state: Ok
Pair C state: Ok
Pair D state: Ok
Info: The test result is only for reference.
```

| 输出 | 含义 |
|---|---|
| `Pair X state: Ok` | 该线对没有开路/短路/错对，物理正常 |
| `Pair X state: Open` | 开路：断线、水晶头没压好、对端没接设备 |
| `Pair X state: Short` | 短路：线缆破损、进水、压接错误 |
| `Pair X state: Crosstalk` / `Mismatch` | 串扰或线对错误 |
| `length: Unknown` | 长度测不出——**链路处于 up、对端是活动网卡时常见**，不代表线坏 |
| `length: 12m` 之类 | TDR 测出的长度，可判断是否超长或断点位置 |

**判据：优先看 `state`，`length` 只作参考。** 端口能正常 up、CRC 不增长时，`state: Ok` + `length: Unknown` 就是正常结果。

### 十五、读 Eth-Trunk 上行：带宽、哈希与成员

`display interface`（不带参数）的第一条通常是 Eth-Trunk，几个关键字段：

| 字段 | 值示例 | 含义 |
|---|---|---|
| `Link-type : trunk(configured)` | trunk | 上行是 trunk，业务靠放行 VLAN |
| `PVID` | 1 | 聚合口的 native VLAN，注意和成员口一致 |
| `Maximal BW` / `Current BW` | 20G / 20G | 两条 10G 成员都在转发；Current 小于 Maximal 说明有成员没选中 |
| `Hash arithmetic` | `SIP-XOR-DIP` | 按源/目的 IP 哈希，单条流仍只走一条成员 |
| `Last 300 seconds input rate` | 499856 bits/sec | 最近 5 分钟**平均**，不是峰值 |
| `CRC` / `Runts` / `Discard` | 全 0 | 上行物理层和队列都干净 |

`display interface brief` 里 `Eth-Trunk100` 下面缩进的两行就是成员口，两个都 `up/up` 才说明聚合完整。

## 排错：端口 up 但业务不通

**现象**：`display interface brief` 显示 `up/up`，但 ping 不通、业务中断，或时通时断。

**排查步骤：**

1. **确认物理与协商**
   ```
   display interface GigabitEthernet0/0/1
   ```
   看 `Speed` / `Duplex` / `Negotiation`，以及 `Last physical down time` 是否频繁刷新。

2. **看错包是否在增长**
   隔 1~5 分钟两次 `display interface`，对比 `CRC` / `Runts` / `Discard`。持续增长说明物理层或拥塞。

3. **确认 VLAN 归属**
   ```
   display port vlan interface GigabitEthernet0/0/1
   display vlan 10
   ```
   access 口 PVID 是否等于业务 VLAN；trunk 口是否放行了该 VLAN。

4. **确认 MAC 学到了**
   ```
   display mac-address interface GigabitEthernet0/0/1
   ```
   学不到 → 对端没发帧或 VLAN 不对；大量漂移 → 环路。

5. **确认 STP 状态**
   ```
   display stp brief
   ```
   端口是不是被阻塞成了 `ALTE/DISCARDING`。

6. **确认不是聚合/error-down**
   ```
   display eth-trunk 1
   display error-down recovery
   ```

7. **确认对端**
   ```
   display lldp neighbor interface GigabitEthernet0/0/1
   ```
   对端设备、端口是否和预期一致；再到对端做同样的检查。

**修复命令（按原因选）：**

```bash
# 端口被手工关掉
interface GigabitEthernet0/0/1
 undo shutdown

# 双工/速率不匹配：两端统一
interface GigabitEthernet0/0/1
 undo negotiation auto
 speed 1000
 duplex full

# VLAN 不对
interface GigabitEthernet0/0/1
 port link-type access
 port default vlan 10
# 或 trunk 放行
 port link-type trunk
 port trunk allow-pass vlan 10 20

# error-down 恢复
interface GigabitEthernet0/0/1
 shutdown
 undo shutdown

# 光口收光异常：换模块/跳线，清洁端面，检查弯折
```

**验证方案：**

```
display interface brief                       # 目标端口 up/up
display interface GigabitEthernet0/0/1        # 错包计数不再增长
display mac-address interface GigabitEthernet0/0/1   # 能学到对端 MAC
ping <对端地址>                                # 业务连通
# 观察 5~10 分钟，确认 Last physical down time 不再刷新
```

## 实测记录

- 平台：华为 VRP 系列 PoE 接入交换机（24×GE + 2×10GE，双 10GE 做 Eth-Trunk 上行）
- `display interface brief` 中 `*down` 的端口对应配置里的 `shutdown`；`undo shutdown` 后无设备的口变为 `down`（无星号），有设备的口变为 `up/up`
- 对已开启的端口再次 `undo shutdown`，返回 `Info: Interface ... is not shutdown.`，与链路是否 up 无关
- 批量 `undo shutdown` 后，LLDP 邻居表在约 1 分钟内由旧条目刷新为当前对端；`Exptime(s)` 在 90~119 之间波动，对应 TTL 120 秒
- `virtual-cable-test` 在链路 up 的 GE 电口上返回 `Pair A~D length: Unknown`、`Pair A~D state: Ok`，测试期间端口短暂中断
- Eth-Trunk 上行 `Maximal BW` 与 `Current BW` 均为 20G（2×10G 成员全部转发），`Last 300 seconds` 速率单位为 bits/sec

## 参考资料

- [华为 VRP 接口管理配置指导](https://support.huawei.com/enterprise/zh/doc/EDOC1100086551)
- [华为交换机 display interface 命令参考](https://support.huawei.com/enterprise/zh/doc/EDOC1100086552)
- [华为交换机查看端口流量：实时速率、历史峰值 Peak rate、利用率与采样窗口](./2026-10-10-华为交换机查看端口流量与峰值.md)
- [华为接入交换机配置归纳：IRF 堆叠、VPN 实例、BFD MAD 与两种接入场景对比](./2026-10-08-华为接入交换机配置归纳.md)
- [H3C 交换机 port link-aggregation group 1 是干什么的](./2026-10-22-H3C-链路聚合-port-link-aggregation-group命令.md)
- [Linux bonding 网卡绑定：七种模式与 LACP](../../tech/network/2026-09-29-Linux-bonding-网卡绑定详解.md)

## 一句话总结

端口检查就是按「`display interface brief` 定位 → `display interface` 看协商和错包 → 光口看 transceiver 收发光 → 链路层看 VLAN/MAC/STP/聚合 → 最后对日志和对端」这条链路走一遍；记住 `PHY` 管物理、`Protocol` 管链路层，而带星号的 `*down` 只是被人关掉了——先分清是配置关闭还是链路故障，再决定要不要动线和模块。
