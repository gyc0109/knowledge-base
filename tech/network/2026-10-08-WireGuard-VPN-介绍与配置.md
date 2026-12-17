---
title: WireGuard VPN 介绍与配置：内核态实现、Noise 协议与多 peer 组网
date: 2026-10-08
category: tech/network
tags: [WireGuard, VPN, UDP, 加密, 隧道, 内核态, Noise协议]
status: open
---

## 问题

WireGuard 是什么？和 OpenVPN、IPsec 有什么区别？怎么配置？

## 结论

WireGuard 是一个**现代 VPN 工具**，基于 **UDP**，使用 **Noise 协议框架**加密，**内核态实现**（Linux 5.6+），配置极简（类似 SSH 密钥对）。

| 特点 | 说明 |
|---|---|
| 协议 | UDP（默认端口 51820） |
| 加密 | Noise 协议框架（Curve25519、ChaCha20、Poly1305） |
| 实现 | 内核态（Linux 5.6+），性能极高 |
| 配置 | 密钥对 + endpoint + allowed-ips |
| Roaming | 支持（IP 变化自动重连） |
| MTU | 默认 1420（比传统 VPN 小） |

**一句话**：WireGuard = 极简配置 + 内核态性能 + 现代加密。

## 详细分析

### 一、WireGuard 是什么

下面这张图对比 GRE 隧道与 WireGuard 隧道的封装层次：

```mermaid
flowchart LR
    subgraph GRE["GRE 隧道：明文"]
        G1["外层 IP 头"] --> G2["GRE 头"] --> G3["内层 IP 包（明文）"]
    end
    subgraph WG["WireGuard 隧道：加密"]
        W1["UDP 头"] --> W2["WireGuard 头"] --> W3["加密的内层 IP 包"]
    end
```

WireGuard 是一个**点对点 VPN 隧道**，由 Jason A. Donenfeld 设计，2018 年并入 Linux 5.6 内核。核心设计哲学：**简单、安全、高性能**。

**和传统 VPN 的对比**：

| | WireGuard | OpenVPN | IPsec (StrongSwan) |
|---|---|---|---|
| 协议 | UDP | TCP/UDP | ESP/AH |
| 加密 | Noise 框架 | TLS/SSL | IKEv2 + ESP |
| 实现 | 内核态 | 用户态 | 内核态 |
| 配置复杂度 | 极简 | 中等 | 复杂 |
| 代码量 | ~4000 行 | ~10 万行 | ~40 万行 |
| 性能 | 极高 | 中等 | 高 |
| Roaming | 原生支持 | 需配置 | 需配置 |

**WireGuard 的设计哲学**：
- **简单**：配置像 SSH 一样，一对密钥搞定
- **安全**：使用现代加密协议，无加密协商（避免降级攻击）
- **高性能**：内核态实现，零拷贝，性能接近裸链路

#### 和 GRE 隧道的对比

GRE（Generic Routing Encapsulation）是传统的隧道协议，用 `ip tunnel add` 创建。两者都是 VPN 隧道，但关键区别是**加密**：

| | GRE 隧道 | WireGuard 隧道 |
|---|---|---|
| 创建命令 | `ip tunnel add gre1 mode gre local <IP> remote <IP>` | `ip link add wg0 type wireguard` |
| 封装协议 | IP Protocol 47 | UDP |
| **加密** | **不加密**（明文） | **加密**（Noise 框架） |
| 认证 | 无 | 公钥认证 |
| 握手 | 无（静态配置） | 自动握手（Noise 协议） |
| Roaming | 不支持 | 原生支持 |
| MTU | 1476 | 1420 |
| 组播/广播 | 支持 | 不支持 |
| 配置复杂度 | 简单 | 极简 |

**GRE 封装格式**：外层 IP 头 + GRE 头 + 内层 IP 包（明文）

**WireGuard 封装格式**：UDP 头 + WireGuard 头 + 加密的内层 IP 包

**什么时候用 GRE**：
- 只需要隧道，不需要加密（如内网互联、已经在外层有加密）
- 需要传输非 IP 协议（如 IPX、AppleTalk）
- 需要组播/广播（GRE 支持，WireGuard 不支持）

**什么时候用 WireGuard**：
- 需要加密（远程访问、跨公网通信）
- 需要 Roaming（移动设备）
- 需要简单配置（一对密钥搞定）

**一句话**：GRE 是「裸隧道」，WireGuard 是「加密隧道」。GRE 只负责封装和转发，不负责安全；WireGuard 在封装的基础上加了加密和认证。

### 二、WireGuard 的核心概念

#### 1. 密钥对

每个节点有一对密钥：
- **私钥**（private key）：保密，用于解密收到的数据
- **公钥**（public key）：公开，用于加密发给对方的数据

```bash
# 生成密钥对
wg genkey > privatekey
wg pubkey < privatekey > publickey
```

#### 2. 接口（Interface）

WireGuard 创建一个虚拟接口（如 `wg0`），有自己的 IP 地址：

```bash
ip link add wg0 type wireguard
ip addr add 10.77.0.1/24 dev wg0
ip link set wg0 up
```

#### 3. 对端（Peer）

每个 WireGuard 节点可以配置多个对端，每个对端有：
- **公钥**：对端的公钥
- **endpoint**：对端的 IP:端口（用于初始握手）
- **allowed-ips**：允许通过该对端路由的 IP 范围

#### 4. 握手（Handshake）

WireGuard 使用 Noise 协议框架进行握手，建立加密通道：
- 首次通信时自动握手
- 握手成功后，双方交换加密密钥
- 支持 roaming（IP 变化自动重新握手）

### 三、WireGuard 配置

#### 基本配置（两节点）

**节点 A（wg1）**：

```bash
# 生成密钥对
wg genkey | tee privatekey | wg pubkey > publickey

# 创建接口
ip link add wg0 type wireguard

# 配置 WireGuard
wg set wg0 private-key privatekey listen-port 51820
wg set wg0 peer <wg2公钥> endpoint 10.66.0.2:51821 allowed-ips 10.77.0.2/32

# 配置接口地址
ip addr add 10.77.0.1/24 dev wg0
ip link set wg0 up
```

**节点 B（wg2）**：

```bash
# 生成密钥对
wg genkey | tee privatekey | wg pubkey > publickey

# 创建接口
ip link add wg0 type wireguard

# 配置 WireGuard
wg set wg0 private-key privatekey listen-port 51821
wg set wg0 peer <wg1公钥> endpoint 10.66.0.1:51820 allowed-ips 10.77.0.1/32

# 配置接口地址
ip addr add 10.77.0.2/24 dev wg0
ip link set wg0 up
```

#### 配置文件方式

`/etc/wireguard/wg0.conf`：

```ini
[Interface]
PrivateKey = <wg1私钥>
Address = 10.77.0.1/24
ListenPort = 51820

[Peer]
PublicKey = <wg2公钥>
Endpoint = 10.66.0.2:51821
AllowedIPs = 10.77.0.2/32
```

启用：

```bash
wg-quick up wg0
wg-quick down wg0
```

#### 配置参数详解

##### `[Interface]` 段（本机配置）

| 参数 | 必填 | 说明 |
|---|---|---|
| `PrivateKey` | ✅ | 本机私钥（`wg genkey` 生成） |
| `Address` | ✅ | 本机隧道接口 IP（CIDR 格式） |
| `ListenPort` | ❌ | 监听端口（默认随机，建议固定） |
| `DNS` | ❌ | DNS 服务器（通过 resolvconf 设置） |
| `MTU` | ❌ | 接口 MTU（默认 1420） |
| `Table` | ❌ | 路由表编号（`off` 表示不操作路由表） |
| `PreUp` | ❌ | 接口启用前执行的脚本 |
| `PostUp` | ❌ | 接口启用后执行的脚本 |
| `PreDown` | ❌ | 接口关闭前执行的脚本 |
| `PostDown` | ❌ | 接口关闭后执行的脚本 |
| `SaveConfig` | ❌ | `true` 表示 `wg-quick down` 时保存配置 |

##### `[Peer]` 段（对端配置）

| 参数 | 必填 | 说明 |
|---|---|---|
| `PublicKey` | ✅ | 对端公钥 |
| `Endpoint` | ❌ | 对端 IP:端口（用于初始握手） |
| `AllowedIPs` | ✅ | 允许通过该对端路由的 IP 范围 |
| `PersistentKeepalive` | ❌ | 保活间隔（秒），NAT 后建议设 25 |
| `PresharedKey` | ❌ | 预共享密钥（额外加密层） |

##### 参数说明

**`PrivateKey`**：
```bash
# 生成密钥对
wg genkey > privatekey
wg pubkey < privatekey > publickey
```
私钥保密，公钥公开给对端。

**`Address`**：
```ini
Address = 10.77.0.1/24
```
隧道接口的 IP 地址，两端必须在不同子网。

**`ListenPort`**：
```ini
ListenPort = 51820
```
UDP 监听端口。一端固定，另一端可以随机（用于 NAT 穿透）。

**`Endpoint`**：
```ini
Endpoint = 10.66.0.2:51821
```
对端的公网 IP:端口。如果对端在 NAT 后，需要配置端口转发。

**`AllowedIPs`**：
```ini
AllowedIPs = 10.77.0.2/32
```
允许通过该对端路由的 IP 范围。可以写多个，用逗号分隔：
```ini
AllowedIPs = 10.77.0.2/32, 10.77.0.3/32
```

**`PersistentKeepalive`**：
```ini
PersistentKeepalive = 25
```
每 25 秒发一个保活包，防止 NAT 超时。NAT 后的节点建议设置。

**`DNS`**：
```ini
DNS = 8.8.8.8
```
通过 resolvconf 设置 DNS。需要系统安装 resolvconf。

**`MTU`**：
```ini
MTU = 1420
```
默认 1420。如果底层网络有额外封装（如 PPPoE），需要减小。

**`Table`**：
```ini
Table = 100
```
指定路由表编号。`off` 表示不操作路由表（用于自定义路由策略）。

**`PreUp` / `PostUp` / `PreDown` / `PostDown`**：
```ini
PostUp = iptables -A FORWARD -i wg0 -j ACCEPT
PostUp = iptables -t nat -A POSTROUTING -o eth0 -j MASQUERADE
PreDown = iptables -D FORWARD -i wg0 -j ACCEPT
PreDown = iptables -t nat -D POSTROUTING -o eth0 -j MASQUERADE
```
接口启用/关闭前后执行的脚本，常用于配置防火墙和 NAT。

##### 完整配置示例

```ini
[Interface]
PrivateKey = <本机私钥>
Address = 10.77.0.1/24
ListenPort = 51820
DNS = 8.8.8.8
MTU = 1420
PostUp = iptables -A FORWARD -i wg0 -j ACCEPT
PostUp = iptables -t nat -A POSTROUTING -o eth0 -j MASQUERADE
PreDown = iptables -D FORWARD -i wg0 -j ACCEPT
PreDown = iptables -t nat -D POSTROUTING -o eth0 -j MASQUERADE

[Peer]
PublicKey = <对端公钥>
Endpoint = 10.66.0.2:51821
AllowedIPs = 10.77.0.2/32
PersistentKeepalive = 25
```

### 四、WireGuard 的加密协议

WireGuard 使用 **Noise 协议框架**，具体算法：

| 用途 | 算法 |
|---|---|
| 密钥交换 | Curve25519（ECDH） |
| 对称加密 | ChaCha20 |
| 消息认证 | Poly1305 |
| 哈希 | BLAKE2s |

**特点**：
- **无加密协商**：双方使用固定的算法套件，避免降级攻击
- **前向保密**：每次握手生成新的会话密钥
- **抗重放**：使用 nonce 防止重放攻击

### 五、WireGuard 的 Roaming 支持

WireGuard 原生支持 **roaming**（漫游）：

- 节点 IP 变化后，自动重新握手
- 不需要重新配置
- 适合移动设备（手机、笔记本）

**原理**：
- 握手时验证公钥，不验证 IP
- 收到对端发来的握手请求，自动更新 endpoint
- IP 变化后，下次通信自动用新 IP

### 六、WireGuard 的多 peer 组网

下面这张图对比 Full Mesh 与 Hub-Spoke 两种组网方式：

```mermaid
flowchart LR
    subgraph MESH["Full Mesh：任意两点直连"]
        M1["wg1"] <--> M2["wg2"]
        M1 <--> M3["wg3"]
        M2 <--> M3
    end
    subgraph HUB["Hub-Spoke：wg2 与 wg3 只和中心 wg1 通信"]
        H1["wg1（中心）"] <--> H2["wg2"]
        H1 <--> H3["wg3"]
    end
```

WireGuard 支持 **full mesh**（全互联）或 **hub-spoke**（中心辐射）组网：

#### Full Mesh（全互联）

每个节点都配置其他所有节点为 peer：

```
wg1 ←→ wg2
wg1 ←→ wg3
wg2 ←→ wg3
```

**优点**：任意两点直接通信，延迟低
**缺点**：节点数多时配置复杂（n 个节点需要 n*(n-1)/2 条隧道）

#### Hub-Spoke（中心辐射）

一个中心节点，其他节点只和中心通信：

```
wg1 ←→ wg2
wg1 ←→ wg3
wg2 ←→ wg1（不直接通信）
```

**优点**：配置简单，中心节点统一管理
**缺点**：所有流量经过中心，中心是瓶颈

### 七、WireGuard 的 MTU 问题

WireGuard 默认 MTU 是 **1420**（比标准以太网 1500 小 80 字节）：

| 封装 | 开销 |
|---|---|
| UDP 头 | 8 字节 |
| WireGuard 头 | 32 字节 |
| 加密开销 | 16 字节（Poly1305 tag） |
| 总计 | 56 字节 |

**MTU 设置**：
- 如果底层网络 MTU 是 1500，WireGuard 接口 MTU 设为 1420
- 如果底层网络有额外封装（如 PPPoE），需要进一步减小 MTU

**MTU 不匹配的症状**：
- 小文件传输正常，大文件卡住
- SSH 能连上但传输大文件时断开
- `ping -s 1472` 不通但 `ping -s 1400` 通

### 八、WireGuard 的常用命令

| 命令 | 用途 |
|---|---|
| `wg show` | 查看所有 WireGuard 接口状态 |
| `wg show wg0` | 查看指定接口状态 |
| `wg show wg0 peers` | 查看对端列表 |
| `wg show wg0 latest-handshakes` | 查看最近握手时间 |
| `wg show wg0 transfer` | 查看流量统计 |
| `wg genkey` | 生成私钥 |
| `wg pubkey` | 从私钥生成公钥 |
| `wg set` | 配置 WireGuard 接口 |
| `wg-quick up wg0` | 启用 WireGuard 接口 |
| `wg-quick down wg0` | 关闭 WireGuard 接口 |

### 九、WireGuard 的优缺点

#### 优点

- **极简配置**：一对密钥 + endpoint + allowed-ips
- **高性能**：内核态实现，零拷贝，性能接近裸链路
- **现代加密**：Noise 协议框架，无加密协商
- **Roaming**：原生支持 IP 变化
- **跨平台**：Linux、Windows、macOS、iOS、Android

官方基准测试（同一台机器的吞吐与 ping 对比）：

![WireGuard 与 IPsec、OpenVPN 的吞吐量和延迟对比](../../assets/wireguard-performance.png)

*图：WireGuard Performance Comparison（出自 WireGuard 官方白皮书，作者即 WireGuard 作者 Jason A. Donenfeld），[CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)，经 [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:WireGuard_Performance_Comparison.png) 转存，未修改。*

#### 缺点

- **仅 UDP**：某些网络环境可能封 UDP
- **无用户认证**：只有公钥认证，无用户名/密码
- **无动态 IP 分配**：需要手动配置 IP 地址
- **无 NAT 穿透**：需要至少一方有公网 IP（或配合 NAT 穿透工具）

## 排错：WireGuard 常见问题

**1. 握手不成功**

检查：
- 公钥是否正确：`wg show wg0`
- endpoint 是否可达：`ping <对端IP>`
- 端口是否开放：`nc -zv <对端IP> 51820`
- 防火墙是否放行 UDP 51820

**2. 握手成功但 ping 不通**

检查：
- allowed-ips 是否正确：`wg show wg0 allowed-ips`
- 路由表是否正确：`ip route show`
- MTU 是否匹配：`ip link show wg0`

**3. 大文件传输卡住**

MTU 不匹配。尝试减小 MTU：

```bash
ip link set wg0 mtu 1380
```

**4. `wg: command not found`**

安装 wireguard-tools：

```bash
# Debian/Ubuntu
apt install wireguard-tools

# RHEL/CentOS
yum install wireguard-tools
```

**5. 内核模块未加载**

```bash
modprobe wireguard
```

## 实测记录

- 工具版本：wireguard-tools v1.0.20210914
- 内核：Linux 6.12.107，Debian 13
- 测试环境：`ip netns` + `veth` 两节点拓扑（wg1 ↔ wg2）
- 测试覆盖：密钥生成、接口创建、两节点隧道、多 peer 组网、握手信息、流量统计
- 验证结果：
  - 两节点隧道：ping 10.77.0.2 通（0.220ms）
  - 多 peer：wg1 同时连 wg2 和 wg3，ping 10.77.0.3 通（0.348ms）
  - 握手信息：`wg show wg0 latest-handshakes` 显示握手时间戳
  - 流量统计：`wg show wg0 transfer` 显示收发字节数
- GRE 对比测试：`ip netns` + `veth` 两节点拓扑，`ip tunnel add` 创建 GRE 隧道
- GRE 验证结果：ping 10.88.0.2 通（0.066ms），MTU 1476，无加密

## 参考资料

- [WireGuard 官网](https://www.wireguard.com/)
- [WireGuard 协议规范](https://www.wireguard.com/protocol/)
- [WireGuard 内核文档](https://www.kernel.org/doc/html/latest/networking/wireguard.html)
- [wg(8) man page](https://man7.org/linux/man-pages/man8/wg.8.html)
- [wg-quick(8) man page](https://man7.org/linux/man-pages/man8/wg-quick.8.html)
- [Linux 路由表为什么分多个表：local/main/default 与策略路由（ip rule）详解](./2026-10-08-Linux-路由表-为什么分多个表与策略路由.md)
