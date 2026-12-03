---
title: VPC 网络是什么：云上虚拟私有云的 CIDR、子网、路由表、IGW/NAT 网关、对等连接与安全组，AWS 与阿里云逐项对照，以及它和 Cisco vPC（Virtual PortChannel）的区别
date: 2026-11-30
category: tech/network
tags: [VPC, 虚拟私有云, 云计算, AWS, 阿里云, 子网, CIDR, 路由表, NAT网关, 对等连接, 安全组, NACL, Transit-Gateway, Cisco-vPC, 端口通道]
status: resolved
---

## 问题

「VPC 网络」到底指什么？云上的 VPC 是怎么把一台台虚拟机隔离成私有网络的？CIDR、子网、路由表、网关、安全组分别管什么？VPC 之间怎么互通？AWS 和阿里云的 VPC 在术语和默认行为上有哪些差异？另外，网络设备里也常听到 vPC，那是同一个东西吗？

## 结论

**「VPC」有两个完全不同的含义，先分清：**

| 说法 | 全称 | 领域 | 一句话 |
|---|---|---|---|
| **云 VPC** | Virtual Private Cloud | 公有云 | 租户专属的、逻辑隔离的三层虚拟网络 |
| **Cisco vPC** | virtual PortChannel | 数据中心交换 | 两台 Nexus 交换机对外表现为一个逻辑端口通道 |

日常说「VPC 网络」，绝大多数指**云上的 Virtual Private Cloud**。它的最小模型是四件套：

```
VPC（一段 CIDR，如 10.0.0.0/16）
  ├── 子网（如 10.0.1.0/24，通常绑定一个可用区）
  ├── 路由表（决定 0.0.0.0/0 走 IGW 还是 NAT）
  └── 网关/连接（IGW、NAT、对等连接、VPN、专线）
```

**VPC 的本质是「把云厂商的物理网络切一块给你，用三层路由和策略做租户隔离」**：你只管子网、路由和安全组，不碰物理交换机；不同 VPC 默认完全隔离，要通必须显式建连接（对等连接、Transit Gateway、VPN、专线）。

三句话记住云 VPC：

1. **CIDR 是地基**——规划错了，后面 peering、专线全被地址重叠卡死；
2. **路由表决定流量去哪**——最长前缀匹配，子网必须关联路由表；
3. **安全组是有状态的实例级白名单，网络 ACL 是无状态的子网级规则**——两者别混。

本文以 AWS 和阿里云为主要参照，两家在第九节逐项对照；Cisco vPC 放在第十节。

## 详细分析

### 一、先分清两个同名概念

| | 云 VPC | Cisco vPC |
|---|---|---|
| 全称 | Virtual Private Cloud | virtual PortChannel |
| 解决什么 | 多租户网络隔离 | 两台交换机双活接入 |
| 工作层次 | 三层（IP 路由） | 二层（链路聚合） |
| 你操作的对象 | 子网、路由表、安全组 | peer-link、vPC 成员口 |
| 典型厂商 | AWS、阿里云、Azure、GCP | Cisco Nexus |
| 类比 | 云上的「私有数据中心网络」 | 跨设备的链路聚合 |

后文先讲云 VPC 的通用模型，第九节做 AWS 与阿里云的逐项对照，第十节单独讲 Cisco vPC。

### 二、VPC 的本质：租户专属的三层虚拟网络

传统 IDC 里，隔离靠 VLAN、VRF、独立交换机。云上把这些抽象成 VPC：

```
物理网络（云厂商）
  └── 叠加网络（VXLAN/Geneve 等封装 + 分布式虚拟路由）
        ├── 租户 A 的 VPC：10.0.0.0/16
        ├── 租户 B 的 VPC：10.0.0.0/16   ← 可以完全一样，因为互相不可见
        └── 租户 C 的 VPC：172.16.0.0/16
```

几个直接推论：

- **VPC 是三层概念**：子网是三层网段，不是传统 VLAN 广播域；多数云 VPC 不支持二层广播/组播（依赖 ARP 广播、VRRP 组播的协议不能照搬）。
- **VPC 内部路由是分布式的**：不用你配 VPC 内部路由，同一 VPC 内不同子网默认互通，靠的是云平台的虚拟路由。
- **VPC 是隔离边界**：不同 VPC 默认不通，安全组/ACL 是在这个边界之内再加一层。
- **CIDR 可以重复**：两个互不连接的 VPC 用同一个网段没问题；一旦要 peering，重叠就会失败。

这和 SDN 的 Overlay 是一个思路：底层物理网络对租户不可见，租户看到的是自己的虚拟拓扑。VXLAN/VNI 的具体封装见
[SDN 的 VXLAN Overlay 怎么读](./2026-10-20-SDN-VXLAN-Overlay-面板字段解读.md)。

### 三、最小模型：CIDR + 子网 + 路由表 + 网关

#### 1. VPC CIDR

创建 VPC 时必须给一段私有地址，例如：

```
10.0.0.0/16     → 65536 个地址，最常用
172.16.0.0/16
192.168.0.0/16
```

AWS 的 VPC CIDR 允许 `/16` 到 `/28`；子网也在这个范围内切。**规划要点**：

- 给未来增长留余量，别一上来就用 `/24`；
- 如果要和 IDC 或其他 VPC 互通，**必须避开对方网段**；
- 一旦有实例在用，改 CIDR 很麻烦，能提前规划就别事后补救。

#### 2. 子网（Subnet / VSwitch）

子网是 VPC 的一段，通常**绑定一个可用区**：

```
VPC 10.0.0.0/16
  ├── 10.0.1.0/24   可用区 A   公有子网
  ├── 10.0.2.0/24   可用区 B   公有子网
  ├── 10.0.11.0/24  可用区 A   私有子网
  └── 10.0.12.0/24  可用区 B   私有子网
```

**公有/私有不是子网的属性，而是路由表决定的**：子网的路由表里有 `0.0.0.0/0 → 互联网网关`，它就是公有子网；否则是私有子网。

**注意保留地址**：AWS 每个子网保留 5 个 IP（网络地址、VPC 路由器、DNS、预留、广播），所以 `/24` 实际可用 251 个。阿里云等厂商也保留首尾地址，具体数量看文档。算容量时别按 256 算。

#### 3. 路由表

每个子网关联一张路由表，核心是一条条 CIDR → 下一跳：

```
10.0.0.0/16     local                  ← VPC 内部，自动存在
0.0.0.0/0       igw-xxxx               ← 公有子网
0.0.0.0/0       nat-xxxx               ← 私有子网
10.1.0.0/16     pcx-xxxx               ← 去对等连接的另一个 VPC
192.168.0.0/16  vgw-xxxx               ← 去 IDC 的 VPN/专线
```

规则和物理路由器一样：**最长前缀匹配**。`10.1.5.0/24` 比 `10.1.0.0/16` 更具体，优先命中。路由目标不可用时，路由会变成 blackhole，流量被静默丢弃。

### 四、公网访问的两条路径：IGW 与 NAT 网关

#### 公有子网：直接走互联网网关

```
实例（有公网 IP/EIP）
   └── 子网路由 0.0.0.0/0 → IGW
          └── Internet
```

IGW 是 VPC 的互联网出口，云厂商侧做 NAT 和转发。实例要有公网 IP 或 EIP，或者前面挂负载均衡。

#### 私有子网：走 NAT 网关

```
私有子网实例（只有私网 IP）
   └── 子网路由 0.0.0.0/0 → NAT Gateway（部署在公有子网）
          └── IGW → Internet
```

| | IGW | NAT 网关 |
|---|---|---|
| 方向 | 双向 | **只允许出站发起**，回包可以 |
| 实例要求 | 有公网 IP/EIP | 不需要公网 IP |
| 用途 | 对外提供服务 | 私有子网下载补丁、调外部 API |
| 计费 | 通常不收网关费 | 按小时 + 流量计费 |

**经典错误**：把 NAT 网关建在私有子网里——它自己没有出口，私有子网也就上不了网。NAT 网关必须放在**有 IGW 路由的公有子网**。

### 五、VPC 之间怎么通：对等连接、Transit Gateway、VPN、专线

| 方式 | 拓扑 | 是否传递路由 | 适用场景 | 代价 |
|---|---|---|---|---|
| **VPC 对等连接**（Peering） | 1:1 | **不传递** | 两三个 VPC 少量互联 | 便宜、低延迟 |
| **Transit Gateway / CEN** | Hub-Spoke | **传递** | 多 VPC、多账号、多地域 | 按连接和流量收费 |
| **VPN 网关** | 点对点 | 可跑 BGP | VPC ↔ IDC，走公网加密 | 受公网质量影响 |
| **专线**（Direct Connect / Express Connect） | 点对点/多点 | 可跑 BGP | 稳定大带宽上云 | 贵、开通周期长 |
| **VPC Endpoint** | VPC → 云服务 | — | 私网访问对象存储等 | 通常免费/少量费用 |

#### 对等连接的两个硬限制

1. **不传递**：A↔B、B↔C 通了，A 和 C 仍然不通；要全通就两两建，或者上 Transit Gateway。
2. **CIDR 不能重叠**：`10.0.0.0/16` 和 `10.0.1.0/24` 有重叠就不行。

对等连接建好后，**两边路由表都要加对方网段**，只加一边是单向不通的常见原因。

#### Transit Gateway / CEN 解决什么

VPC 数量一多，两两 peering 是 `n(n-1)/2` 条连接，管理爆炸。Transit Gateway（AWS）/ CEN（阿里云）把 VPC、VPN、专线都挂到一个中心路由器上：

```
        VPC-A
          |
VPN ── TGW ── VPC-B
          |
        VPC-C
```

路由在 TGW 的路由表里集中控制，天然可传递，还能做网段隔离和路由策略。

### 六、安全两层：安全组与网络 ACL

| | 安全组（Security Group） | 网络 ACL（NACL） |
|---|---|---|
| 作用对象 | 实例/ENI | 子网 |
| 状态 | **有状态**：允许出站，回包自动放行 | **无状态**：回包要单独放行 |
| 规则类型 | **只有 allow** | allow + deny |
| 规则顺序 | 全部规则求值 | 按编号从小到大，命中即停 |
| 默认 | 拒绝所有入站、允许所有出站 | 默认允许所有 |
| 典型用途 | 精细到实例的访问控制 | 子网级粗粒度隔离 |

**最容易踩的坑：NACL 是无状态的**。客户端访问服务器的 443，服务器回包源端口是 443、目的端口是客户端临时端口（1024–65535）。如果 NACL 出站只放行了 443，回包会被丢，表现为「TCP 握手成功但业务卡住」。

**安全组引用**：同一 VPC 内，安全组可以直接引用另一个安全组作为源（而不是写 CIDR），实例扩缩容时不用改规则。

### 七、CIDR 规划与几个不能踩的边界

1. **先画全局地址规划**：VPC、子网、IDC、其他云、容器网段，全部列出来，确认不重叠。
2. **VPC 用大段，子网按可用区切**：`/16` 的 VPC，子网用 `/24`，每个 AZ 一组。
3. **预留增长**：数据库、容器、负载均衡都要地址。
4. **别用公网网段做内网**：`1.0.0.0/8`、`8.8.8.0/24` 这类地址会和真实互联网冲突。
5. **跨 AZ 流量可能收费**：高可用架构要接受这笔成本。
6. **修改 VPC CIDR 有约束**：可以追加辅助 CIDR，但主 CIDR 通常不能随意改小或改大。
7. **IPv6 是另一套规划**：VPC 的 IPv6 CIDR 和 IPv4 独立，安全组/路由要分别配。

### 八、一个请求的完整路径

假设私有子网里的实例 `10.0.11.5` 要访问 `https://example.com`：

```
1. 实例查路由表：0.0.0.0/0 → NAT Gateway
2. 包到 NAT 网关，源地址被转成 NAT 网关的 EIP
3. NAT 网关所在公有子网：0.0.0.0/0 → IGW
4. IGW 转发到 Internet
5. 回包沿原路径返回，NAT 网关按连接跟踪还原目的地址
6. 安全组：出站允许 443；回包因为有状态，自动放行
7. NACL：入站/出站都要放行对应端口（无状态）
```

这条路径能把 VPC 的主要组件串起来：**路由表决定下一跳，NAT 做源地址转换，安全组有状态，NACL 无状态**。

### 九、AWS 与阿里云 VPC 逐项对照

两家的模型几乎一一对应，差异集中在三处：**命名、默认资源、安全组语义**。

#### 1. 术语映射

| 能力 | AWS | 阿里云 |
|---|---|---|
| 虚拟网络 | VPC | 专有网络 VPC |
| 子网 | Subnet | **交换机 VSwitch** |
| 路由表 | Route Table | 路由表 |
| 互联网出口 | Internet Gateway（显式创建并挂到 VPC） | 互联网网关（VPC 内置，配公网 IP/EIP 即可出网） |
| 出站 NAT | NAT Gateway | NAT 网关 |
| 安全组 | Security Group | 安全组 |
| 子网级 ACL | Network ACL | 网络 ACL |
| VPC 互联 | VPC Peering | 对等连接 |
| 中心路由 | Transit Gateway | 云企业网 CEN（Transit Router） |
| VPN | Site-to-Site VPN | VPN 网关 |
| 专线 | Direct Connect | 高速通道 Express Connect |
| 私网访问云服务 | PrivateLink / VPC Endpoint | 私网连接 PrivateLink |
| 私有 DNS | Route 53 Private Hosted Zone | 云解析 PrivateZone |
| 流日志 | VPC Flow Logs | VPC 流日志 |

**阿里云的「交换机」不是硬件交换机，就是子网（VSwitch）。** 这是从传统网络或 AWS 转过来最容易误会的一个词——它绑定一个可用区，行为等同于 AWS 的 Subnet。

#### 2. 默认资源与创建顺序

| | AWS | 阿里云 |
|---|---|---|
| 默认 VPC | 每个地域自动创建一个默认 VPC（含默认子网、IGW、默认安全组），可删 | 通常不自动创建，需要先建 VPC 和 VSwitch（个别产品可能代建） |
| 创建顺序 | VPC → 子网 → IGW/NAT → 路由表关联 | VPC → VSwitch → EIP/公网 IP → NAT/路由 |
| 子网绑可用区 | 是 | 是（VSwitch 绑定可用区） |
| 子网改网段 | 创建后不能改 | VSwitch 创建后不能改 |
| VPC 改网段 | 可追加辅助 CIDR，主 CIDR 受限 | 支持添加附加 CIDR，主 CIDR 受限 |

**共同点**：子网/交换机创建后都不能改网段，规划时就要留足余量；VPC 本身可以追加地址段，但不要指望事后大改。

#### 3. 公网出口的差异

**AWS：**

- IGW 是独立资源，创建后 attach 到 VPC；
- 公有子网路由 `0.0.0.0/0 → igw-xxx`；
- 实例要有公有 IPv4 或 EIP；
- 私有子网用 NAT Gateway，**每个可用区各放一个**，避免跨 AZ 依赖和跨 AZ 流量费。

**阿里云：**

- 互联网网关是 VPC 自带的，不需要创建或挂载；
- ECS 分配「公网 IP」或绑定 EIP 就能出网；
- 私有子网用 NAT 网关做 SNAT，需要主动映射时用 DNAT；
- 创建时分配的公网 IP **不能解绑**，要灵活迁移就用 EIP。

#### 4. 安全组语义（最容易踩的差异）

| | AWS 安全组 | 阿里云安全组 |
|---|---|---|
| 规则动作 | **只有 allow** | **allow + deny** |
| 匹配方式 | 所有规则求值，任意 allow 即通过 | 按优先级（1–100，数字小优先）匹配 |
| 默认 | 拒绝入站、允许出站 | 默认拒绝入站、允许出站（以控制台为准） |
| 引用其他安全组 | 支持（同 VPC / 同地域对等连接） | 支持 |
| 有状态 | 是 | 是 |

从 AWS 迁到阿里云时，不能把「默认拒绝 + 只写 allow」的习惯直接搬过去——阿里云有显式 deny 和优先级，**优先级写反会出现「明明放行了却不通」**。

#### 5. 路由与互联

| 能力 | AWS | 阿里云 |
|---|---|---|
| 路由表 | main route table + 自定义，子网显式关联 | 系统路由表 + 自定义，VSwitch 关联 |
| 最长前缀匹配 | 支持 | 支持 |
| 策略路由 | 不支持（靠路由表 + 安全组组合） | 支持策略路由 PBR |
| 对等连接传递性 | **不传递** | **不传递** |
| 跨地域对等 | 支持 | 支持 |
| 中心枢纽 | Transit Gateway | CEN / Transit Router |
| 路由传播 | TGW 路由表、VPN BGP | CEN 自动学习、BGP |

#### 6. 计费差异（容易忽略）

两家都收：

- 跨可用区流量；
- NAT 网关实例费 + 处理流量费；
- 跨地域对等连接 / CEN 带宽费；
- 公网出方向流量费。

差异点：

- AWS 同地域跨 AZ 流量按 GB 计费（大多数地域）；阿里云同地域内网流量的计费规则不同，跨可用区是否单独收费以具体产品和账单为准；
- AWS NAT Gateway 按 AZ 部署，多 AZ 就是多份固定费用；阿里云 NAT 网关按规格和流量计费；
- AWS 同地域 VPC Peering 的跨 AZ 流量仍计费；阿里云跨地域对等连接通常要买带宽包。

#### 7. 从 AWS 迁到阿里云的对照清单

| 你在 AWS 用的 | 阿里云对应 |
|---|---|
| 默认 VPC + 默认子网 | 手动建 VPC + VSwitch |
| IGW + 公有子网 | VPC 自带互联网网关 + 公网 IP/EIP |
| NAT Gateway（每 AZ 一个） | NAT 网关（按可用区和规格） |
| Security Group（仅 allow） | 安全组（allow/deny + 优先级） |
| Network ACL | 网络 ACL |
| VPC Peering | 对等连接 |
| Transit Gateway | CEN / Transit Router |
| Direct Connect | 高速通道 |
| Route 53 Private Hosted Zone | PrivateZone |
| VPC Flow Logs → CloudWatch | VPC 流日志 → SLS |
| PrivateLink | 私网连接 |

迁移前先做三件事：**地址规划确认不重叠、安全组规则按 allow/deny + 优先级重写、路由和中心网关重新设计**。这三件事没做完，迁过去也是不通。

### 十、Cisco vPC（Virtual PortChannel）是什么

如果语境是数据中心交换机，vPC 指另一个东西：

```
        ┌── Nexus A ──┐
服务器 ─┤   vPC 成员口  ├─ peer-link ─┐
        └── Nexus B ──┘              │
              ↑                      │
        peer-keepalive（心跳）────────┘
```

两台 Nexus 交换机组成一个 **vPC domain**，对下游设备表现为**一台逻辑交换机 + 一个端口通道**：

- 下游服务器做 LACP，两条链路同时转发（active-active）；
- STP 把两台交换机看成一个逻辑桥，不会阻塞其中一条；
- 两台交换机控制面独立，通过 **peer-link** 同步 MAC/ARP 等表项；
- **peer-keepalive** 走独立管理链路，检测对端是否活着。

关键组件：

| 组件 | 作用 |
|---|---|
| vPC domain | 两台交换机的逻辑组 |
| peer-link | 承载 vPC 控制流量和部分数据流量，通常用多条高速链路聚合 |
| peer-keepalive | 心跳，判断对端是否存活 |
| vPC member port | 对接下游/上游的成员口 |
| orphan port | 只接在一台交换机上的普通口 |

**故障行为要记住**：peer-link 断开时，secondary 会挂起 vPC 成员口，避免双活变双主；peer-keepalive 断开也会触发一致性检查。所以 peer-link 和 keepalive 都要做冗余。

它和云 VPC 没有任何关系，概念上更接近**跨设备链路聚合**：与华为 M-LAG、H3C 的分布式聚合思路相近，和 Linux bonding 的 LACP 也是同一类问题——只是 vPC 把两端从「一台设备的两块网卡」扩展成了「两台设备」。

链路聚合的基础概念见
[H3C 链路聚合 port link-aggregation group 命令](../../ops/deploy/2026-10-22-H3C-链路聚合-port-link-aggregation-group命令.md)
和 [Linux bonding 网卡绑定](./2026-09-29-Linux-bonding-网卡绑定详解.md)。

## 排错：VPC 里的机器不通怎么查

**现象**：同 VPC 内 ping 不通、私有子网访问不了公网、对等连接一端通一端不通、端口能连但业务超时。

**排查步骤**：

1. **先确认源和目的的基本信息**
   - 实例的私网 IP、所在子网、安全组；
   - 目标 IP 属于哪个子网/VPC，是否在同一 VPC。

2. **查路由表**
   - 子网关联的路由表里有没有目标网段；
   - `0.0.0.0/0` 指向 IGW 还是 NAT；
   - 对等连接场景，**两边路由表都要有对方网段**。

3. **查安全组**
   - 入站是否放行源地址/源安全组；
   - 出站是否放行（默认通常全放，但有人会收紧）。

4. **查网络 ACL**
   - 入站和出站**都要**放行；
   - 回包需要放行临时端口（1024–65535）。

5. **查公网路径**
   - 公有子网：实例有没有公网 IP/EIP，路由是否指向 IGW；
   - 私有子网：NAT 网关是否在公有子网、是否绑了 EIP。

6. **查 DNS**
   - 跨 VPC 访问时，对等连接是否开启了 DNS 解析；
   - 私有域名有没有关联到 VPC。

7. **查实例自身**
   - 操作系统防火墙（iptables/nftables/firewalld）；
   - 服务是否监听在 `0.0.0.0` 而不是 `127.0.0.1`。

**常用验证命令**：

```bash
ip addr                      # 确认实例拿到的地址和网卡
ip route                     # 确认默认路由和网段路由
ping <对端私网 IP>
traceroute <对端私网 IP>      # 看在哪一跳断
nc -vz <对端 IP> 443         # 测端口
curl -v https://example.com  # 测七层
```

云侧用控制台或 CLI 查路由表、安全组、NACL 的绑定关系，比在实例里猜快得多。

**修复方向（按原因）**：

| 原因 | 修复 |
|---|---|
| 路由表缺目标网段 | 加路由，对等连接两边都加 |
| 安全组没放行 | 加入站规则，源可以是 CIDR 或另一个安全组 |
| NACL 挡了回包 | 放行出站临时端口 1024–65535 |
| NAT 网关在私有子网 | 迁到公有子网并绑 EIP |
| CIDR 重叠导致 peering 失败 | 重新规划网段，或改用 NAT/代理方案 |
| 跨 VPC DNS 不解析 | 开启 peering 的 DNS 解析选项 |

## 参考资料

- [AWS VPC 用户指南](https://docs.aws.amazon.com/vpc/latest/userguide/)
- [AWS VPC Peering 指南](https://docs.aws.amazon.com/vpc/latest/peering/)
- [AWS Transit Gateway 文档](https://docs.aws.amazon.com/vpc/latest/tgw/)
- [阿里云专有网络 VPC 文档](https://help.aliyun.com/zh/vpc/)
- [Azure 虚拟网络文档](https://learn.microsoft.com/zh-cn/azure/virtual-network/)
- [Google Cloud VPC 文档](https://cloud.google.com/vpc/docs)
- [Cisco Nexus vPC 配置指南](https://www.cisco.com/c/en/us/support/switches/nexus-9000-series-switches/products-installation-and-configuration-guides-list.html)
- [SDN 的 VXLAN Overlay 怎么读：VNI、VTEP 与 ECMP](./2026-10-20-SDN-VXLAN-Overlay-面板字段解读.md)
- [五元组是什么：源目 IP、端口与协议，以及它在 NAT 与哈希分流里的作用](./2026-10-30-五元组是什么-源目IP端口与协议的作用.md)

## 一句话总结

云 VPC 就是云厂商用叠加网络切给你的一个三层私有网络：CIDR 定边界、子网分可用区、路由表指方向、网关连接外部、安全组和 ACL 守门；AWS 和阿里云只是叫法不同（Subnet vs VSwitch、显式 IGW vs 内置互联网网关、仅 allow vs allow/deny），模型是一致的，而 Cisco vPC 只是两台交换机做跨设备链路聚合，和云 VPC 只是缩写撞名。把「路由决定去哪、安全组有状态、NACL 无状态」这三件事分清，VPC 里绝大多数不通的问题都能按图索骥。
