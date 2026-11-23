---
title: 7040 家庭服务器保姆级搭建手册：现状盘点与采购清单、加了网卡后直接做主路由的接线、从装系统到交换机开局再到 SMB/NFS/Jellyfin/mihomo 跑通的逐步操作与每步的预期输出、一次性切桥接的顺序与回退、以及 i7-6700 这套配置在各场景下的性能边界
date: 2026-10-31
category: ops/deploy
tags: [家庭服务器, 保姆级, 搭建手册, OptiPlex 7040, H3C, S5130S, I210, Debian, 软路由, 主路由, 旁路由, NAS, Samba, NFS, Jellyfin, mihomo, 性能评估, 采购清单]
status: open
---

> **现行完整方案（2026-11-14）**：本篇是 10-31 的初版手册，拓扑与切换顺序已被后续实测修正（光猫需 VLAN 41、交换机改用 VLAN 10、切换改为带闸门的三段式 Runbook）。执行请以 [家庭软路由与 NAS 完整实施方案](2026-11-14-家庭软路由与NAS完整实施方案-光猫桥接VLAN41与PPPoE-交换机VLAN10与trunk-nftables的NAT与MSS钳制-dnsmasq只发DHCP-mihomo的TUN与fake-ip分流-IPv6方案A-带闸门的切换Runbook与回退顺序.md) 为准，本篇保留为采购清单与性能边界的参考。

## 问题

手上的东西零散：一台 Dell OptiPlex 7040 MT、一块 1TB 的 M.2、一条光猫宽带、两台闲置家用路由器（其中一台在跑 Clash）、一台只支持无线的投影仪、两台要走网线的笔记本。目标是把它们拼成一套能长期运行的家庭服务器 + 全屋网络。

缺的是一份从头到尾、照着做就能跑通的顺序说明：**现在有什么、还要买什么、线怎么接、每一步敲什么命令、敲完应该看到什么、以及这套硬件到底够不够用。**

## 结论

**三句话概括：**

1. **要买三样东西**：H3C S5130S-28P-EI 交换机、Intel I210-T1 网卡、一根 RJ45 转 USB 的 Console 线。内存和机械盘可以暂缓——8GB 跑得动这套方案，1TB M.2 也宽敞，两者都是插拔件，随时能补。
2. **加了网卡就直接做主路由，不经过旁路由阶段**：光猫改桥接，7040 的 I210 接光猫拨号、板载口接交换机。旁路由只保留为「光猫改不了桥接」时的退路。**做法上是「软件先装齐、配置先写好、最后一次性切桥接」，而不是「先旁路由跑两周」。**
3. **性能上够用，边界清楚**：千兆 NAT、1080p 硬解、SMB 大文件、全屋代理都没问题；不够的是 4K 原盘转码、以及 8GB 内存下多开虚拟机。

| 能力 | 结论 | 依据 |
| --- | --- | --- |
| 千兆宽带拨号 + NAT | 够 | i7-6700 单核跑满千兆 PPPoE 有余量 |
| 全屋代理（透明代理） | 够 | 多线程吞吐可接近千兆 |
| SMB/NFS 大文件 | 够，网口是瓶颈 | NVMe 远超千兆的 118MB/s |
| Jellyfin 1080p 播放 | 够 | 直连不耗 CPU，转码走 VAAPI 硬解 |
| Jellyfin 4K 转码 | **不够** | HD 530 无 AV1 解码，HEVC 10bit 只部分支持 |
| 路由 + 共享 + 媒体同时跑（8GB） | 够 | 常驻约 2GB，转码时约 3GB |
| 同时跑多个虚拟机 | **不够** | 8GB 内存是硬限制，需加到 24GB |
| 无第二块盘时的备份 | **不行** | 同盘备份等于没备份，要外置盘或云 |

## 详细分析

### 一、现状盘点：手上有什么、缺什么

| 部件 | 现状 | 判断 |
| --- | --- | --- |
| 主机 | Dell OptiPlex 7040 MT，i7-6700，Q170 芯片组 | 可用，算力充足 |
| 内存 | 2×4GB DDR4，4 个插槽只用了 2 个 | 跑本方案够用，加内存是为了以后跑虚机 |
| 系统盘 | 1TB M.2（NVMe） | 已装 Debian 13，协议没问题 |
| 数据盘 | 无 | 暂缓：先用 M.2，代价是容量和备份 |
| 网口 | 板载千兆 ×1 | **主路由需要第二个口** |
| 显示 | 2×DP 1.2 + HDMI 1.4 | 装系统时用 |
| 电源 | 240W | 带 2–3 块硬盘足够 |
| 交换机 | 无 | 需要买 |
| 无线 | 两台家用路由器（一台跑 Clash） | 改成 AP 模式继续用 |
| 投影仪 | 只支持无线 | 走 Jellyfin 客户端或 DLNA |
| 笔记本 | 两台要走网线 | 插交换机即可 |

**唯一必须先确认的一件事：那块 M.2 是不是 NVMe。**

7040 的 M.2 插槽只走 PCIe，插 SATA 协议的 M.2 会在 BIOS 里显示 0GB——不是坏了，是协议不支持。看金手指：

- **M key 单缺口** → NVMe（PCIe），能用。
- **B+M 双缺口** → 多半是 SATA，插了不认。

确认不了就找台能用的笔记本插上去，看设备管理器/`lspci` 里是 NVMe 控制器还是 SATA 控制器。

如果是 SATA 的：买个 2.5 寸硬盘盒当普通盘用，系统另买一块便宜的 NVMe（256GB 足够装系统）。**不要为了省这点钱去研究转接卡，7040 的 M.2 槽转不出 SATA。**

### 二、采购清单

| 优先级 | 买什么 | 大概价位 | 为什么 | 验货要点 |
| --- | --- | --- | --- | --- |
| 1 | H3C S5130S-28P-EI | 二手 | 24 口千兆 + 无风扇 + 三层 | 背板标签型号必须完整，别买成 `-28S-EI`（有风扇） |
| 2 | Intel I210-T1 | 二手 | 补第二个网口做主路由 | `lspci` 看 `8086:1533`，驱动是 `igb` |
| 3 | RJ45 转 USB Console 线 | 新，几十块 | 交换机开局必须 | 认 FTDI 或 CH340 芯片，杂牌常不认 |
| 4 | 网线若干 | 新 | 布线 | 超五类就够千兆，别买成电话线 |
| 5 | USB-C 转 RJ45 ×2 | 按需 | 笔记本若无网口 | RTL8153 芯片，免驱 |
| 暂缓 | 2×8GB DDR4-2133 UDIMM | 二手/新 | 现有 2×4GB 够跑本方案，见下文 | 非 ECC，台式机 UDIMM，不是笔记本条 |
| 暂缓 | 机械硬盘 | 按需 | 先用 1TB M.2，见下文 | 监控盘（紫盘/酷鹰）比 NAS 盘便宜，家用够 |

**内存暂缓的理由**：本方案常驻约 2GB，8GB 有 6GB 余量，路由转发性能与内存容量基本无关。它真正卡住的是「以后想跑虚机或多容器」，而那属于另一类需求。内存条是插拔件，两分钟就能加，不存在「现在不买以后要重装」的问题。

**硬盘暂缓的理由**：4 个 SATA 口空着，加盘只需改一行 `fstab`。但暂缓有两个代价必须接受——容量约 900GB 可用，以及**单盘没有备份**。详见第十一节。

**关于加内存的姿势**：4 个插槽现在用了 2 个。要加就加两条 8GB，变成 24GB，原来的 4GB 条继续用；换掉的话那两条 4GB 卖不出价钱，等于白扔。现在 2×4GB 已经是双通道，所以不加内存不会损失带宽，只损失容量。

**关于网卡为什么买单口**：这套拓扑只需要两个网口，板载已经有一个。双口卡（i350-T2）多出来的口没有用途，价格还更高。

**关于交换机为什么是这台**：华为的 S1720/S1730S 无风扇但只有静态路由，S5720-SI 有真三层但带风扇（约 50dB）。S5130S-28P-EI 是唯一同时做到「无风扇」和「完整三层（静态/RIP/OSPF）」的型号，典型功耗只有 9W。详细对比见[交换机选型笔记](2026-10-30-家用二手企业级交换机怎么选-二层与三层分界-无风扇判定与H3C-S5130S-28P-EI配置.md)。

### 三、网络拓扑

#### 目标态：7040 做主路由（就按这个做）

光猫桥接，7040 双网口做主路由。**这是唯一需要搭的拓扑，不做旁路由。**

```text
ISP ── 光猫 (桥接，只做光电转换)
         │
         ▼ wan0（I210 网卡）
      ┌────────┐
      │  7040  │  Debian 13 · mihomo · dnsmasq · Jellyfin · Samba
      └────────┘
         │ lan0（板载网口）
         ▼ GE1/0/2
   ┌──── H3C S5130S-28P-EI ────┐
   │ GE1/0/3 → AP1 → Wi-Fi     │
   │ GE1/0/4 → AP2 → Wi-Fi     │
   │ GE1/0/5 → 笔记本 A        │
   │ GE1/0/6 → 笔记本 B        │
   └───────────────────────────┘
```

**两个口的物理分配**：`wan0` = I210 网卡接光猫，`lan0` = 板载口接交换机 `GE1/0/2`。WAN 放在 PCIe 卡上、LAN 放在板载口上，是为了让拨号断线只影响 `wan0`，内网链路始终稳定，随时能连进去看。

**切换时只动一根线**：把光猫的网线从交换机的 `GE1/0/1` 拔下来，插到 7040 的 I210 网卡上。交换机其余端口一个都不用碰——这是把 7040 固定接在 `GE1/0/2` 而不是 `GE1/0/1` 的原因。

#### 退路：万一光猫改不了桥接

部分地区的运营商光猫锁死了桥接选项，或者拿不到超级管理页。这种情况下才退回旁路由：光猫继续拨号并接交换机 `GE1/0/1`，7040 单网口做旁路由，只把光猫 DHCP 下发的 DNS 改成 `192.168.1.10`。

```text
光猫 (路由模式) ── GE1/0/1 ──[S5130S]── GE1/0/2 → 7040（旁路由，只用板载口）
```

这个模式的代价是：覆盖不全（写死 DNS、DoH、IPv6 直连会绕过），以及改成「网关指向」后带宽减半到约 470Mbps。**它是退路，不是中转站**——能桥接就别走这条路。

#### 地址规划

| 设备 | 地址 | 说明 |
| --- | --- | --- |
| 光猫 | 192.168.1.1 | 切桥接前是网关；桥接后只剩管理页 |
| 交换机 | 192.168.1.2 | 只是管理地址，不做网关、不开 DHCP |
| 7040 | 192.168.1.10 | 静态 |
| AP1 / AP2 | 192.168.1.21 / .22 | 关 DHCP，LAN 口上联 |
| 笔记本 | DHCP 或 .31 / .32 | — |
| DHCP 池 | 192.168.1.100–200 | 网关和 DNS 都指向 .10 |

#### 一个请求在这张网里怎么走

四种情况，每种只经过必要的设备。理解了这四条路径，后面任何「为什么不通」都能定位到具体一跳。

**1. 笔记本打开国内站（bilibili）**

```text
笔记本 → 交换机(二层转发) → 7040 lan0
      → 查 DNS(192.168.1.10:53) → mihomo 判定国内，返回真实 IP
      → 连真实 IP → 7040 forward 链 → ppp0 做 masquerade → 光猫(桥接透传) → 外网
```

关键点：DNS 返回真 IP 时，数据包**根本不进 TUN**，走的是普通 NAT 转发，所以国内站速度等于直接拨号，代理不为它付任何代价。

**2. 笔记本打开国外站（google）**

```text
笔记本 → 查 DNS(192.168.1.10:53) → mihomo 返回 fake-ip 198.18.x.x
      → 笔记本连 198.18.x.x → 内核按 mihomo 自动加的 auto-route 把包送进 tun0
      → mihomo 按「这个假 IP 对应哪个域名」匹配规则 → 选节点 → 出 ppp0
```

关键点：`198.18.x.x` 是假的，全网只有本机路由表认它。mihomo 记录「哪个域名分到了哪个假 IP」，所以规则匹配的是**域名**而不是 IP 地址——这是分流准确的根本原因，也是为什么关掉 fake-ip 后很多规则会失效。

**3. 笔记本访问 7040 上的 SMB / Jellyfin**

```text
笔记本 → 交换机 → 7040 lan0 → 同网段，二层直达
```

不经过 NAT，不经过 TUN，不出网口。关键点：mihomo 规则最前面必须有 `IP-CIDR,192.168.1.0/24,DIRECT`，漏了这条，内网地址会被当作普通流量塞进代理，表现是「NAS 有时候连得上，有时候连不上」。

**4. 手机连 Wi-Fi 看片**

```text
手机 → AP1(只做二层桥接，不路由不 NAT 不发 DHCP) → 交换机 → 7040 → 同上
```

关键点：AP 模式下的旧路由，身份就是「一个带无线的交换机端口」。它一旦还开着 DHCP，就会出现两台设备抢着发地址、终端时而走光猫时而走 7040 的情况。

**每一跳负责什么，坏了会怎样：**

| 设备 | 职责 | 它出问题时的症状 |
| --- | --- | --- |
| 光猫（桥接） | 只做光电转换，透传 PPPoE 帧 | 全家断网，`ppp0` 拿不到地址 |
| 7040 `wan0` | PPPoE 拨号、公网出口 | 同上 |
| 7040 `lan0` | 内网网关、DNS、DHCP 的唯一来源 | 终端拿不到地址或没有网关 |
| mihomo | DNS 分流、fake-ip、代理 | 国外站打不开；国内站变慢（规则错） |
| nftables | 转发放行 + 地址伪装 + MSS 钳制 | 能 ping 通但网页打不开（MSS），或完全不通（转发） |
| 交换机 | 纯二层转发 | 单个设备不通，其他正常 |
| AP1 / AP2 | 无线接入，二层桥接 | 该 AP 下的设备不通，有线正常 |

> **2026-11-23 实测修订**：本机最终网段是 `192.168.10.0/24`，两台 AP 由 DHCP 静态租约固定为 `.131`（Redmi AX3000，子 Mesh 有线回程）和 `.154`（另一台小米）。上表的 `.21/.22` 是施工前的规划值。

#### 实测：小米/Redmi 改「有线中继」后，管理地址在哪

这一步最容易卡住：恢复出厂、插上网线、DHCP 也给了地址，却再也打不开管理页。

原因：**恢复出厂默认是路由模式**，DHCP 地址落在它的 WAN 口上，而小米默认不允许从 WAN 侧进管理页；`192.168.31.1` 是它的 LAN 侧地址，只有连在它自己 Wi-Fi 后面的设备才走得到。

正确顺序（实测 Redmi AX3000，固件 1.0.68）：

1. 不插网线，手机连它恢复出厂后的默认 Wi-Fi，打开 `192.168.31.1`。
2. 进「选择配置类型」。选「有线中继」时它会检测 WAN 上行，**没插线会弹 `error1?from=wired`「未检测到入户网线」**——这是正常的，不是不能配。
3. 把它的 **WAN 口**插到交换机（VLAN 10 access 口），手机保持连它的 Wi-Fi 不要切走。
4. 回到 `192.168.31.1` 点「重新检测」，上游能拿到 DHCP 就能过，再选「有线中继」。
5. 保存后它重启，Wi-Fi 变成纯 AP，管理地址改为 **DHCP 下发的地址**；`192.168.31.1` 不再可达。

新版固件把这种有线中继呈现成 **「子 Mesh（有线回程）」**，页面里会画一个「主路由器」图标——那是它自己的 UI 概念，实际上游就是交换机后面的 7040，它只做二层桥接，不发 DHCP、不做 NAT。

**固定管理地址**：按它的 WAN 口 MAC 在 dnsmasq 里做静态租约：

```ini
dhcp-host=5c:02:14:f7:79:d0,192.168.10.131    # Redmi AX3000
```

**验证它真的在桥接**：手机连它的 Wi-Fi，拿到的地址应该是主网段 `192.168.10.x`；如果是 `192.168.31.x`，说明还在路由模式。也可以从主网络直接 `curl http://192.168.10.131/`，返回管理页就说明管理口已经在 DHCP 地址上。

**不要在它上面开 DHCP 或改 LAN 网段**——两台设备同时发地址，终端会时而走这个、时而走那个。

### 四、动手前必须确认的三件事

做完这三条再拆机，能省掉后面一大半返工：

- [ ] **M.2 是 NVMe**（见第一节）——已经能在这块盘上装 Debian 13 并启动，这一条自动成立
- [ ] **两台旧路由能改 AP 模式**：多数有「AP 模式」「有线中继」；没有就手动关 DHCP + 把 LAN IP 改成 `.21`/`.22` + 上联插 LAN 口
- [ ] **能登进光猫的超级管理页，且桥接选项可用**：这是主路由方案成立的前提。进不去就只能走第三节末尾那条退路（光猫继续拨号、7040 做旁路由），代价是覆盖不全和带宽减半

桥接这一条确认可行之后，第三节那条退路就用不上了——**它只是「万一」时的备案，不占用施工时间**。

顺带记下：宽带账号密码、有没有 IPTV 专用口（有的话那口不能占）。

**要带在身上的一串信息**（缺一条，施工当天就可能卡住）：

| 信息 | 从哪拿 | 为什么必须有 |
| --- | --- | --- |
| 宽带账号 + 密码 | 装机单、运营商 App、客服 | 切桥接后由 7040 拨号，没有它全家断网 |
| 光猫超级管理页账号 | 光猫背面、装维师傅、运营商客服 | 普通账号看不到桥接选项 |
| IPTV 是否需要 | 光猫后台的 WAN 列表 | 有 IPTV 时桥接方式不同，别把它绑定的口占掉 |
| 旧路由的 LAN IP 与登录密码 | 路由器背面标签 | 改成 AP 模式时要登录一次 |
| 投影仪的 Wi-Fi 规格 | 说明书或商品页 | 只有 2.4G 的话，4K 原盘是硬件天花板 |

**IPv6 不在这张表里，因为它是个决策题不是资料题**：先按主路由配置笔记第十二节的**方案 A**（7040 自己有 v6、内网纯 IPv4）上线，IPv4 全部跑稳之后再评估要不要升完整双栈。判断依据只有三条：`ppp0` 有没有 v6 全局地址、宽带有没有下发 PD 前缀、节点有没有 v6 出口。**多数节点的 v6 出口是缺的**，这是完整双栈最常见的翻车点。

**要提前下载好、放在 U 盘里的东西**（切桥接后可能就装不了）：

```text
debian-13-amd64-netinst.iso        系统已装则可省，但建议留一份做救援盘
mihomo-linux-amd64-vX.Y.Z.gz       若仓库里没有这个包，只能手动装
jellyfin 的 apt 源清单与 GPG key     或完整的 .deb 包
intel-media-va-driver-non-free 等驱动包
订阅链接 / 节点信息                  抄在纸上或另一台能联网的设备里
```

**要备的线和工具**：

| 物品 | 数量 | 说明 |
| --- | --- | --- |
| 超五类或六类成品网线（短线） | 6~8 根 | 光猫→7040、7040→交换机、交换机→两台 AP、交换机→两台笔记本，留两根备用 |
| RJ45 转 USB Console 线 | 1 根 | 交换机开局必须；FTDI 或 CH340 芯片 |
| USB-C 转 RJ45 | 按需 | 笔记本没有网口时 |
| 网线钳 + 水晶头 + 测线仪 | 按需 | 只有需要穿墙布线、自己压头时才买 |
| 标签纸 / 记号笔 | 1 套 | 十几根线插满之后，只有标签能救你 |
| 排插 | 1 个 | 交换机 + 7040 + 光猫，位置通常在弱电箱附近 |

**Console 线的用法**（交换机第一次配置只能走这条）：

```bash
# Linux / macOS
screen /dev/tty.usbserial 9600      # 设备名用 ls /dev/tty.* 或 ls /dev/ttyUSB* 查
# Windows 用 PuTTY / MobaXterm，串口 9600-8-N-1，无流控
```

波特率固定 **9600**，敲回车出现 `<H3C>` 提示符就是连上了。这不是网线能替代的——交换机出厂没有 IP，只能从 Console 口进去给它配第一个地址。

---

### 五、第一步：装系统与基础配置

**已经装好 Debian 13 的机器，本节只做两件事**：确认分区里给系统留了足够空间、`/` 还剩多少可用；跳到第 2 部分把基础工具和网络管理方式统一掉。重装才需要看第 1 部分。

**1. 做启动盘、装 Debian 13**

用 Ventoy 或 `dd` 把 Debian 13 的 ISO 写到 U 盘，开机按 F12 选 U 盘启动。分区建议：

```text
/        60GB（ext4）
/boot    1GB
swap     8GB（不加内存时更需要它兜住峰值）
/home    剩余（或整个给 /）
```

数据盘先不装，等系统跑起来再加。

**2. 装完先做三件事**

```bash
# ① 更新
apt update && apt full-upgrade -y

# ② 装基础工具
apt install -y curl vim htop iotop nftables samba nfs-kernel-server

# ③ 固定 IP：用 systemd-networkd 的 .link/.network（见配置笔记第一、二节）
#    不要同时留 NetworkManager —— 两套网络管理并存时，静态地址会被它改回去
```

**预期结果**：`ip -br addr` 能看到固定地址，`ping 223.5.5.5` 通。

**全套软件清单**（分四组，前两组必装，后两组按需）：

| 分组 | 包 / 来源 | 干什么 |
| --- | --- | --- |
| 路由 | `ppp` `pppoe` | PPPoE 拨号，切桥接的前提 |
| 路由 | `nftables` | 地址伪装、转发放行、MSS 钳制 |
| 路由 | `dnsmasq` | 只发 DHCP，DNS 让给 mihomo |
| 路由 | mihomo（官方二进制，**不在仓库里**） | DNS 分流 + TUN 代理 |
| 共享 | `samba` | Windows / Mac / 电视盒子访问 |
| 共享 | `nfs-kernel-server` | Linux 主机、Kodi 访问 |
| 媒体 | jellyfin（**官方 apt 源**） | 播放与硬解转码 |
| 媒体 | `intel-media-va-driver-non-free` `vainfo` | VAAPI 硬解驱动，**在 non-free 里** |
| 备份下载 | `borgbackup` `qbittorrent-nox` | 备份与下载，按需 |
| 工具 | `curl vim htop iotop iftop tcpdump mtr-tiny ethtool iperf3 bind9-dnsutils` | 排错用，占用很小 |

三个**不在普通仓库**的组件，装法各不相同：mihomo 下静态二进制，Jellyfin 加官方源，VAAPI 驱动要先开 `non-free` 组件。具体命令见[服务层笔记](2026-10-31-7040-上的服务层配置-Samba与NFS共享-Jellyfin用VAAPI硬解并让投影仪直连-mihomo策略组与分流规则及订阅自动更新-开机自启.md)。

**不要装的三个东西**：`NetworkManager`（和 networkd 抢网卡）、`systemd-resolved`（会占住 53 端口让人以为 mihomo 挂了）、桌面环境（多花 300MB 内存和一堆自动启动的服务）。已经装了的话禁用掉：

```bash
systemctl disable --now NetworkManager systemd-resolved
```

**3. 插上网卡、确认识别**

关机插 I210，开机后：

```bash
lspci -nn | grep -i ethernet
# 应该看到 8086:1533
ip -br link
# 应该有两个网口
```

如果只有一个，检查卡插紧没有、换插槽再试。

---

### 六、第二步：交换机上线（半天）

**1. 先不接线，单独给交换机通电**

用 Console 线连电脑（USB 转 RJ45），用 PuTTY / minicom / `screen` 连上，波特率 **9600**。

```bash
screen /dev/ttyUSB0 9600
```

按回车出现 `<H3C>` 提示符就说明通了。**这一步不通，后面全白搭**，所以先单独验。

**2. 恢复出厂（二手设备必做）**

```text
<H3C> reset saved-configuration
<H3C> reboot
```

重启时问是否保存配置，选**不保存**。二手交换机最常见的问题是带着上家的管理密码，进都进不去。

**3. 配管理地址和 SSH**

```text
<H3C> system-view
[H3C] sysname sw-core
[sw-core] interface Vlan-interface 1
[sw-core-Vlan-interface1] ip address 192.168.1.2 255.255.255.0
[sw-core-Vlan-interface1] quit
[sw-core] local-user admin class manage
[sw-core-luser-manage-admin] password simple 换成你的密码
[sw-core-luser-manage-admin] service-type ssh
[sw-core-luser-manage-admin] authorization-attribute user-role network-admin
[sw-core-luser-manage-admin] quit
[sw-core] ssh server enable
[sw-core] line vty 0 63
[sw-core-line-vty0-63] authentication-mode scheme
[sw-core-line-vty0-63] protocol inbound ssh
[sw-core-line-vty0-63] quit
[sw-core] save force
```

**预期结果**：网线插上后 `ping 192.168.1.2` 通，`ssh admin@192.168.1.2` 能登录。

**4. 接线，两台旧路由改 AP**

按拓扑图插线。两台旧路由的操作：

| 步骤 | 做什么 |
| --- | --- |
| ① | 登录路由后台，找到「AP 模式」或「有线中继」，一键切换 |
| ② | 没有这个选项：**关掉 DHCP** |
| ③ | 把 LAN IP 改成 `192.168.1.21` / `.22`（和光猫同网段，不冲突） |
| ④ | 上联线插 **LAN 口**，不是 WAN 口 |

**最容易错的一步**：上联插错成 WAN 口。那样路由会自己做一层 NAT，设备跑到另一个网段，投影仪和 7040 互相看不见。判断方法：接在这台路由下的设备，`ip route` 里的网关应该是 `192.168.1.1`，不是 `192.168.1.21`。

**5. 验证收敛成功**

```bash
ping 192.168.1.10     # 7040
ping 192.168.1.2      # 交换机
ping 192.168.1.21     # AP1
arp -a                # 所有设备应该都在 192.168.1.x
```

投影仪连上 Wi-Fi 后，在电脑上应该能发现它（DLNA 发现需要同一网段，这一步就是在验证这条）。

---

### 七、第三步：存储与共享

**1. 准备数据目录（暂时只有这一块 M.2）**

```bash
mkdir -p /srv/data/{media/{movies,tv,music},share,backup,downloads}
```

现在 `/srv/data` 只是系统盘上的一个普通目录、一个路径约定。之后装机械盘时，把它格式化成 ext4，**挂到同一个 `/srv/data`**，`rsync` 一次把老数据推过去即可——所有服务、共享路径、Jellyfin 库路径都不用改。这就是先定好挂载点的意义。

```bash
lsblk                          # 加盘后确认盘符，别搞错盘
mkfs.ext4 /dev/sdb1            # 确认它是空盘再做，这条会清空分区
mkdir -p /mnt/newdisk && mount /dev/sdb1 /mnt/newdisk
rsync -aHAX /srv/data/ /mnt/newdisk/     # 先拷到临时挂载点
umount /mnt/newdisk
```

拷完再按下面的 `fstab` 行把新盘挂到 `/srv/data`，重启后 `findmnt /srv/data` 确认挂的是新盘而不是系统盘上的目录。

```fstab
# /etc/fstab
UUID=xxxxxxxx /srv/data ext4 defaults,nofail,x-systemd.device-timeout=10s 0 2
```

```bash
mount -a && findmnt /srv/data
```

**`nofail` 不能省**：盘掉线时不加这个参数，开机会卡在 emergency mode，表现是「机器连不上，插显示器才发现停在黑屏」。

**2. 目录权限**

```bash
groupadd -f media
chgrp -R media /srv/data/media
chmod -R 2775 /srv/data/media
```

`2775` 的 `2` 是 setgid，新文件自动继承组，省得每次手工改。

**3. Samba**

```bash
useradd -M -s /usr/sbin/nologin gyc     # 已有用户跳过
smbpasswd -a gyc                        # 关键：Samba 用户库和系统用户库是两套
```

配置见[服务层笔记第二节](2026-10-31-7040-上的服务层配置-Samba与NFS共享-Jellyfin用VAAPI硬解并让投影仪直连-mihomo策略组与分流规则及订阅自动更新-开机自启.md)，核心是两段：`[media]` 只读给 `@media` 组，`[share]` 可写给个人用户。

**验证**：

```bash
testparm
systemctl restart smbd nmbd
smbclient -L //192.168.1.10 -U gyc
```

Windows 上访问 `\\192.168.1.10\share`。

**4. NFS**（可选，给 Linux 和 Kodi）

```conf
# /etc/exports
/srv/data/media  192.168.1.0/24(ro,sync,no_subtree_check)
/srv/data/share  192.168.1.0/24(rw,sync,no_subtree_check)
```

```bash
exportfs -ra && systemctl enable --now nfs-server
showmount -e 192.168.1.10
```

**SMB 和 NFS 的分工**：Windows/Mac 用 SMB；Linux 和部分电视盒子用 NFS；**投影仪两个都不用**，走 Jellyfin。

---

### 八、第四步：Jellyfin

**1. 装**

```bash
apt install -y curl gnupg
mkdir -p /etc/apt/keyrings
curl -fsSL https://repo.jellyfin.org/jellyfin_team.gpg.key \
  | gpg --dearmor -o /etc/apt/keyrings/jellyfin.gpg
echo "deb [signed-by=/etc/apt/keyrings/jellyfin.gpg arch=$(dpkg --print-architecture)] \
https://repo.jellyfin.org/debian trixie stable" \
  > /etc/apt/sources.list.d/jellyfin.list
apt update && apt install -y jellyfin
```

**2. 硬解三件套**

```bash
apt install -y intel-media-va-driver-non-free vainfo
usermod -aG render,video jellyfin
vainfo --display drm --device /dev/dri/renderD128 | grep VAProfile
```

**预期结果**：输出里有 `VAProfileH264High` 和 `VAProfileHEVCMain`。

如果只有 `VAProfileNone`：驱动没装对，或者 `non-free` 源没启用。Debian 13 的源文件里 `Components` 要包含 `non-free non-free-firmware`。

**3. 网页配置**

浏览器打开 `http://192.168.1.10:8096`，建管理员账号，媒体库指向：

```text
/srv/data/media/movies
/srv/data/media/tv
/srv/data/media/music
```

然后到 控制台 → 播放，开硬件加速：

| 设置 | 值 |
| --- | --- |
| 硬件加速 | VAAPI |
| 设备 | `/dev/dri/renderD128` |
| 启用解码 | H.264、HEVC |
| 启用编码 | 低电压 H.264 |
| AV1 | **不要开**（HD 530 不支持） |

**4. 投影仪接入**

优先装 Jellyfin 客户端（Android TV 系统可装），服务器地址直接填 `http://192.168.1.10:8096`——不依赖自动发现，最稳。

装不了客户端就装 DLNA 插件（控制台 → 插件），投影仪的「媒体服务器」列表里会出现。

**验证标准**：播放页面 → 播放信息，看到 **Direct Play**。出现 Transcode 说明在做实时转码，1080p 没问题，4K 会卡。

---

### 九、第五步：把路由配置写完，但先不启用

这一步是**整份手册里最关键的安排**：切桥接是一次性动作，切完之后如果路由配置有错，`apt install` 都跑不了，只能靠 Console 或重装。所以顺序必须是——**所有软件先装齐、所有配置先写好、语法先验过，最后才切网络。**

**1. 装齐软件（此时还有网）**

```bash
apt install -y ppp pppoe nftables dnsmasq
```

**mihomo 不在 Debian 仓库里**，单独装——把官方 Release 的静态二进制放进去，再补一个 systemd 单元：

```bash
tar -xzf mihomo-linux-amd64-vX.Y.Z.gz
install -m755 mihomo /usr/local/bin/mihomo
mkdir -p /etc/mihomo
mihomo -v                       # 确认能跑
```

systemd 单元的写法见[服务层笔记第七节](2026-10-31-7040-上的服务层配置-Samba与NFS共享-Jellyfin用VAAPI硬解并让投影仪直连-mihomo策略组与分流规则及订阅自动更新-开机自启.md)。

**2. 写好五个配置文件，但都不启动**

| 文件 | 内容见 |
| --- | --- |
| `/etc/systemd/network/10-wan.link`、`11-lan.link` | [配置笔记第一节](2026-10-31-Debian-13-做主路由的完整配置-PPPoE与MTU1492-MSS钳制-nftables-NAT与rp_filter-dnsmasq只发DHCP-mihomo-TUN的fake-ip分流.md) |
| `/etc/systemd/network/20-wan.network`、`30-lan.network` | 同第二节 |
| `/etc/ppp/peers/dsl-provider` + `pppoe.service` | 同第三节 |
| `/etc/sysctl.d/99-router.conf` | 同第四节 |
| `/etc/nftables.conf` | 同第五节 |
| `/etc/dnsmasq.d/lan.conf` | 同第六节 |
| `/etc/mihomo/config.yaml` | 同第七节 |

**3. 现在只做一件事：把 7040 的地址钉成 `.10`**

此时光猫还在发 DHCP，7040 拿的是动态地址。手工改成静态，网关仍指光猫：

```bash
ip addr add 192.168.1.10/24 dev lan0     # 先手工验证不冲突
```

这样切桥接前后地址不变，Jellyfin、SMB 的书签、投影仪里填的服务器地址全都不用改。

**4. 先验语法，别等到切换当天才发现写错**

```bash
nft -c -f /etc/nftables.conf        # 只检查不加载
dnsmasq --test                      # 配置语法
mihomo -t -d /etc/mihomo            # 配置文件校验
sysctl --system                     # 应用内核参数（这一步可以现在就生效）
```

四条都通过，再往下走。`ppp` 没有干跑模式，只能靠切换当天现验。

**5. 先别设开机自启**

这一步容易做反。`systemctl enable` 之后，只要中途重启一次（装驱动、清灰、跳闸），nftables 和 dnsmasq 就会在「光猫还在拨号」的状态下起来：dnsmasq 抢着发 DHCP，nftables 做着不该做的 NAT，全家直接断网，而且因为断网你没法搜怎么修。

```bash
# 不要现在就做
# systemctl enable pppoe dnsmasq mihomo nftables
```

开机自启放到**切换成功之后**做（第十步最后一条）。在切换之前，这几个服务只存在于磁盘上，不参与任何开机流程。`sysctl --system` 是个例外——`ip_forward=1` 和 `rp_filter=0` 在切桥接前生效也完全无害。

---

### 十、第六步：一次性切桥接

这一步是整个方案里唯一有中断的环节，正常十分钟，出问题回退也十分钟。**挑一个家里人不用网、你手边有手机流量能查资料的时间做。**

**1. 切换前的最后检查**

- [ ] 第九步四条语法校验全过
- [ ] 光猫的宽带账号密码在手
- [ ] 光猫超级管理页能登（常见 `telecomadmin`）
- [ ] **知道桥接后怎么再进光猫管理页**：通常是笔记本直连光猫 LAN 口 + 设静态 IP。不提前想好，出问题就抓瞎
- [ ] 所有软件已装齐（切完可能就没网装东西了）

**2. 按顺序操作**

```text
① 光猫改桥接模式（此时全家断网，属正常）
② 拔光猫网线，从交换机 GE1/0/1 移到 7040 的 I210 网卡
③ systemctl start pppoe
④ ip addr show ppp0          → 确认拿到公网 IP
⑤ systemctl start nftables dnsmasq mihomo
⑥ 终端重连 Wi-Fi，确认拿到 192.168.1.100+
⑦ 逐层验证（下面第 3 点）
⑧ 全部通过后再 systemctl enable pppoe dnsmasq mihomo nftables
```

顺序上把「拔线」放在「改桥接」之后、`start pppoe` 之前，是因为 PPPoE 要在 WAN 口有链路的情况下才能拨号。

**3. 验证（按顺序，前一步不过就别看下一步）**

```bash
ip addr show ppp0                   # ① 有公网 IP
ip route | head -3                  # ② default via ppp0
sysctl net.ipv4.ip_forward          # ③ = 1
nft list table ip nat               # ④ 有 masquerade
ping -c 3 223.5.5.5                 # ⑤ 本机能出网
# 以下在手机/笔记本上做
ping -c 3 192.168.1.10              # ⑥ 内网通
dig +short google.com @192.168.1.10 # ⑦ 返回 198.18.x.x
curl -sI https://www.google.com     # ⑧ 代理通
curl -s ifconfig.me                 # ⑨ 出口 IP 是节点地址
```

**4. 回退**

```bash
systemctl stop pppoe dnsmasq mihomo nftables
```

光猫改回路由模式，网线从 7040 插回交换机 `GE1/0/1`，终端重连一次 Wi-Fi，十分钟恢复。**回退时把四个服务一起停**——只停 `pppoe` 的话，dnsmasq 还在发 DHCP，客户端会拿到一个没有出口的网关。

---

### 十一、性能评估：每个场景够不够

#### 算力与转发

| 场景 | 需求 | 这台机器能给 | 结论 |
| --- | --- | --- | --- |
| 千兆宽带 PPPoE 拨号 + NAT | 940Mbps | i7-6700 单核跑 PPPoE 有余量 | ✅ 够 |
| 全屋透明代理（多线程） | 视订阅带宽 | 几百 Mbps 到接近千兆 | ✅ 够 |
| 单线程代理（单个大文件） | — | 受加密单核性能限制，明显低于多线程 | ⚠️ 单连接会慢一些，正常 |
| 旁路由单臂转发（仅退路模式） | — | 约 470Mbps | ⚠️ 千兆宽带被砍半，这也是不走旁路由的原因 |
| 交换机三层转发 | 线速 | 126Mpps 硬件转发 | ✅ 远超需求 |

#### 存储与媒体

只有一块 1TB M.2 时（暂不买机械盘）：

| 场景 | 需求 | 这台机器能给 | 结论 |
| --- | --- | --- | --- |
| SMB 大文件传输 | 千兆 | NVMe 顺序读写远超网口，网口 118MB/s 是瓶颈 | ✅ 满速 |
| 小文件/照片 | 随机 IO | NVMe 随机性能强，机械盘做不到 | ✅ 比机械盘更好 |
| 可用容量 | — | 1TB 扣掉系统与 swap，约 900GB | ⚠️ 见下方的容量账 |
| 备份 | 第二块盘 | **没有第二块盘** | ❌ 这是暂缓硬盘唯一实质损失 |
| Jellyfin 1080p 直连 | 10–20Mbps | 不占 CPU | ✅ |
| Jellyfin 1080p 转码 | 1–2 路 | VAAPI 硬解硬编，CPU 占用约 30–50% | ✅ |
| Jellyfin 4K H.264 转码 | — | 硬解可，硬编吃力 | ⚠️ 尽量直连 |
| Jellyfin 4K HEVC 10bit | — | 解码部分支持，转码会失败或极慢 | ❌ 必须直连 |
| AV1 片源 | — | 无解码器 | ❌ 完全不行 |
| 投影仪 4K 原盘（无线） | 60–100Mbps | 取决于投影仪：2.4G 不够，5G 够 | ⚠️ 先确认投影仪的 Wi-Fi 规格 |

**900GB 能装多少片**（按平均码率折算）：

| 片源 | 每小时占用 | 900GB 大约能放 |
| --- | --- | --- |
| 1080p 压制（10Mbps） | 4.5GB | 约 200 小时 |
| 1080p 蓝光原盘（30Mbps） | 13.5GB | 约 66 小时，即 33 部两小时的片 |
| 4K remux（80Mbps） | 36GB | 约 25 小时，即 12 部两小时的片 |

**没有第二块盘意味着什么**：`borg` 备份到同一块盘等于没备份——盘坏了两份一起没。暂时可行的替代是：只备份真正不可再生的东西（照片、文档、配置），目标是外置 USB 硬盘或加密云存储；影视片源按「丢了能重下」处理，不备份。加一块盘之后才是正规做法：系统与数据分开，borg 的目标盘独立。**这条不要因为「反正片子能重下」而套用到照片上。**

**SSD 写入寿命**：BT 下载 + 做种全部落在这块盘上。TLC 盘按每天写 20GB 算，5 年约 36TB，远在常见 200–600TBW 之内；QLC 无 DRAM 的便宜盘则要留神，长期做种会掉速。措施是给 qBittorrent 的磁盘缓存设 512MB、限制做种数，等机械盘到位后把下载目录整体迁过去。

#### 内存：8GB 的真实水位

不加内存时，各服务常驻占用（数字是典型量级，随规则集规模和并发数浮动）：

| 服务 | 常驻内存 | 说明 |
| --- | --- | --- |
| Debian 13 最小系统 | 250–400MB | 不含桌面 |
| systemd-networkd / resolved / sshd | 30–50MB | 路由的基础设施 |
| nftables | 0 | 跑在内核里，规则本身只占几 MB 内核内存 |
| pppd | <5MB | — |
| dnsmasq | 5–15MB | 只发 DHCP |
| mihomo | 80–250MB | 取决于 rule-provider 数量和连接数 |
| Samba | 30MB + 每连接 20–30MB | 三四个客户端无压力 |
| Jellyfin（空闲） | 350–700MB | 库越大越多 |
| Jellyfin（转码时 +） | 200–600MB | ffmpeg 缓冲，iGPU 共享系统内存 |
| **合计（空闲）** | **约 1.5–2GB** | 剩 6GB 给 page cache |
| **合计（一路转码 + 下载）** | **约 2.5–3GB** | 仍然安全 |

| 场景 | 8GB（现有） | 24GB（加两条 8GB） |
| --- | --- | --- |
| Debian + 路由 + 代理 | 够（约 1.5GB） | 宽裕 |
| + Samba/NFS + Jellyfin 直连 | 够（约 2GB） | 宽裕 |
| + Jellyfin 转码 + BT 下载 | 够（约 3GB，设好缓存上限） | 宽裕 |
| + 一台 KVM 虚机（2GB） | 紧张，容易触发 OOM | 够 |
| + 两三台虚机做实验 | 不行 | 够 |
| + Immich 之类带机器学习相册 | 不够 | 勉强 |

**结论：跑本方案 8GB 够用，加内存买的是「以后能扩张」，不是「现在能跑」。**

内存不够时的表现容易被误判：内核不会立刻 OOM，而是先大量回收 page cache，**表现为 SMB 读变慢、Jellyfin 卡顿，看起来像磁盘问题**。真到 OOM 时 `journalctl -k | grep -i oom` 会有记录，`smem` 或 `ps aux --sort=-rss | head` 能看出谁在吃。8GB 下建议先做三件事把这层风险摊平：

```bash
# 1. 确保有 swap。装系统时已分 swap 分区的跳过这一段（swapon --show 有输出即已启用）
fallocate -l 4G /swapfile && chmod 600 /swapfile
mkswap /swapfile && swapon /swapfile
echo '/swapfile none swap sw 0 0' >> /etc/fstab
sysctl -w vm.swappiness=10        # 不积极换出，只在真紧张时用

# 2. 给 qBittorrent 设磁盘缓存上限（默认可能吃掉 1GB 以上）
#    设置 → 连接 → 磁盘缓存：512MB

# 3. Jellyfin 限制同时转码数，避免多路 ffmpeg 撑爆内存
#    控制台 → 播放 → 同时转码数：1
```

**路由性能与内存基本无关**：转发走内核网络栈，内存影响的是 conntrack 表上限（默认随内存自动算，8GB 下够家用几千连接）、规则集缓存和 socket 缓冲。千兆 NAT + mihomo 分流在 8GB 上不会因为内存而掉速。

#### 功耗与噪音

| 项目 | 数值 |
| --- | --- |
| 空闲功耗（含 1 块硬盘） | 约 30W |
| 满载（转码 + 多盘） | 80–100W |
| 年电费（0.5 元/度，按 40W 平均） | 约 175 元 |
| 交换机功耗 | 典型 9W，无风扇零噪音 |
| 主机噪音 | 桌面机箱原装风扇，安静房间能听到，不算吵 |

#### 一句话的性能判断

**按「拨号 + 分流 + 共享 + 1080p 硬解」这套用法，机箱里没有短板；真正的限制在外面——投影仪的无线规格，以及只有一块盘带来的容量与备份问题。** CPU 和 NVMe 都有大量富余，交换机严重过剩（24 口只用 7 个，三层功能甚至可能用不上），8GB 内存在这套用法下也不紧。过剩换来的是「以后加设备不用换」，而内存和硬盘是唯一两个「想扩张时才需要补」的部件。

---

### 十二、出问题时的排查顺序

不要从头读配置，按这个顺序往下推，每一步只测一件事：

| 顺序 | 查什么 | 命令 | 正常表现 |
| --- | --- | --- | --- |
| 1 | 网卡是否识别 | `ip -br link` | 两个口都在 |
| 2 | 拨号是否成功 | `ip addr show ppp0` | 有公网 IP |
| 3 | 默认路由 | `ip route \| head -3` | `default dev ppp0` |
| 4 | 转发是否开 | `sysctl net.ipv4.ip_forward` | `= 1` |
| 5 | NAT 是否在 | `nft list table ip nat` | 有 `masquerade` |
| 6 | 内网能否出网 | 终端 `ping 223.5.5.5` | 有回包 |
| 7 | DNS 是否生效 | `dig +short google.com @192.168.1.10` | `198.18.x.x` |
| 8 | 应用层 | `curl -sI https://www.google.com` | 200/301 |

对照症状：

| 症状 | 原因 | 处理 |
| --- | --- | --- |
| 能 ping 通，网页打不开 | `rp_filter` 丢 TUN 回包 | 设 `net.ipv4.conf.all.rp_filter = 0` |
| 首页能开，二级页面卡 | MTU 1492 或 MSS 未钳制 | 两处都补，MSS 规则要在 `accept` 之前 |
| 投影仪连服务器超时 | mihomo 规则没放行内网 | `192.168.0.0/16` 放规则第一条 |
| 投影仪发现不了 Jellyfin | DLNA 没装或用了桥接网络 | 装插件；Docker 用 `--network host` |
| 硬解不生效 | Jellyfin 用户不在 `render` 组 | `usermod -aG render jellyfin` |
| 媒体库是空的 | 服务先于磁盘挂载启动 | 重启 jellyfin，查 `local-fs.target` |
| 重启后没网 | 网卡改名 | 用 `.link` 按 MAC 固定 |
| SMB 提示密码错 | 只建了系统用户 | 补 `smbpasswd -a` |

---

### 十三、如果只想做最简单的

不需要一次做完。**装系统 + 交换机上线 + SMB 共享这三步做完，就已经得到一个能用的家庭 NAS**；Jellyfin 加不加取决于投影仪用不用；切桥接这一步只影响「全屋能不能翻墙、带宽跑不跑满」。

按投入产出排的顺序：

```text
装系统 → 交换机上线 → 共享 → Jellyfin → 配置写完不启用 → 一次性切桥接 → VLAN
  ↑                                                    ↑
最容易见效                                    唯一有中断的一步
```

前四步在光猫拨号的环境下就能全部完成并验证，**切桥接之前的那一步做完，随时可以停下来放着**——不影响任何现有使用。

## 参考资料

- [Debian 13 做主路由的完整配置：逐项解释与验证](2026-10-31-Debian-13-做主路由的完整配置-PPPoE与MTU1492-MSS钳制-nftables-NAT与rp_filter-dnsmasq只发DHCP-mihomo-TUN的fake-ip分流.md)
- [7040 上的服务层配置：Samba、NFS、Jellyfin、mihomo 规则](2026-10-31-7040-上的服务层配置-Samba与NFS共享-Jellyfin用VAAPI硬解并让投影仪直连-mihomo策略组与分流规则及订阅自动更新-开机自启.md)
- [7040 家庭主路由与 NAS 落地清单：加网卡后直接做主路由的阶段划分与回退](2026-10-31-7040-家庭主路由与NAS落地清单-硬件升级-交换机端口地址规划-加I210网卡直接做主路由的阶段划分与回退.md)
- [家用二手企业级交换机怎么选：二层与三层分界、无风扇判定](2026-10-30-家用二手企业级交换机怎么选-二层与三层分界-无风扇判定与H3C-S5130S-28P-EI配置.md)
- [旁路由与软路由的区别：单臂路由为什么带宽减半](../../tech/network/2026-10-30-旁路由与软路由的区别-单臂路由数据流与网关指向和DNS劫持两种实现.md)

## 一句话总结

这份手册的骨架是「软件先装齐、配置先写好、最后一次性切桥接」——加了网卡就直接做主路由，不做旁路由过渡；而性能上真正需要操心的只有内存和投影仪的无线规格，CPU、硬盘、交换机都有富余。
