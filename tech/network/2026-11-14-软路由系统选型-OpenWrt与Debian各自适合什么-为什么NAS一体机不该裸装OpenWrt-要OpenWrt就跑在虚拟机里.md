---
title: 软路由系统选型：OpenWrt 与 Debian 各自适合什么、同一台机器兼顾 NAS 时为什么不该裸装 OpenWrt、真要 OpenWrt 就跑在虚拟机里
date: 2026-11-14
category: tech/network
tags: [软路由, OpenWrt, Debian, LuCI, nftables, dnsmasq, PPPoE, mihomo, 虚拟机, KVM, NAS, Jellyfin, 选型]
status: resolved
---

## 问题

准备拿一台 x86 小主机或旧台式机做软路由，绕不开的问题是：系统用 OpenWrt 还是普通 Linux 发行版（Debian、Ubuntu Server）？常见的两种说法互相矛盾——「做路由当然用 OpenWrt，专用系统」和「OpenWrt 只能当路由，干别的都不行」。两种说法都对，但都缺了前提。

## 结论

**选型的分界线不是「哪个系统更专业」，而是「这台机器只做路由，还是同时还要干别的活」。**

| 目标 | 该选 | 原因 |
| --- | --- | --- |
| 只做路由/代理，其余什么都不跑 | **OpenWrt** | 固件化、有 LuCI 网页、升级简单、占用小 |
| 同一台还要跑 NAS、媒体服务、容器、虚拟机 | **Debian 这类通用发行版** | 完整包生态、完整驱动、apt 生态、能装能调 |

因为**两者底下跑的是同一批程序**：PPPoE 是 `pppd`，DHCP 是 `dnsmasq`，防火墙从 OpenWrt 22.03 起也是 `nftables`（`fw4`），透明代理都能跑 mihomo。差别不在「能力」，而在「谁帮你把它们串起来」。

所以问题不是「OpenWrt 还是 Debian」，而是「要不要一层固件化的封装，以及愿不愿意为此放弃通用发行版的软件生态」。

## 详细分析

### 一、两者在功能上其实是同一套东西

| 功能 | OpenWrt 里的实现 | Debian 里的实现 |
| --- | --- | --- |
| 拨号 | `pppd`（`/etc/config/network` 描述） | `pppd`（`/etc/ppp/peers/*` 描述） |
| DHCP / DNS | `dnsmasq`（UCI 配置） | `dnsmasq`（`/etc/dnsmasq.d/*.conf`） |
| 防火墙 / NAT | `fw4`，底层 `nftables` | `nftables`（手写规则集） |
| 分流代理 | mihomo / OpenClash | mihomo |
| IPv6 RA | `odhcpd` | `radvd` 或 `dnsmasq` |
| 服务管理 | `procd` | `systemd` |

区别只在配置文件格式（UCI vs 原生 conf）和管理方式（`/etc/init.d/x restart` vs `systemctl restart x`）。

**「OpenWrt 转发更快」是误解。** 转发路径都在内核 netfilter 里，同一块网卡、同一个内核版本，吞吐没有系统级差别。OpenWrt 的优势是**默认参数已经调好**（conntrack、缓冲区、软件加速开关），Debian 要自己确认一遍。

### 二、真正的四个差别

| 维度 | OpenWrt | Debian |
| --- | --- | --- |
| 上手 | 刷固件，网页点几下就能上网 | 手写配置文件，理解每一层 |
| 软件生态 | `opkg`（新版转向 `apk`），包少且版本旧，偏路由/网络 | `apt`，几万个包，Jellyfin、驱动、数据库、容器全都有 |
| 升级 | `sysupgrade` 保留 `/etc/config`，整机换根文件系统 | `apt full-upgrade`，升级粒度到包 |
| 可调试性 | `logread`、`ubus`，工具链精简 | `journalctl`、`strace`、`tcpdump`、完整 coreutils |
| 内存占用 | 空载约 60–120MB | 空载约 250–400MB（最小安装） |

那句「OpenWrt 省资源」是真的，但省下来的是 200MB 左右——对一台 8GB 内存的机器毫无意义，对一台 512MB 的路由器才是关键。

### 三、同一台机器兼顾 NAS 时，裸装 OpenWrt 会卡在哪

这不是偏好问题，是几个具体的硬障碍：

1. **Jellyfin 没有官方 OpenWrt 包**。要用只能自己交叉编译，之后每次升级都得重来。
2. **VAAPI 硬解依赖被裁掉了**。Intel 核显硬解要 `intel-media-driver`（iHD）、`libva` 和一堆依赖，OpenWrt 的软件源为体积做了裁剪，缺哪个库就得自己补，而硬解失败时的现象只是「悄悄退回软解」，很难发现。
3. **Samba 是精简版**。基础共享能用，`vfs objects = fruit`（macOS）、ACL、AD 集成这些模块不一定齐。
4. **`sysupgrade` 会覆盖根文件系统**。手装的二进制（比如自己编译的 Jellyfin）和数据目录都在 `/etc/config` 之外，升级后要重新布置。
5. **没有完整的用户与服务模型**。OpenWrt 是单用户嵌入式系统，跑多用户服务、按用户分权限（Samba 用户库、Jellyfin 的 `render` 组）都要绕过它的设计。

一台机器只要承担了「文件服务器」这个角色，上述五条就会同时出现。这就是为什么「NAS + 路由一体机」几乎都用通用发行版。

### 四、确实想用 OpenWrt 的三种正确姿势

**1. 跑在虚拟机里（最常用）。** 宿主装 Debian 做 NAS，KVM 里跑 OpenWrt 做路由：

```text
物理网口 A ── 直通/桥接 ── OpenWrt (VM) ── 虚拟网卡 ── 宿主 bridge ── 内网
```

要点：

- 网卡用 `virtio`，配合网桥，i7 级别的 CPU 跑满千兆没有压力；做 PCIe 直通（`vfio-pci`）能进一步降低开销，但配置复杂度上升。
- **WAN 口最好直通给虚拟机**，否则宿主和虚拟机共享同一块网卡，拨号、NAT、防火墙会互相干扰。
- 宿主的 systemd-networkd 不要在直通出去的那块网卡上配地址。
- 代价：多一层虚拟化要维护；出问题时要在「宿主网络」和「虚拟机网络」之间来回判断。

**2. 单独一台小主机。** 路由和 NAS 物理分开，互不影响。这是最省心的组合，前提是愿意多一台设备的功耗和钱。

**3. OpenWrt 只做无线侧。** 路由、NAT、DHCP 仍在 Debian，OpenWrt 设备当 AP 用（关 DHCP、LAN 口上联）。这是最常见的混合方式，也是「旧路由改 AP」的升级版。

### 五、什么时候该反过来选 OpenWrt

| 情况 | 判断 |
| --- | --- |
| 只做路由，不跑任何服务 | OpenWrt，省心 |
| 不想碰命令行 | OpenWrt 或 iKuai |
| 硬件很弱（N100/4GB/单网口软路由盒子） | OpenWrt，占用低 |
| 要用 LuCI 里的现成插件（多拨、DDNS、家长控制） | OpenWrt |
| 同时要 NAS / 媒体 / 容器 / 虚拟机 | **Debian**，别犹豫 |
| 需要自己排查「为什么这个包没出去」 | Debian，工具链完整 |

**一台机器同时是路由器和 NAS 时，选 Debian 的核心理由不是「更强」，而是「不需要为另一份工作准备第二台机器」**——而一旦要跑第二个角色，OpenWrt 的每个优点（小、固件化、封闭）都会变成障碍。

### 六、Debian 方案要自己补齐的东西

选了通用发行版，就要接受「没人替你调默认值」。落地时要自己确认的四件事：

1. **转发与 conntrack**：`net.ipv4.ip_forward=1`、`nf_conntrack_max` 是否够（家用几千连接就够）。
2. **MTU 与 MSS**：PPPoE 的 1492 和 nftables 里的 MSS 钳制必须成对出现。
3. **反向路径过滤**：TUN 场景下 `rp_filter` 必须关，否则回包被静默丢弃。
4. **服务起停顺序**：`pppoe` → `nftables` → `dnsmasq` → `mihomo`，用 systemd 的 `After=`/`Wants=` 固定住，否则开机偶尔会「DNS 起来了但出口还没好」。

这些正是 OpenWrt 默认帮你做掉、而通用发行版要你亲手写一遍的部分。写一遍的收益是：出问题时你知道每一层长什么样。

## 参考资料

- [OpenWrt 官方文档：架构与软件包管理](https://openwrt.org/docs/start)
- [OpenWrt firewall4（nftables）说明](https://openwrt.org/docs/guide-user/firewall/firewall_configuration)
- [旁路由与软路由的区别：单臂路由数据流、网关指向与 DNS 劫持两种实现](2026-10-30-旁路由与软路由的区别-单臂路由数据流与网关指向和DNS劫持两种实现.md)
- [Debian 13 做主路由的完整配置：PPPoE、MTU 1492、MSS 钳制、nftables、rp_filter 与 mihomo TUN](../../ops/deploy/2026-10-31-Debian-13-做主路由的完整配置-PPPoE与MTU1492-MSS钳制-nftables-NAT与rp_filter-dnsmasq只发DHCP-mihomo-TUN的fake-ip分流.md)
- [7040 家庭服务器保姆级搭建手册：从装系统到 SMB 与 Jellyfin 与 mihomo 跑通](../../ops/deploy/2026-10-31-7040-家庭服务器保姆级搭建手册-现状盘点与采购清单-两种拓扑接线-从装系统到SMB与Jellyfin与mihomo跑通的逐步操作-性能边界评估.md)

## 一句话总结

OpenWrt 和 Debian 底下跑的是同一批程序，差别在「谁帮你串起来」：只做路由时那层封装是净收益，一旦这台机器还要当 NAS，封装就变成了限制——所以一体机用通用发行版，想要 OpenWrt 就把它放进虚拟机。
