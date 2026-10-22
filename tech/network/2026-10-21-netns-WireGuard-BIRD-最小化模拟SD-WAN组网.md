---
title: 用 netns + WireGuard + BIRD 在一台机器上最小化模拟 SD-WAN：netns 拓扑、BGP 过滤器与可复现的收敛现象
date: 2026-10-21
category: tech/network
status: resolved
tags: [SDN, SD-WAN, WireGuard, BIRD, BGP, netns, veth, VNI, MTU, ECMP, 模拟实验, 路由收敛, SNAT]
---

## 问题

拿到了两个真实节点的面板（佛山 transit + 广州 branch，见「[SD-WAN 多站点组网是怎么搭起来的](./2026-10-20-SD-WAN-多站点组网-线路-VNI隧道与BGP对等的关系.md)」），想弄清这套 SD-WAN 是怎么搭起来的。但面板只能看到「配置好的状态」，看不到**行为**——线路切换时路由怎么收敛、多线路是否真的在分流、MTU 边界在哪。能不能在一台 Linux 服务器上用 netns（或 Docker）最小化模拟这套网络，把关键通信过程演示出来？

## 结论

可以，而且不需要 Docker 镜像、不需要 Open vSwitch：纯 `ip netns` + veth + 内核自带 WireGuard + BIRD 即可。完整实验环境在仓库外的 `/root/Labs/sdwan-sim/`（刻意放知识库外，避免被索引脚本当成笔记扫描），每个脚本独立可跑：

```bash
bash setup.sh      # 建环境（幂等，可反复重跑）
sleep 10           # 等 BGP 协商完（hold 6 / keepalive 2）
bash check.sh      # 十步逐层验证
bash show.sh       # 状态快照
bash failover.sh   # 收敛演示（两幕）
bash teardown.sh   # 完全拆除
```

模拟复刻的核心不变量：**一条线路 → 一条 WireGuard 隧道 → 一个 /23 隧道段 → 一条 eBGP 会话**。跑起来之后能亲眼看到面板读不出的四个行为：分支两路 BGP 都 Established 但内核只装一条路由（「多线路只走一条」的根源）、拔线时 WireGuard endpoint 漫游零丢包、隧道级故障经 hold timer 收敛约 6–10 秒、DF 位置 1400 即被 1420 的隧道 MTU 拦下。

## 详细分析

### 一、拓扑：9 个 netns 怎么映射真实站点

```
lan-hq 10.10.25.100 ──< branch (AS 4200000100, 广州园区)
                          ├ wan1 → adsl1 (SNAT→100.99.0.4)   ← 线路 1
                          └ wan2 → adsl2 (SNAT→100.99.0.6)   ← 线路 2
                                     │
                         wan0-br（根命名空间，扮演「运营商汇聚」）
                                     │
                        transit (AS 4200000103, 佛山 IDC, 100.99.0.2)
                          ├ wg10012 (VNI 10012) ←→ branch .2
                          ├ wg10014 (VNI 10014) ←→ branch .4
                          └ br10000 (VNI 10000, 100.65.0.1/23)
                               ├ core1 (AS 4200000101) → net-a 10.160.1.100
                               └ core2 (AS 4200000102) → net-b 10.177.1.100
```

| netns | 角色 | 对应真实面板 |
| --- | --- | --- |
| `branch` | 分支节点（两条 WAN） | 广州总部，AS 4200000100，ADSL 出口 |
| `adsl1` / `adsl2` | 运营商侧接入路由 + SNAT | 每条 ADSL 经 NAT 后在汇聚侧各分一个 100.99.0.x 远端 |
| `transit` | 汇聚节点 | 佛山开普勒二级机房，所有隧道对端 100.99.0.2 |
| `core1` / `core2` | 核心业务边界 | 两个 AS 域的前缀组（10.177/16 组 vs 10.160/16 组）|
| `net-a` / `net-b` / `lan-hq` | 业务终端 | 测通信用的「 ping 目标」 |

VNI→隧道的编号规则照真实面板复刻：VNI 10012 ↔ `100.65.12.0/23`，branch 侧是 `.2`，transit 侧是 `.1`，与「VNI ↔ 100.65.<后两位>.0/23 一条链路一个号」完全一致。

### 二、setup.sh 的六步骨架

1. **清场**：`ip netns pids` 杀掉残留进程再删 netns，连根命名空间的 veth 一并清（否则第二次跑报 File exists）。
2. **建桥**：根命名空间的 `wan0-br` 扮演「运营商汇聚网」，adsl1/adsl2 的 `eth_r` 和 transit 的 `wan0` 全挂上面——这样 transit 才能同时看到两条线的 NAT 后端点。
3. **多点接入**：core1/core2 用 veth 接 transit 侧的 `br10000`（100.65.0.1/23，扮演 VNI 10000 的大段），branch 侧 lan、两条 wan 各自独立段。
4. **SNAT 分线**：adsl1 把 `10.10.24.0/24` SNAT 成 `100.99.0.4`，adsl2 把 `10.10.26.0/24` SNAT 成 `100.99.0.6`——真实面板里每条 ADSL 各分配一个 `100.99.0.x` 远端 endpoint 就是这么来的（企业侧私网 NAT 到汇聚平台）。
5. **WireGuard**：branch 与 transit 侧各建 `wg10012`（listen 51820）和 `wg10014`（listen 51821），AllowedIPs 同时包含隧道段主机位与业务网段（内核 cryptokey 路由既当入站过滤又当出站选择）；MTU 1420，`persistent-keepalive 3`。
6. **BIRD**：每台一台 bird 进程，`bird -s var/<ns>.sock`，四个配置文件收在 `bird/*.conf`。用 `direct`（在 channel 里写 `ipv4 { ... }` 而非 `export next hop self`）+ `import filter / export filter` 按方向控制 RFC1918 前缀。

### 三、BIRD 过滤器：为什么必须分 biz_in / biz_out

第一版把过滤器写成单向（只放行业务网段），结果端到端 ping 全丢，原因藏在 return path：**核心收到分支的包后，没有到 `10.10.25.0/24` 的回程路由**。

正确做法：核心向 transit 导出自身的业务段（`biz_out`），同时从 transit 导入「自己的段 + 分支段」（`biz_in`）；分支 `route 10.10.25.0/24 via "lan"`（static + 接口名），导出 filter 只放这条。transit 则双向转发：从 core 学 `10.160/16`、`10.177/16` 等，从 branch 学 `10.10.25.0/24`。

### 四、check.sh 十步各验证什么

1. **underlay**：transit ping 两条线的汇聚端点（100.99.0.1 / .6）——隧道还没通也必须通，证明线路层独立于 Overlay。
2. **WireGuard handshake（branch 视角）**：`wg show` 看 latest handshake 与 transfer；transfer 为 0 说明隧道没起来。
3. **WireGuard handshake（transit 视角）**：看到的 peer endpoint 是 NAT 后的 `100.99.0.4/.6`，不是 branch 的私网 wan 地址——与真实面板「每条线一个远端」同一语义。
4. **BGP 会话**：branch 的 tr1/tr2（对端 100.65.12.1/.14.1，AS 4200000103）、core1/core2 各一条到 transit，全部应 Established。
5. **branch 收到的前缀**：`birdc show route all` 能看到同一前缀带两条不同下一跳的 BGP 路由（AS_PATH `4200000103 4200000101` 与 `…102`）。
6. **下一跳选择（关键）**：`ip route get 10.160.1.100` 应显示 `via 100.65.12.1 dev wg10012`——BGP 收了两份，内核只装最优一条。
7./8. **端到端**：lan-hq → 10.160.1.100（core2 段）与 → 10.177.1.100（core1 段），验证「穿越两条 BGP 跳 + 一条隧道仍通」。
9. **MTU 边界**：`ping -M do -s 1300` 通、`-s 1400` 不通（DF 位置 1400+28 > 1420），复现真实隧道 MTU 坑。
10. **transit 内部**：`ip route get` 到两个核心段的下一跳，确认 transit 是真正的中转点。

### 五、failover.sh 两幕与真实环境怎么对上

* **第一幕（拔线）**：`ip -n branch link set wan1 down` → 两条隧道的 endpoint 都自动漫游到 100.99.0.6（wan2），BGP 会话根本不掉，ping 零丢包。真实面板「企业侧一条线挂、整套隧道自动切换同一汇聚段」就是这个交互（WireGuard persistent-keepalive + endpoint roaming）。
* **第二幕（单隧道拔除）**：`ip -n branch link set wg10012 down` → tr1 在 hold timer 内转 `Neighbor lost`，tr2 仍 Established；路由切到 `via 100.65.14.1 dev wg10014`；**接口恢复后会话不是立刻回来**——实测要 35–85 秒，因为 BIRD 在会话失效后按连接重试计时器（60 秒起、逐次翻倍）重建 TCP，与拔线那一幕（会话根本不掉）形成鲜明对比。真实生产加 BFD 后检测能压到亚秒级，但恢复同样受对端重连策略约束。

### 六、show.sh 复现「多线路但流量只走一条」

iperf3 跑 3 秒 5 Mbit/s 后两隧道的 transfer 对比：

```
--- branch wg10012 --- transfer: 45.57 KiB received, 2.00 MiB sent
--- branch wg10014 --- transfer: 4.11 KiB received, 4.35 KiB sent
```

两条隧道、两个 Established 的 BGP 邻居、同一目的地下一跳都可达——但 BIRD 不给 branch 配 multipath，就把所有去往核心的流量压到其中一条。这就是真实面板读完「10 条线路、11 条隧道、但跟踪流量只见一条」的原因：**线路在控制面上是冗余的，数据面上是主备的**。想改成等价多路径，BIRD 在这里是 `protocol bgp { ipv4 { ... } }` 外的 `merge path` + 内核多路径支持，或者干脆删掉这一层简化假设。

### 七、用 Docker 打包：一条命令起实验环境

netns 实验本身已经隔离，打包成镜像是为了**免装依赖、可分发**：宿主机只要有带 WireGuard 内核模块的 Docker，不用装 bird2/iproute2/iperf3。

```bash
cd docker
docker compose build && docker compose up -d   # sdwan-sim:latest，后台容器
docker compose exec sim bash
# 容器内: cd /opt/sdwan-sim && ./setup.sh && sleep 10 && ./check.sh
docker compose down

# 不用 compose 等价的两种用法：
docker run --privileged --rm -it sdwan-sim:latest
docker run --privileged --rm sdwan-sim:latest setup check
```

镜像参数与理由：

| 配置 | 值 | 为什么 |
| --- | --- | --- |
| 基础镜像 | `debian:bookworm-slim` | 包里有 bird2（2.0.12）、wireguard-tools、iperf3，配置语法与脚本完全兼容 |
| 权限 | `--privileged`（或 `NET_ADMIN,SYS_ADMIN`） | 创建 netns/veth、配置 WireGuard、改 sysctl 都要求 |
| 网络 | `network_mode: none` | 实验全在容器内 netns，不需要外部网络；也避免与宿主机地址冲突 |
| 数据 | `keys/`、`var/` 运行时生成 | 镜像里不打包密钥，每次启动自签 |

**为什么是单容器而不是每个节点一个容器**：netns 已经提供与容器同级的网络隔离，但容器无法方便地建点对点 veth、把多个容器接到同一个 L2 桥并逐链路指定 MTU；拆成 9 个容器需要自定义 macvlan/ipvlan 和外部脚本编排，只增加成本、不更接近真实设备。需要更强的「独立内核」语义时，用多台 VM 直接跑同一套脚本更合适。

两个实测中踩到的点，脚本已修：

- **link down 删除静态路由且不恢复**：`ip link set wan1 down` 时内核会连带删除 `via 10.10.24.11 dev wan1` 的 underlay 路由，`up` 后不自动回来。真实 SD-WAN 由守护进程重新下发；实验里 failover.sh 开头用 `route replace` 幂等补回。
- **镜像里的脚本是构建时快照**：改完宿主机脚本要重新 `build`，临时验证可以 `docker cp` 进去。

## 实测记录

机器：Linux aa871a7a394e 6.12.111+deb13-amd64，Docker 容器内跑。

- setup.sh 首跑 → second 跑循环验证幂等，所有 BGP 会话 5–10 秒内 Established。
- check.sh 第 9 步：`ping -M do -s 1300` → OK；`-s 1400` → FAIL（1400+28 > 隧道 MTU 1420 上限）。
- failover.sh 第一幕：拔 wan1 后 tr1/tr2 均 Established，transit 视角 endpoint `100.99.0.4 → 100.99.0.6`，ping 3 发 0% 丢。
- failover.sh 第二幕：down wg10012 → tr1 事件 `Socket: Connection closed`，路由立刻切到 wg10014 端的 0.99.0.6 侧；up 恢复后 tr1 Established，路由回到 `via 100.65.12.1 dev wg10012`。
- 端到端 iperf3 `-b 5M -t 3`：wg10012 累计 ~2.00 MiB，wg10014 仅 ~4.35 KiB。
- Docker 版（debian bookworm，bird2 2.0.12，docker 26.1.5）：`docker run --privileged sdwan-sim:latest setup check` 十步全部通过；`docker compose` 起停同样正常。
- Docker 版第二幕实测：down wg10012 后 tr1 转 `Error: Neighbor lost`、路由切到 `dev wg10014`；恢复后 35 秒（轮询测得）会话回 Established、路由回到 `dev wg10012`，另一轮为 85 秒——恢复时间随 BIRD 连接重试退避浮动。

## 参考资料

- [SD-WAN 多站点组网是怎么搭起来的：节点 ASN、物理线路、VNI 隧道、BGP 对等与路由表如何逐层对上](./2026-10-20-SD-WAN-多站点组网-线路-VNI隧道与BGP对等的关系.md) — 面板逐字段解读与编号规则
- [SDN 的 VXLAN Overlay 怎么读：VNI 与 VTEP、远端 ARP 抑制、BGP 下一跳递归，以及面板字段逐项对照](./2026-10-20-SDN-VXLAN-Overlay-面板字段解读.md) — 同一套环境的 VXLAN/SDN 面板部分
- [WireGuard VPN 介绍与配置](./2026-10-08-WireGuard-VPN-介绍与配置.md) — AllowedIPs 双重语义、roaming 与 MTU 1420
- [Linux 路由表为什么分多个表：local/main/default 与策略路由（ip rule）详解](./2026-10-08-Linux-路由表-为什么分多个表与策略路由.md) — 真实 SD-WAN 用 fwmark + 策略路由绑线路而模拟里没做
- 实验目录：`/root/Labs/sdwan-sim/`（README.md 有完整拓扑图与逐文件说明；`docker/` 下是镜像与 compose）
