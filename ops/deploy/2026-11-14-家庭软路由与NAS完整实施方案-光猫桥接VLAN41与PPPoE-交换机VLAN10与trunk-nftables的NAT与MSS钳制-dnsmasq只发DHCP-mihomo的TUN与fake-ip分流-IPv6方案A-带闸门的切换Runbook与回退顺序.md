---
title: 家庭软路由与 NAS 完整实施方案（现行版）：光猫桥接 VLAN 41 与 PPPoE 拨号、交换机 VLAN 10 与 trunk 上联、nftables 的 NAT 与 MSS 钳制、dnsmasq 只发 DHCP、mihomo TUN 与 fake-ip 分流、IPv6 方案 A、带闸门的切换 Runbook 与回退顺序
date: 2026-11-14
category: ops/deploy
tags: [软路由, 家庭网络, 光猫桥接, VLAN41, PPPoE, 中国移动, CMCC, Debian, nftables, dnsmasq, mihomo, TUN, fake-ip, IPv6, H3C, S5130S, VLAN, trunk, NAS, Jellyfin, Samba, NFS, Runbook, 切换, 回退]
status: open
---

## 问题

要把一台 Dell OptiPlex 7040（i7-6700 / 8GB / 1TB NVMe，已装 Debian 13）加一块 Intel I210 网卡后做成全屋主路由，同时兼任 NAS、媒体服务器和下载机；交换机是 H3C S5130S-28P-EI，光猫是中国移动 HGU，接入方式 PPPoE + VLAN 41 + MTU 1492。

需要的不是零散的知识点，而是一份**能照着执行、且出问题时知道停在哪一步**的完整方案：每个阶段做什么、什么必须先于什么、切换当天第几步做什么、什么时候允许 `enable`、失败时按什么顺序退回去。

## 结论

**四句话概括：**

1. **架构**：光猫桥接 → 7040 的 `wan0` 建 VLAN 41 子接口 → `pppd` 拨号得到 `ppp0` → nftables 做 NAT 与 MSS 钳制 → dnsmasq 只发 DHCP → mihomo 在 53 端口做 fake-ip 分并把 `198.18.0.0/16` 收进 `tun0`。交换机只做二层，VLAN 10 承载内网，上联口做成 trunk（PVID 10），现在单 VLAN 也能跑，将来加网段不用动线。
2. **顺序**：软件在旧网络下装齐 → 配置文件全部写好并过语法检查 → 交换机先配好 → 最后一次性动光猫。**凡是能提前一周做的事，都不留到切换日。**
3. **三条不可颠倒的依赖**：装软件必须早于换网段；交换机必须早于全屋接入；验证必须早于 `systemctl enable`。
4. **切换的本质是三个闸门**：预检（还有网时抓错）、抓包确认 VLAN 41（动账号之前先确认 tag）、15 分钟止损点（不通过就退，不在断网状态下无限调试）。

**凭据（PPPoE 账号密码、光猫超级密码）不写进本库**——这是 git 仓库，纯文本进历史就删不干净。落点是密码管理器加一张纸。

## 详细分析

### 一、目标架构与四条设计原则

```
   光纤 ── 光猫（桥接）── LAN1 ── wan0 (I210)
                                        │
                                 ┌──────┴──────┐
                                 │    7040      │  Debian 13
                                 │  pppd        │  PPPoE over VLAN 41
                                 │  nftables    │  NAT + MSS
                                 │  dnsmasq     │  DHCP（port=0，不做 DNS）
                                 │  mihomo      │  DNS 分流 + TUN
                                 └──────┬──────┘
                                        │ lan0（板载）
                                  GE1/0/24（trunk，PVID 10）
                                        │
                                 ┌──────┴──────┐
                                 │  S5130S     │  二层，VLAN 10
                                 └──┬───┬───┬──┘
                             GE1/0/5-8│   │GE1/0/9-19
                                   AP1-4 有线设备
                              （1-4 预留，20-23 堆叠/备用）
```

| 原则 | 含义 |
| --- | --- |
| 不碰现网直到最后一刻 | 配置可以提前写好反复检查，真正的网络变更集中在切换日 |
| 光猫的改动最后做 | 软路由配错了插回旧路由就恢复；光猫改错了要等装维 |
| 每一层单独可验证 | 拨号、NAT、DHCP、DNS、代理各有一条独立命令 |
| 断网窗口必须有止损点 | 15 分钟不通就回退，不在无网状态下无限调试 |

### 二、阶段划分与依赖关系

| 阶段 | 内容 | 耗时 | 影响现网 |
| --- | --- | --- | --- |
| 0 | 前置确认、物料、截图、凭据 | 30 min | 否 |
| 1 | 交换机配置 | 30 min | 否 |
| 2 | Debian 装软件（旧网络下） | 40 min | 否 |
| 3 | 系统层：网络/内核/DNS | 20 min | **是（换网段）** |
| 4 | 拨号：PPPoE over VLAN 41 | 10 min | 否 |
| 5 | 防火墙 nftables | 15 min | 否 |
| 6 | DHCP dnsmasq | 5 min | 否 |
| 7 | 分流 mihomo | 20 min | 否 |
| 8 | IPv6 方案 A | 10 min | 否 |
| 9 | 服务层 Samba/NFS/Jellyfin/下载 | 60 min | 否 |
| 10 | 存储路径与加盘预案 | 10 min | 否 |
| 11 | 光猫与切换（含 Runbook） | 45 min | **是** |
| 12 | 验证 | 30 min | 否 |
| 13 | 回退 | 10 min | 是 |
| 14 | 运维 | — | 否 |

```
阶段 0 ─▶ 1 ─▶ 2 ────────────┐
              │              │
              ▼              │
          3（换网段，会断）   │
              │              │
              ▼              │
        4 5 6 7 8 9 10 ──────┘（全部只写文件、只做语法检查，不启动）
              │
              ▼
        11 切换日（三个闸门）
              │
              ▼
        12 验证 ─▶ 13 回退（备用）─▶ 14 运维
```

**三条不能颠倒的依赖：**

| 顺序 | 反了会怎样 |
| --- | --- |
| 装软件 → 换网段 | 7040 一旦变成 192.168.10.10 就脱离旧网络，`apt` 直接失败 |
| 交换机 → 全屋接入 | 交换机没配好，插上去全屋不通，而你已经在断网状态 |
| 验证 → `enable` | `enable` 后一旦重启，会在「光猫已桥接、服务有缺」状态下开机，无网可查 |

#### 当前进度（2026-11-23）

| 阶段 | 状态 | 证据 / 备注 |
| --- | --- | --- |
| 0 前置 | ✅ | BIOS 1.24.0、UEFI、AHCI；CMOS 电池已换（2026-11-17），断电不再丢设置 |
| 1 交换机 | ✅ | VLAN 10、trunk/PVID、SSH+ACL、管理口落地；上联 GE1/0/24；配置已保存并备份 |
| 2 软件 | ✅ | Debian 13 装于 NVMe（UEFI+GPT）；mihomo / Jellyfin / VAAPI / Samba 齐全 |
| 3 系统层 | ✅ | networkd 接管：LAN `192.168.10.10`，WAN `enp1s0`；NM 已 disable；wan41 残留已清理（2026-11-22） |
| 4 拨号 | ✅ | pppd 绑 `enp1s0`，CGNAT；实测协商 MTU **1480**；开机自动拨号已随重启验证 |
| 5 防火墙 | ✅ | masquerade ppp0、DNS redirect、MSS 钳制、DoT 阻断、LAN ICMP 放行、input/forward 默认 drop |
| 6 DHCP | ✅ | dnsmasq `port=0`；交换机与两台 AP 已做静态租约 |
| 7 分流 | ✅ | 机场订阅 + 机场 DoH；`url-test`；健康 56/58；广告 `REJECT`；国内直连/境外代理实测通过 |
| 8 IPv6 | ⬜ | 方案 A（保持关闭），按设计未启用 |
| 9 服务层 | ✅ | Samba `media` 共享、Jellyfin（VAAPI + zh-CN）；NFS 按需再开 |
| 10 存储 | 🟡 | 908G 根分区承载 `/srv/data`；暂无独立数据盘 |
| 11 切换 | ✅ | 光猫桥接完成；切换后四层故障全部修复；**2026-11-23 重启自愈验证通过** |
| 12 AP | 🟡 | `.131` Redmi AX3000 已切「子 Mesh（有线回程）」；`.154` 在线；两台 SSID 一致性待确认 |
| 其它 | ⚠️ | SSH 仍允许 root+密码且经 frp 暴露；监控与备份未部署 |

### 三、阶段 0：前置确认

#### 物料

| 项 | 状态 |
| --- | --- |
| OptiPlex 7040 MT（i7-6700 / 8GB / 1TB NVMe） | 已有 |
| Intel I210-T1 网卡 | 已有 |
| H3C S5130S-28P-EI | 已有 |
| USB Console 线 | 已有 |
| 网线 ≥ 4 根、排插 | 已有 |
| 光猫（中国移动 HGU） | 已有 |
| 旧路由 ×2（改 AP） | 已有 |

#### 已知网络参数

| 项 | 值 |
| --- | --- |
| 运营商 | 中国移动 |
| 接入方式 | PPPoE |
| **VLAN ID** | **41** |
| PPPoE MTU / MRU | 1492 |
| 光猫管理地址 | `192.168.1.1`（路由模式下） |
| 光猫当前模式 | 路由模式（光猫自己拨号） |

VLAN 41 是从「拨不上再试」的兜底升级为**默认配置**的关键事实：它意味着 WAN 不再是裸网卡，而是 802.1Q 子接口，`pppd` 必须跑在 `wan41` 上。没有这一条，后面所有账号层面的排查都是白费。

#### BIOS 必改

一共四项是硬需求，其余按需：

| 优先级 | 位置 | 改成 | 为什么 |
| --- | --- | --- | --- |
| 必改 | `Power Management → AC Recovery` | **Power On** | 断电恢复自动开机。默认 "Stay Off" 会让一次停电变成全屋等人按电源键 |
| 必改 | `System Configuration → SATA Operation` | **AHCI** | 实机界面只有 `RAID ON / AHCI` 两项（手册里写的是 `Disabled / ATA / RAID ON`——**手册与实机版本不一致，以屏幕实际选项为准**）。选 AHCI，两者同义：都是不经过 Intel RST 的原生模式。RAID ON 下盘会被标成 RAID 控制器，`smartctl` 读不到 |
| 走 M.2 必改 | `General → Boot Sequence → Boot List Option` | **UEFI** | Legacy 没有 NVMe option ROM，NVMe 盘在 Legacy 下进不了启动列表 |
| 走 M.2 必改 | `General → Advanced Boot Options → Enable Legacy Option ROMs` | **取消勾选** | 不关的话固件仍可能走传统引导路径，NVMe 认不出 |
| 建议 | `Security → Secure Boot` | **Disabled** | Debian 官方镜像能过 Secure Boot，但以后加第三方内核模块（DKMS）会被卡；家庭服务器没必要开 |
| 保持默认 | `POST Behavior → Fastboot` | **Thorough**（手册默认值） | Minimal 会跳过部分 USB/PCIe 初始化，装系统时容易出现「U 盘认不到」的假故障。默认已经是 Thorough，不用改，只需确认 |
| 保持默认 | `Power Management → Deep Sleep Control` | **Disabled**（手册默认值） | 深度睡眠会在断电时切断部分供电，让加装的 I210 网卡偶发不初始化。默认已是 Disabled，不用改 |
| 按需 | `Virtualization → Virtualization / VT for Direct I/O` | **Enabled** | 以后跑虚拟机需要；纯容器不用 |
| 按需 | `Security → Admin Password` | 自己定 | 防别人乱改，**设了必须记牢**，丢了只能靠 Dell 的主板密码重置流程 |

**操作顺序**（一次开机办完，顺序不能反）：

1. 先开显示器/投影仪并切到 PC 模式，再接 HDMI，然后给机器通电。
2. 连按 **F12** → `BIOS Flash Update` → 刷 `OptiPlex_7040_1.24.0.exe`（刷完自动重启，设置可能被重置）。
3. 再连按 **F2** 进 System Setup，按上表逐项改。
4. 确认 M.2 盘被识别：**不在 `Drives` 里看**（那里只有 SATA-0~3），要在 `System Information → PCI Information` 里看有没有 `SLOT5_M.2` 及其设备名——**看到盘才继续装系统**。
5. 保存退出：Dell 一般是 `Exit → Save Changes` 或直接 **F10**。
6. 装完系统后再进一次 F2，把启动顺序里 NVMe 调到第一位。

**两个快捷键分清**：`F2` 是完整的 System Setup（改设置），`F12` 是一次性启动菜单（选启动盘、刷 BIOS）。

**切 UEFI 之后现有系统起不来**（当前是 Legacy/MBR 装的），所以第 3 步和第 5 步之间必须已经做好备份、并且准备好重装——别在还没备份的时候切。

**验证是否真的生效**：

```bash
cat /sys/class/dmi/id/bios_version          # 应为 1.24.0
[ -d /sys/firmware/efi ] && echo UEFI       # 输出 UEFI
lspci -nn | grep -i raid                    # 应查不到；改为 AHCI 后是普通 SATA controller
lsblk -o NAME,TRAN,MODEL                    # 走 M.2 时应为 nvme0n1
```

**对照官方手册的核对结果（OptiPlex 7040 用户手册中文版，52 页，2026-11-16 逐条核对）**：

| 设置 | 手册原文 | 结论 |
| --- | --- | --- |
| `AC Recovery` | 选项 `Power Off / Power On / Last Power State`，默认 Power Off | 改 Power On |
| `SATA Operation` | 手册写 `Disabled / ATA / RAID ON`；**实机 1.2.8 界面显示 `AHCI / RAID ON`** | 选 **AHCI**（以屏幕为准，手册措辞过时） |
| `Boot Sequence` | 选项 `Legacy / UEFI` | 选 UEFI |
| `Advanced Boot Options` | `Enable Legacy Option ROMs`，默认**启用** | 取消勾选 |
| `Secure Boot Enable` | `Disable / Enable` | 选 Disable |
| `Fast Boot` | `Minimal / Thorough / Auto`，默认 **Thorough** | 不用改 |
| `Deep Sleep Control` | 默认 **Disabled** | 不用改 |
| `Virtualization / VT for Direct I/O` | 默认**禁用** | 按需开 |

**M.2 槽的定位**：手册的连接器清单写 `M.2 插槽 3 连接器`，规格表写 `SSD M.2 22x80 插槽 3`。Socket 3 是 M key、PCIe x4 的插座，SN570 物理对得上；但手册**没有明写这条槽是 PCIe 还是 SATA**，同代 Dell 商务机出货时的 M.2 选项是 PCIe NVMe。

**BIOS 里在哪里看它**：`System Information → PCI Information` 会列出 `SLOT1~SLOT4` 和 `SLOT5_M.2`；`Drives` 那一页只有 `SATA-0~3`，**M.2 盘不会出现在 Drives 里**。所以判据是 PCI Information 里能否看到 SLOT5_M.2 及设备名。

#### CMOS 电池：BIOS 设置每次断电就丢（2026-11-17 确认）

**症状**：BIOS 里改好的 UEFI / AHCI / AC Recovery，一拔电源就恢复默认；再开机 NVMe 盘「消失」，必须重新进 BIOS 把启动模式改回 UEFI 才能进系统。

**判据**：`dmesg | grep rtc_cmos` 显示开机时从 RTC 读到的时间是 `2022-07-14`，而不是当前时间 —— 说明主板纽扣电池已无法维持 RTC 走时；同一块电池也负责在断电时保住 CMOS 里的 BIOS 设置。系统时间看起来正常，是因为开机后 NTP 立刻校正，掩盖了 RTC 失效。

**处置**：更换主板上的 **CR2032 纽扣电池**（几块钱），换完进 BIOS 重设时间与那几项设置。验证方法：改完设置后**拔掉电源线等 1 分钟**再插回，能正常进入 UEFI 系统且设置还在，才算修好。

**换电池之前**：只要机器一直插着电（哪怕软关机），设置都能保住；一旦拔插头或停电，全部回到默认 —— 包括 `AC Recovery`，也就是**停电后不会自动开机**。把它当全屋网关之前必须解决这一点。

**更换步骤（OptiPlex 7040 MT）**：

1. 先拍照记下 BIOS 四项：Boot List Option=UEFI、SATA Operation=AHCI、AC Recovery=Power On、Secure Boot=Disabled
2. 正常关机 → **拔电源线** → 按住电源键 5 秒放电
3. 打开侧板（机箱后部释放卡扣），平放；主板边缘找到 **CR2032** 纽扣电池座
4. 用指甲或塑料拨片把电池座旁的金属卡扣向外压，电池会自己弹起
5. 装入新 CR2032，**印字面（+）朝上**，按到卡扣复位
6. 装回侧板，插电开机；出现 "Time-of-day not set" 时按 **F2**
7. 重设日期时间与上面四项设置，`Save Changes and Exit`
8. 验证：正常进系统后，**拔电源等 1 分钟再插回**，设置仍在、能直接启动，即成功

老电池可用万用表量：静置电压低于 **2.6 V** 就该换；新电池约 3.2 V。

判断依据、NVMe 在 Legacy 下为什么不认、换完电池怎么验证，见[独立笔记](../../tech/linux/2026-11-17-BIOS设置断电就丢与NVMe认不到-CMOS电池和Legacy与UEFI启动链.md)。

#### 没有可用的显示器时怎么进 BIOS

BIOS 阶段操作系统还没起来，**远程桌面、Spacedesk、TeamViewer 这类软件投屏一律无效** —— 它们依赖系统里的驱动和网络栈。唯一的路是把机器的视频输出物理接到另一块屏上。

| 方案 | 成本 | 适用 |
| --- | --- | --- |
| 投影仪 / 电视 HDMI 直连 | 0（已有设备） | 临时改设置，最快 |
| **USB HDMI 采集卡** + 笔记本 | ¥40–80 | 通用，笔记本当显示器用 |
| NanoKVM / JetKVM / PiKVM | ¥100–400 | 长期无头运维，能远程看 BIOS 还能模拟键鼠 |

采集卡的实际接法：

```
PC HDMI out → 采集卡 HDMI IN → 采集卡 USB → 笔记本
```

笔记本端不需要装驱动（选 UVC 免驱款）：Linux 上 `ffplay /dev/video0`，Windows 用 OBS 或系统「相机」，macOS 用 QuickTime「新建影片录制」。延迟 100–200 ms，操作 BIOS 完全够用。

几个注意点：

- **必须是 UVC 免驱**型号，带私有驱动的便宜货在部分系统上认不出来。
- 采集卡要给 PC 一个 EDID，否则有些机器会认为没接显示器而不输出 —— 这也是采集卡通常比「HDMI 一分二」可靠的原因。
- BIOS 无 HDCP，不会黑屏；但如果以后要采集播放器的画面，HDCP 会让部分内容变黑。
- 采集只解决「看」，**键盘鼠标还得接在 PC 上** —— 笔记本不能透过采集卡控制 BIOS。要连键鼠一起远程，得上 KVM 那一档。

若用投影仪：接 HDMI 后把画面模式切成「PC / 点对点 / Just Scan」，否则 1024×768 的 BIOS 界面会被过扫描裁掉边角，菜单最右一列正好看不见。

#### 凭据存放

| 凭据 | 落点 |
| --- | --- |
| PPPoE 账号密码 | 密码管理器 + 纸上 |
| 光猫超级账号密码 | 密码管理器 + 纸上 |
| 交换机管理密码 | 密码管理器 |

纸上是给「改坏了没有网、只能查纸」的那一刻准备的。

#### 改光猫前的截图清单

```
□ 光猫 WAN 连接列表整页（连接名、模式、VLAN、绑定端口、802.1p）
□ 「上网」那条连接的详情页
□ 设备信息页：光猫型号、软件版本、WAN 口 MAC
□ 纸上：光猫现在什么模式、旧路由接哪个口、哪个 LAN 口给用户
```

恢复的时候是**照着截图一格一格填回去**，不是凭记忆改回去。

#### 命名约定

| 设备 | 名字 | 设置位置 |
| --- | --- | --- |
| 7040（主路由 + NAS） | `gyc01` | `hostnamectl set-hostname gyc01`（注意同步 `/etc/hosts` 的 `127.0.1.1` 行，否则 sudo 报 `unable to resolve host`） |
| H3C 交换机 | `GYC-SW` | `sysname GYC-SW`（已生效） |
| 旧路由 ×2（改 AP） | `gyc-ap1` / `gyc-ap2` | 路由器 Web 管理页 |

大小写不影响功能，按实机习惯定：交换机大写、其余小写，各自统一即可。主机名硬规则只有三条：不用下划线、≤15 字符（Samba 的 NetBIOS 兼容）、避开 `localhost` 等默认名。

想让内网设备用 `gyc01.lan` 访问到 7040，要手动在 mihomo 的 DNS 里加映射（`dnsmasq` 的 DNS 已关，`port=0`；mihomo 的上游都是公网 DoH，查不到 `.lan`）：

```yaml
hosts:
  "gyc01.lan": 192.168.10.10
```

#### 系统盘现状：NVMe 挂在 USB 桥后面（2026-11-15 实测）

系统盘是 WD Blue SN570 1TB（固件 `234100WD`），走 USB 3.0 桥接（`/dev/sda`，UAS 模式，链路 5000M），根文件系统 `/dev/sda1`（909G ext4）就在这块盘上；机器自带的 M.2 插槽空着。

这不只是「数据盘在 USB 上」的问题 —— **一次 USB 链路抖动就是整个系统盘掉线**。同一天实测到连续两次复位：

| 时间 | 现象 |
| --- | --- |
| 01:14:29 | 多条 `Write(10)` 触发 `uas_eh_abort_handler`，写请求超时被内核中止 |
| 01:14:57 | `usb 2-3: reset SuperSpeed USB device` + `uas_eh_device_reset_handler success` |
| 01:15:59 | 再次复位；紧随其后 `systemd-journald` 被 watchdog 杀掉（`status=6/ABRT`），journal 文件被判为 unclean 并重建 |

文件系统本身没坏（未触发 `errors=remount-ro`，`dd` 直写 352 MB/s 正常），但**日志服务被 I/O 卡死拖崩**已经说明了这条链路在压力下的表现。

温度同样越界：

| 指标 | 值 |
| --- | --- |
| 空载复合温度 | 72 °C |
| 盘自身 warning / critical 阈值 | 80 °C / 85 °C |
| WD 官方工作温度上限 | 70 °C |
| 累计高于 warning 阈值 | 2532 分钟 |
| 累计高于 critical 阈值 | 5776 分钟 |
| 寿命消耗 / 可用备用块 | 4% / 100% |
| 非正常掉电次数 | 932 |
| 通电时间 | 1806 小时 |

5776 分钟 ≈ 96 小时在 85 °C 以上，占通电时间的 5% 以上，且是历史累积；但**当前空载 72 °C** 说明散热条件没有变好。NVMe 长时间高温的主要代价不是立刻坏，而是掉速和寿命折损 —— 写放大在高写入场景（下载、转码缓存、日志）下会放大。

**处置优先级**：

1. **把盘挪到主板 M.2 插槽**。一次拆装同时消掉三件事：USB 复位、高 20 °C 以上的工作温度、USB 桥这个单点故障。但**这块主板的 M.2 现在插上不认，不是盘坏，是 BIOS 三项设置都没到位**，见下节。
2. 暂时挪不了，就换带独立供电和散热片的硬盘盒，并确认仍然跑 UAS（BOT 模式吞吐腰斩，写超时更容易触发）。
3. 无论哪种，SMART 告警先接通 —— 默认配置里没有 MTA，`-m root` 的邮件等于丢进黑洞，把温度阈值事件写进 journal 才有意义：

   ```bash
   # /etc/smartd.conf
   /dev/sda -d sntjmicron -a -W 0,75,82 -m root
   ```

   `-W DIFF,INFO,CRIT` 只在跨过阈值时记一条，不会刷屏。`-d sntjmicron` 不能省：这个 USB 桥不认标准 NVMe 透传，不指定就会出现 `Unknown USB bridge [0x0000:0x0000]`。

#### 为什么 SN570 插 M.2 认不到

槽位没问题，三项平台条件一项都没满足：

| 项 | 实测值 | 要求 |
| --- | --- | --- |
| M.2 槽型 | `dmidecode -t 9` 列出 `M.2 Socket 3`，`Current Usage: Available` | —— 槽存在且是 PCIe x4，SN570（M key / PCIe 3.0 x4）物理匹配 |
| BIOS 版本 | **1.2.8，2016-01-26**（出厂原版，从未升级） | 更新到 Dell 支持页上的最新版 |
| SATA Operation | **RAID On**（`00:17.0 RAID bus controller [8086:2822]`） | AHCI（实机界面选项；手册里写作 ATA，两者同义） |
| 启动模式 | **Legacy/MBR**（无 `/sys/firmware/efi`，只装 `grub-pc`，分区表 `msdos`，无 ESP） | UEFI |

三条里最容易被忽略的是启动模式：**NVMe 没有 Legacy option ROM**，Legacy 模式下的启动设备列表里根本不会出现 NVMe 盘，所以哪怕盘能被系统枚举，也会表现为「BIOS 里看不到、装系统时找不到盘」。BIOS 1.2.8 这种 2016 年初的版本连 NVMe 兼容性修复都还没有，叠加 RAID On，认不到是预期结果。

**两条路**：

| | 路线 A：继续用这块 NVMe | 路线 B：换 SATA 盘 |
| --- | --- | --- |
| 操作 | 升级 BIOS（F12 → BIOS Flash Update，U 盘放 Dell 的 .exe）→ SATA Operation 改 AHCI → Boot Mode 改 UEFI → 重装 Debian | 2.5" SATA SSD 装进内置盘位，BIOS 基本不用动 |
| 代价 | **现有系统是 Legacy 装的，切 UEFI 后起不来，必须重装**（安装时让程序自己建 ESP） | 占一个 SATA 口、性能略低（SATA 550 MB/s 对路由/NAS 够用） |
| 风险 | BIOS 升级中途断电会变砖；改 AHCI 前如果有 RST 阵列会读不出 | 几乎没有，Legacy 直接引导 |

先跑起来选 B，追求性能和少一个机械件选 A。两条路都不影响后面的阶段 —— 网络配置全在 `/etc/systemd/network`、`/etc/nftables.conf` 里，和盘怎么接无关。

切到 AHCI 顺带解决一个隐患：RAID On 模式下 `smartctl` 读不到 SATA 盘的 SMART，将来加机械盘存媒体时会瞎。

#### 为什么走 M.2 要重装系统（严格说：要对齐启动链）

不是「必须重装」，是**两套启动链对不上**：

```
Legacy/BIOS：  BIOS → 读磁盘第一个扇区（MBR 里的引导代码）→ GRUB → 内核
UEFI：        固件 → 读 GPT 分区表 → 找 ESP 分区里的 .efi 文件 → GRUB → 内核
```

现在的系统是 Legacy 装的：`msdos` 分区表、只装 `grub-pc`（引导代码写在 MBR）、没有 ESP。UEFI 固件**根本不看 MBR 那个扇区**，它只去 ESP 里找 `.efi` 文件——找不到，就等于没有可启动的东西。

而「从 NVMe 启动」在这块板上只有 UEFI 一条路：NVMe 要出现在 Legacy BIOS 的启动设备列表里需要 option ROM，7040 这代主板没有给 NVMe 配。所以 **M.2 ⇔ UEFI 在这块板上是一对**，想把系统放上去就得把系统变成 UEFI 形态。

三条对齐路径：

| | 做法 | 代价 |
| --- | --- | --- |
| **A. 重装（默认推荐）** | 安装器自动建 GPT + ESP + `grub-efi` | 半小时；配置文件就那几个，都已在文档里 |
| B. 原地转换 | Live USB 里 `gdisk` 把 MBR 转 GPT、腾出 ESP、`grub-install --target=x86_64-efi` | 不用重装，但每一步出错的下场都是重装，净收益不高 |
| C. 两段式引导 | `/boot` 留在一块能 Legacy 启动的小盘（如 16G SATA SSD），根分区放 NVMe；GRUB 从 MBR 起，再由自带的 `nvme` 模块去 NVMe 读内核 | 完全不碰 UEFI，甚至不用刷 BIOS；代价是永远多挂一块小盘 |

默认推荐重装还有一个原因：现在这套「一整块 992G 根分区」的布局本来就不是长期形态 —— 迟早要给媒体和下载数据分独立分区或独立盘，反正要动盘，装的时候一起规划比原地缝补划算。

#### 过渡期：根分区还在 USB 上时怎么用

这块盘可以继续撑到阶段 3 之前，前提是把三件事守住：

1. **它还不能是主路由**。现在光猫和老路由仍在拨号，7040 挂了家里照样有网 —— 这是唯一的兜底。阶段 3 把它切成网关的那一刻起，这张 USB 盘的任何一次复位就是全屋断网，所以**切换前解决盘，或者切换时人在机器旁边**。
2. **重写入不要落在根分区**。qBittorrent 的下载目录、Jellyfin 媒体库、转码临时目录、Docker 数据目录，全部放独立 SATA 盘。复位是写请求超时触发的，让根分区保持安静，等于把触发条件拿掉。
3. **压平写突发**。持续大块写入最容易触发 UAS 超时，把脏页刷盘改得平缓一点：

   ```bash
   # /etc/fstab：noatime + commit=60（最多丢 60 秒数据，路由场景可接受）
   UUID=<根分区UUID> / ext4 defaults,noatime,commit=60,errors=remount-ro 0 1

   # /etc/sysctl.d/60-usb-root.conf：降低单次回写突发
   vm.dirty_background_bytes = 33554432   # 32 MB 开始后台回写
   vm.dirty_bytes = 134217728             # 128 MB 硬上限
   ```

   这两个 sysctl 只影响脏页阈值，不改变数据安全性，重启后用 `sysctl vm.dirty_bytes` 确认生效。

出问题时认准这几个信号：`dmesg | grep -c "reset SuperSpeed"` 持续增长、`systemd-journald` 报 `watchdog` 被杀、根分区变成只读（`findmnt / -o OPTIONS` 里出现 `ro`）。**出现「启动时 fsck 不过或挂载失败」就该停用了**，那已经不是卡顿而是起不来。

#### 重装完成与新系统初始化（2026-11-17 实机）

Debian 13（13.7.0）已在 SN570（`/dev/nvme0n1`，UEFI + GPT + ESP）上装好：只装 `SSH server` + `standard system utilities`，GRUB 走 ESP，网络 `enp0s31f6` DHCP 拿 `192.168.30.x`。**USB 桥时代的过渡配置（fstab 调优、dirty bytes、`-d sntjmicron`）全部作废**——盘直连后 `smartctl` 不需要 `-d` 参数。

装完第一件事是 apt 源。安装器写入的是单行老格式 `/etc/apt/sources.list`，指向安装时选的镜像；统一换成 deb822 官方源（`contrib non-free` 必须带上，VAAPI 驱动在 non-free）：

```conf
# /etc/apt/sources.list.d/debian.sources
Types: deb
URIs: http://deb.debian.org/debian
Suites: trixie trixie-updates
Components: main contrib non-free non-free-firmware
Signed-By: /usr/share/keyrings/debian-archive-keyring.gpg

Types: deb
URIs: http://deb.debian.org/debian-security
Suites: trixie-security
Components: main contrib non-free non-free-firmware
Signed-By: /usr/share/keyrings/debian-archive-keyring.gpg
```

旧的 `/etc/apt/sources.list` 改名存档，避免两套源混用；`apt update` 后 `apt policy` 应同时看到 `trixie-security` 和 `trixie-updates`。

**sudo 的坑**：安装时设了 root 密码的话，安装器**不会**把普通用户加进 sudo 组（只有 root 密码留空时才默认给 sudo）。所以第一次 `sudo` 会报 `not in the sudoers file`。处理：

```bash
su -
apt install sudo
usermod -aG sudo <用户名>
# 重新登录后生效；用 id <用户名> 确认 sudo 组在列
```

这一步之后frp 还没恢复，机器只能本地操作或局域网 SSH；frpc 装回并验证之前，别离开机器。

**重启验证与瘦身（2026-11-17）**：首次重启后 `frpc`、`smartmontools`、`ssh` 全部自动恢复，说明 enable 链路正确。随后按「服务器而不是桌面」调整：

| 动作 | 命令 | 效果 |
| --- | --- | --- |
| 开机进命令行 | `systemctl set-default multi-user.target` | 不再启动图形界面 |
| 关掉 KDE 自启 | `systemctl disable --now sddm` | 内存 793 → 525 MiB。**不删包、不 mask**：图形界面按需 `systemctl start sddm` 拉起 |
| 睡眠策略 | **保持默认**（曾 mask 过睡眠目标，2026-11-17 已恢复） | Debian 的 `IdleAction` 默认就是 `ignore`，无图形界面、无笔记本合盖，本来就不会自己休眠；mask 只会让手动 `systemctl suspend` 也失效 |

`mask` 比 `disable` 更彻底：`disable` 只是去掉开机链接，别的 unit 依赖它时仍会被拉起；`mask` 用 `/dev/null` 占位，任何启动请求都会失败——**连手动 `start` 也会失败**。所以 sddm 用 `disable`，保留「偶尔手动起一次图形界面」的能力。判断标准是：默认值已经满足需求时就不改（睡眠、avahi 都属于这类），改动只留下副作用。KDE 全家桶（54 个包）和 avahi（mDNS，5353）都保留。

**桌面服务清理（2026-11-17）**：KDE 带进来的打印、调制解调器、双显卡、Wi-Fi、电源策略五类服务全部 `disable --now`，不影响 KDE 本身（需要图形时仍可 `start sddm`）：

```bash
systemctl disable --now cups cups-browsed cups.socket ModemManager \
                         switcheroo-control power-profiles-daemon wpa_supplicant
```

`power-profiles-daemon` 关掉后 CPU 调频固定走 `powersave`（空闲进 C8，包功耗 1 W）。`avahi` **保持默认配置**：曾限定了 `allow-interfaces=enp0s31f6`，后来判断「6 MB 内存、空载不占 CPU、局域网即插即用确实有用」而恢复默认——它的启动目标是 `multi-user.target`，不开图形界面也会自启，这一点和桌面服务不同。真要收紧，一条 `allow-interfaces=` 就能限到 LAN 口。

安装 `nfs-kernel-server` 时会顺带启用 `rpcbind`、`nfs-blkmap`、`nfs-client.target` 并在 **111 端口**监听，而 NFS 要到阶段 9 才用——先关掉，启用 NFS 时一起开：

```bash
systemctl disable --now rpcbind.socket rpcbind.service nfs-blkmap nfs-client.target
```

`udisks2`、`upower`、`rtkit`、`accounts-daemon`、`fwupd` 保留——占内存很少，且偶尔拉起图形界面时需要。

**apt 源实际用国内镜像（2026-11-17）**：官方 `deb.debian.org`（Fastly，146.75.46.132）在这条线路**连不通**——`ping` 超时、`curl` 无响应，而 `mirrors.ustc.edu.cn` 与 `mirrors.tuna.tsinghua.edu.cn` 都返回 200。所以源已改为 USTC，官方配置留档在 `/etc/apt/sources.list.d/debian.sources.official`，线路恢复后可换回。判断方法：`curl -sI http://deb.debian.org/debian/dists/trixie/Release` 有响应才说明通。

**fail2ban 在 frp 后面的盲区**：`frpc` 是以 `127.0.0.1` 连本机 22 端口的，sshd 看到的来源全是 127.0.0.1——**fail2ban 的 sshd jail 因此看不到真实攻击者 IP**，只有直连 LAN 的 SSH 才有意义。必须加 `ignoreip = 127.0.0.1/8 ::1`，否则它可能把 127.0.0.1 封掉，等于把所有人都锁在门外（包括 frp）。想让 fail2ban 在公网侧生效，需要 frp 的 PROXY protocol v2 + 一个能识别该协议的 SSH 前置（OpenSSH 本身不支持），成本高于收益；更直接的做法是改成纯密钥登录。

`snmpd` 已装，默认只监听 `127.0.0.1:161`；接 LibreNMS 时再改 `agentAddress` 与 community/SNMPv3。

**图形化管理层（2026-11-17）**：装了 `cockpit` + `cockpit-storaged` + `cockpit-packagekit`，监听 `9090`（HTTPS，自签证书），用 gyc 账号登录；mihomo 的控制器让到 `9091`，避免撞端口。mihomo 面板用 metacubexd（`v1.274.6` 的 `compressed-dist.tgz` 解到 `/etc/mihomo/ui`，配置里 `external-ui: ui`），浏览器打开 `:9091/ui/`。

| 地址 | 用途 |
| --- | --- |
| `https://<LAN IP>:9090` | Cockpit：服务、日志、存储/SMART、终端、软件更新 |
| `http://<LAN IP>:9091/ui/` | mihomo 面板：节点、连接、规则命中 |
| `http://<LAN IP>:8096` | Jellyfin（启用后） |
| `http://<LAN IP>:8080` | qBittorrent（启用后） |

Cockpit 是 **root 级 Web 控制台**，只该在内网可达；阶段 5 的 nftables 规则里只放行 `lan` 接口，且**不要经 frp 暴露**。

**开销实测（2026-11-17）**：Cockpit 是 socket 激活的，**没人访问时 0 进程、0 CPU**，只有 systemd 占着 9090；打开登录页才拉起 `cockpit-tls` + `cockpit-ws` 共 **12 MB**，登录后完整会话约 30–50 MB，磁盘 8.5 MB。属于「按需启动」而不是常驻服务。

**mihomo 单元的启动顺序陷阱**：`ExecStartPost` 里 `ip route replace 198.18.0.0/16 dev tun0` 会在 TUN 设备创建前执行，导致 `Cannot find device "tun0"`、单元直接失败。要在前面加一个等待循环：

```ini
ExecStartPost=/bin/sh -c 'for i in $(seq 1 50); do ip link show tun0 >/dev/null 2>&1 && exit 0; sleep 0.2; done; exit 1'
ExecStartPost=/sbin/ip route replace 198.18.0.0/16 dev tun0
```

**补充工具（2026-11-17）**：`vnstat`（按接口统计月流量，已 enable，路由角色下看 `pn0s31f6`/`ppp0` 很有用）、`nvme-cli`（`nvme smart-log` 查 NVMe）、`conntrack`（查 NAT 会话表，排错用）、`tmux`（SSH 断开后会话不丢）、`ncdu`（磁盘占用）、`lm-sensors`（`sensors` 读 Package/核心温度与阈值）。

**软件更新（2026-11-17）**：全量 `upgrade` 后剩 96 个包，内核安全更新 6.12.107 → 6.12.117 需 `dist-upgrade` 才会装（`upgrade` 会把它 hold 住，因为要新增包）。已装新内核但**未重启**，运行中的仍是 6.12.107。装了 `unattended-upgrades`（只自动打 security，默认不自动重启）和 `iotop/iftop/mtr-tiny/iperf3/pppoe` 等诊断工具。

`mihomo` v1.19.34 已装到 `/usr/local/bin/mihomo`，`/etc/mihomo` 空目录，尚无 unit。Jellyfin / samba / nfs / dnsmasq / qbittorrent 均 `disabled`，端口上只剩 22（SSH）、5353（avahi，桌面带进来的 mDNS）——`rpcbind` 的 111 随后也关掉了。**空载温度 37–41 °C**，与 USB 桥时代的 72 °C 形成对照。

**新系统磁盘布局（GPT）**：

| 分区 | 大小 | 文件系统 | 挂载 |
| --- | --- | --- | --- |
| `nvme0n1p1` | 976 MB | vfat（ESP） | `/boot/efi` |
| `nvme0n1p2` | 922.7 GB | ext4 | `/` |
| `nvme0n1p3` | 7.9 GB | swap | —— |

**frpc（新系统手工恢复）**：二进制 `/opt/frp/bin/frpc`，配置 `/opt/frp/etc/frpc.toml`（TOML 格式，frp 0.71.0，`transport.tls.enable = true`），单元 `frpc.service` 指向该路径，开机自启。映射：`host3-ssh: tcp 127.0.0.1:22 → 远端口 7224`。token 只存在该文件与 `frps` 侧，**不进仓库**。

**未决的安全项**：frpc 把 SSH 暴露到公网，而 `sshd_config` 里是 `PermitRootLogin yes` + `PasswordAuthentication yes`，root 密码为短数字串，且未装 `fail2ban`。改成「密钥登录 + `prohibit-password`」需要先确认日常使用的笔记本已有公钥，否则会把自己锁在外面。

#### 功耗与电费估算

i7-6700 + 无独显 + 单 NVMe 的 7040 MT，空载时 CPU 包功耗实测只有 **1–2 W**（RAPL 采样 10 秒），CPU 已进入 C8 深度睡眠状态，整机热量主要来自主板和电源转换损耗。

| 场景 | 整机功耗（估算） | 每天电量 | 每月电费（¥0.55/度） |
| --- | --- | --- | --- |
| 纯空载（无流量、无转码） | 18–22 W | 0.45–0.53 度 | ¥7–9 |
| 典型家用（路由 + 偶尔 NAS 读写） | 25–30 W | 0.6–0.72 度 | ¥10–12 |
| 1080p 硬解转码时 | 30–35 W | —— | —— |
| 4K HEVC 软件转码（HD530 解不了 Main10） | 70–85 W | —— | —— |
| 装系统 / 编译等满载 | 85–95 W | —— | —— |

一年按典型场景算约 **180–220 度电，¥100–120**。作为对照：专用 OpenWrt 路由 5–8 W、NUC 类小主机 10–15 W，7040 多花的是「一台能转码的 x86 主机」的价钱。

几个会改变数字的因素：

- **加 3.5" 机械盘**：每块 +5–8 W（持续转）；配 Jellyfin 媒体库后建议让它空闲休眠（`hdparm -S`）。
- **开一次 KDE**：+10–20 W。
- **睡眠已被 mask**（路由必须常开），所以不存在「夜里自己降功耗」这一说，上表就是全天平均值。

要精确数字，串一个**计量插座**（约 ¥30）看一周读数最实在；RAPL 只覆盖 CPU 封装，测不到主板、内存、盘和电源损耗。

### 四、阶段 1：交换机

> **状态：实机已完成（2026-11-14），端口规划更新（2026-11-18）。** 配置按本节落地并验证：Console + SSH 双通道登录通过，`display vlan 10` 28 口全在，trunk/PVID 正确，管理迁到 `Vlan-interface10`。2026-11-18 调整：上联迁到 **GE1/0/24**、GE1/0/20–23 预留堆叠/备用、GE1/0/5–8 四个 AP 口、全部端口补了 `description`，配置已 `save force` 并备份。2026-11-21 清理：删除了升级残留的旧固件 `r6328`（boot + system，共约 56 MB），闪存可用空间从 126 MB 增至 180 MB；当前启动镜像仍是 `r6368`，配置未受影响（322 行，`display boot-loader` 正常）。过程中踩了五个实机差异（密码组合规则、交互问句吞行、两处版本差异、Console 缺 `terminal` 服务锁死走 BootWare Ctrl+P 解锁），见「实机踩过的坑」表。

#### 接线

| 线 | A 端 | B 端 | 说明 |
| --- | --- | --- | --- |
| 1 | 光猫 **LAN1**（千兆口） | 7040 **I210**（`enp1s0`，MAC `a0:36:9f:2f:09:59`，装在 **SLOT2** x16 槽，网口在扩展卡挡板上） | 桥接后唯一的上网路径，**不经过交换机** |
| 2 | 7040 **板载网口**（`enp0s31f6`，MAC `18:66:da:0c:8c:b2`，主板 I/O 区 USB 口旁） | 交换机 **GE1/0/24**（trunk，PVID 10） | 内网主链路 |
| 3 | 交换机 **GE1/0/5～8** | AP1～AP4 的 **LAN 口**（不是 WAN 口） | AP 关 DHCP、改管理地址；四个口都预留 |
| 4 | 交换机 **GE1/0/9～19** | 有线设备 | 即插即用，拿 192.168.10.100–200 |
| 预留 | **GE1/0/1～4** | 空 | 前 4 口预留 |
| 预留 | **GE1/0/20～23** | 空 | 预留给将来堆叠（IRF）心跳 / 备用上联 / 管理接入 |
| 备用 | SFP 25–28 | 空 | 将来堆叠用光纤上联，需光模块 |
| 调试 | USB 转串口线 | 交换机 **Console 口** | 出事时的最后一条路 |

**交换机端口描述总表**（`display current-configuration interface ...` 可查）：

| 端口 | 描述 | 用途 |
| --- | --- | --- |
| GE1/0/1–4 | `reserved` | 预留 |
| GE1/0/5 | `to-AP1` | AP1 |
| GE1/0/6 | `to-AP2` | AP2 |
| GE1/0/7 | `to-AP3` | AP3（预留） |
| GE1/0/8 | `to-AP4` | AP4（预留） |
| GE1/0/9–19 | `to-access` | 有线设备 |
| GE1/0/20–23 | `reserved-irf-or-backup` | 堆叠/备用/管理 |
| GE1/0/24 | `to-7040-lan` | 上联 7040 |
| GE1/0/25–28 | `sfp-spare` | 光纤口备用 |

#### 旧路由改 AP：小米路由器（两台）

小米固件有两条路，先看「常用设置 → 上网设置 → 工作模式」里有没有 **有线中继 / AP 模式**：

| | 路径 A：有线中继（推荐） | 路径 B：手动 AP |
| --- | --- | --- |
| 前提 | 固件支持 | 所有型号 |
| 接线 | **WAN 口**上联 | **LAN 口**上联，WAN 空着 |
| DHCP | 自动关闭 | 手动关闭 |
| 管理地址 | 由 7040 的 DHCP 分配，会变 | 固定 `192.168.10.3 / .4` |
| 操作 | 选模式 → 重启 → 插 WAN 口 | 改 LAN IP → 关 DHCP → 重启 → 插 LAN 口 |

**路径 B 的顺序不能反**：先改 LAN IP（`.3`/`.4`）和关 DHCP，再接线；反过来会两台 DHCP 同时在线，设备随机拿错网关。

两台 AP 的配合：

| 项 | AP1 | AP2 |
| --- | --- | --- |
| SSID / 密码 | 相同 | 相同 |
| 2.4G 信道 | 1 | 11 |
| 5G 信道 | 36 | 149 |
| 管理地址 | `192.168.10.3` | `192.168.10.4` |

**用不了小米 Mesh**：Mesh 需要一台小米设备做主路由，而主路由是 7040（Debian），所以只能做成「同名同密码的独立 AP」，切换时可能断 1–3 秒。如果路由器支持 802.11r/k/v，打开能改善。

管理地址分配：`.2` 交换机、`.3/.4` AP、`.10` 7040、`.50` 笔记本调试、`.100–200` DHCP 池。

**两个网口怎么认**：`ip -br link` 看 MAC；或者插上网线后看哪个口变成 `LOWER_UP`。别凭位置猜——接反了 `wan41` 会建在板载口上，PPPoE 永远拨不上。

**为什么光猫必须直连 7040**：VLAN 41 的 tag 是二层信息，交换机 access 口会把 tag 剥掉，PPPoE 必然失败；而 trunk 口又会把光猫的流量混进内网。所以光猫到 7040 是一根直连线，中间不串任何设备。

#### 备选拓扑：单臂路由（已评估，不采用）

光猫也可以先接交换机、再由一根线上联 7040（router-on-a-stick）。技术可行，靠 VLAN 区分：

- 交换机新建 `vlan 41`；光猫口做成 `trunk`、只放行 VLAN 41；上联 7040 的口 `port trunk permit vlan 10 41`
- 7040 在 `enp0s31f6` 上同时配 LAN 地址和 `VLAN=wan41`，`wan41` 依附板载口而不是 I210
- 代价：WAN 与 LAN 共享一条 1G 链路；交换机多两个 trunk 口和一份 VLAN 配置；拨号失败时多一层怀疑对象
- 收益：少拉一根线，I210 空出来

**为什么不选**：光猫和 7040 之间能直接拉线，双网口方案少一层、带宽独享、配置已验证。只有在「光猫在弱电箱、7040 在别处、中间只有一根线」时才值得换成单臂路由。

#### 备选拓扑二：光猫保持路由，7040 做二级路由（不桥接）

如果光猫改不了或不想改，这套方案也能跑，只是多一层 NAT：

```
光猫（拨号 + NAT） → 7040 WAN 从光猫 DHCP 拿 192.168.1.x
                          └→ 7040 LAN 192.168.10.10，自己再 NAT 一层
```

相对桥接方案要改三处：

| 文件 | 改动 |
| --- | --- |
| `20-wan.network` | `DHCP=yes`，删掉 `VLAN=wan41`，`10/30-wan41` 两个文件可删 |
| `pppoe.service` | 不启用（光猫已经拨号） |
| `/etc/nftables.conf` | `oifname "ppp0" masquerade` → `oifname "enp1s0" masquerade` |

`dnsmasq`、`mihomo`、`40-lan.network` 完全不用改——全屋代理和 NAS 照常工作。

**代价**：双层 NAT。端口映射要配两层；BT/部分游戏的连接性变差；7040 拿不到公网 IP。
**收益**：完全不动光猫，插线即用，随时拔线回退，没有 TR-069 把桥接改回去的风险。

**三层交换机也解决不了这件事**：`Vlan-interface` 是三层接口，只能处理 IP 帧；PPPoE 是以太网帧（EtherType 0x8863/0x8864），交换机只能按 VLAN 转发、不能终结，所以 PPPoE 客户端仍然只能由 7040 承担。三层能力真正能用上的场景是「内网多个 VLAN 互访」，那是另一个层面的优化。

#### 这台实机的起步状态

实机到手（Comware V7）时基本是出厂配置：28 个口全在 VLAN 1、只有一个三层接口 `Vlan-interface1`、管理地址 `192.168.66.88` 是**从光猫 DHCP 拿的**（`dis cu` 里的 `dhcp client identifier` 就是痕迹）、SSH 没开（admin 只有 http/https 服务）、STP 和 LLDP 全局已开。所以要做的不是从零写，是三件事：LAN 从 VLAN 1 搬进 VLAN 10、管理和密码收紧到 SSH、给已开的 STP 补边缘口和保护。IRF、RADIUS 那一大片默认项对单机无意义，不动。

**贴配置的过程中连接必然断**：`port access vlan 10` 批量执行到 PC 所在端口的那一刻，VLAN 1 失去全部成员端口、`Vlan-interface1` down、PC 的 DHCP 同时消失。所以先给 PC 设静态 `192.168.10.50/24`（网关留空；避开 `.100–.200` 的 DHCP 池），贴完用 `ssh admin@192.168.10.2` 重连。**运行中的改动断连不丢**——配置在内存里，接续贴完、最后 `save force` 即可；只有断连期间重启才会回出厂。Console 在这台上是 `line aux 0`；粘贴时 `#` 开头的行会报 `Unrecognized command`，直接无视。

#### 配置

```text
system-view
sysname GYC-SW

# ── 时间 ──────────────────────────────────────────────
clock timezone Beijing add 08:00:00
ntp-service enable
ntp-service unicast-server 203.107.6.88

# ── 只留必要服务 ──────────────────────────────────────
undo telnet server enable
undo ip http enable
ip https enable

# ── VLAN ──────────────────────────────────────────────
vlan 10
 description LAN
 quit
vlan 20
 description IOT_GUEST
 quit

# ── 管理地址 ──────────────────────────────────────────
interface Vlan-interface10
 ip address 192.168.10.2 24
 quit
undo interface Vlan-interface1
ip route-static 0.0.0.0 0 192.168.10.10

# ── 管理访问限制 ──────────────────────────────────────
acl basic 2000
 rule 0 permit source 192.168.10.0 0.0.0.255
 rule 100 deny
 quit

local-user admin class manage
 password simple <交换机强密码>
 # terminal 必须有——Console/AUX 登录走的是 terminal 服务，漏了它 Console 直接锁死
 # （实机踩过：scheme 认证下 AAA 先查服务名单再看密码，名单外密码对也拒）
 service-type terminal ssh https
 authorization-attribute user-role network-admin
 quit

ssh server enable
ssh server acl 2000
ip https acl 2000

# 这台的 Console 在 aux 0（`dis cu` 里可见），不是 con 0
line aux 0
 authentication-mode scheme
 idle-timeout 10 0
 quit
# 实机（Release 6368）不认 line 视图下的 `acl 2000 inbound`——访问控制
# 由 `ssh server acl 2000` / `ip https acl 2000` 在服务层完成，line 层不再重复
line vty 0 63
 authentication-mode scheme
 protocol inbound ssh
 user-role network-admin
 idle-timeout 10 0
 quit

# ── 端口：先批量，再改例外 ────────────────────────────
interface range GigabitEthernet 1/0/1 to GigabitEthernet 1/0/19
 port link-type access
 port access vlan 10
 stp edged-port
 broadcast-suppression pps 1024
 multicast-suppression pps 1024
 unicast-suppression pps 1024
 undo shutdown
 quit

interface range GigabitEthernet 1/0/25 to GigabitEthernet 1/0/28
 port link-type access
 port access vlan 10
 stp edged-port
 broadcast-suppression pps 1024
 multicast-suppression pps 1024
 unicast-suppression pps 1024
 undo shutdown
 quit

# AP 是桥设备，不能当边缘口
interface range GigabitEthernet 1/0/5 to GigabitEthernet 1/0/8
 description to-AP
 undo stp edged-port
 quit

# 上联口：trunk + PVID 10
# ── 端口描述（每类口都标清楚，一年后看配置就知道哪根线是干什么的）──
interface range GigabitEthernet 1/0/1 to GigabitEthernet 1/0/4
 description reserved
 quit
interface range GigabitEthernet 1/0/9 to GigabitEthernet 1/0/19
 description to-access
 quit
interface range GigabitEthernet 1/0/25 to GigabitEthernet 1/0/28
 description sfp-spare
 quit

# 20-23 预留：现在按 access VLAN 10 待命，将来做 IRF 时先 shutdown 再加入 irf-port
interface range GigabitEthernet 1/0/20 to GigabitEthernet 1/0/23
 description reserved-irf-or-backup
 quit

interface GigabitEthernet1/0/24
 description to-7040-lan
 port link-type trunk
 port trunk pvid vlan 10
 port trunk permit vlan 10
 undo port trunk permit vlan 1
 undo stp edged-port
 quit

# ── STP ───────────────────────────────────────────────
stp bpdu-protection
# 实机（Release 6368）确认不支持 error-down auto-recovery——命令根都不存在，`?` 探过。
# BPDU 保护关口后的恢复方式：到该端口下手动 undo shutdown

# ── 日志与发现 ────────────────────────────────────────
info-center enable
info-center loghost 192.168.10.10
info-center loghost source Vlan-interface10
lldp global enable

save force
```

#### 为什么上联做成 trunk 而不是 access

7040 的 `lan0` 发的是不带 tag 的普通以太网帧，trunk 口的 PVID 决定这些帧落进哪个 VLAN——设成 10 就落进 VLAN 10，**Debian 侧一行配置都不用改**。将来要加 VLAN 20，只需 `port trunk permit vlan 20` 加 7040 上的 `lan0.20` 子接口，不用再拉线、不用再来一次 Console。做成 access 的话，加第一个新 VLAN 时那一刻网络会断一下。

#### Console 接入与自动化（2026-11-17）

交换机 Console 线接在 7040 的 USB 口上，**必须用 FTDI/CH340 芯片的线**：先试的山寨 PL2303 在 Linux 下报 `pl2303_set_control_lines - failed: -71 (EPROTO)`，设备能枚举但一个字节都发不出去；换成 FT232R 后 9600-8-N-1 立刻出现 `Login:`。

```bash
# 手动接入
picocom -b 9600 /dev/ttyUSB0
# 自动化（登录 + 执行一条命令，输出去回显）
/root/router/sw.py cmd "display vlan 10"
```

`sw.py` 会自动处理 `Login:`/`Password:`，适合通过 SSH 远程下发配置。**配置备份**：`/root/router/switch-config-backup-20261117.txt`（`display current-configuration` 全文，300 行；含密码哈希，只留本机、不进仓库）。

#### 实机踩过的坑

| 坑 | 后果 | 规避 |
| --- | --- | --- |
| 先改 GE1/0/24 再批量 | 上联变 access，全屋断 | 严格「先批量（1-19）、后例外」 |
| 忘 `save force` | 重启回出厂 | 每次改完都存 |
| AP 口设 edged + 开 BPDU 保护 | 端口 error-down，灯亮不通 | AP 口和上联口 `undo stp edged-port` |
| 漏 `ssh server enable` | SSH 起不来，只能 Console | 改完必跑 `display ssh server status` 复核——这是实机真踩过的一条 |
| 密码太简单被拒 | `password simple` 报 Invalid composition，**密码仍是旧的** | 至少两种字符类型（字母+数字、加大小写或符号）；被拒后那行没生效，要重新进 local-user 再设 |
| 系统视图里敲 `system-view` | `Unrecognized command` | 提示符 `[H3C]` = 系统视图，`<H3C>` = 用户视图；`system-view` 只在用户视图有效 |
| Console 改 scheme 但账号没开 `terminal` 服务 | Console 登录 `AAA authentication failed`，直接锁死（实机踩过） | `local-user` 里加 `service-type terminal`；事发后先走 SSH（admin 有 ssh 服务）进去补，SSH 不通走 BootWare 的 **Ctrl+P（Change authentication for console login）**——这台的菜单没有独立的「跳过登录认证」数字选项，7（跳过配置启动）和 5（恢复出厂）都会伤配置；Ctrl+P 只把 Console 认证降为 none，重启进去后要**把 `authentication-mode scheme` 补回**再 save。`password-recovery enable` 开着才可用 |

第三条的原理：`stp bpdu-protection` 只对 `edged-port` 生效，而 AP 是桥设备、确实会发 BPDU。把 AP 口当边缘口，AP 一上电端口立刻被 shutdown，现象是「网线灯亮、AP 也启动完成、但所有设备连不上」。

#### 验证

```
display vlan 10          # 1–28 全在
display port trunk       # GE1/0/24 只放行 VLAN 10
display ip interface brief  # 只有 Vlan-interface10
display ssh server status   # Stelnet 为 enable
display local-user          # admin 的 service-type 含 ssh，密码是新设的
display stp brief        # 上联口和 AP 口不是 edged
save force
```

### 五、阶段 2：Debian 软件安装（旧网络下）

#### 系统前提

Debian 13 最小安装、无桌面、已开 SSH。**不要装 NetworkManager，不要装 systemd-resolved**：

```bash
systemctl disable --now NetworkManager systemd-resolved 2>/dev/null
```

两个网络栈并存会互相覆盖路由表，症状是「重启后有时能上网有时不能」，极难查。

#### 时区与时间

```bash
timedatectl set-timezone Asia/Shanghai
systemctl enable --now systemd-timesyncd
timedatectl status
```

#### 基础包

```bash
apt update
apt install -y ppp pppoe nftables dnsmasq curl vim htop iotop iftop \
               tcpdump mtr-tiny ethtool iperf3 bind9-dnsutils \
               rsyslog smartmontools
```

#### mihomo

不在 Debian 源里，用官方静态二进制：

```bash
ver=$(curl -fsSL https://api.github.com/repos/MetaCubeX/mihomo/releases/latest \
      | grep -oE '"tag_name": "v[^"]+"' | cut -d'"' -f4)
curl -fsSL -O "https://github.com/MetaCubeX/mihomo/releases/download/${ver}/mihomo-linux-amd64-${ver}.gz"
gunzip -f "mihomo-linux-amd64-${ver}.gz"
install -m755 "mihomo-linux-amd64-${ver}" /usr/local/bin/mihomo
mkdir -p /etc/mihomo
mihomo -v
```

资产名有两套：`mihomo-linux-amd64` 和 `mihomo-linux-amd64-compatible`。后者是给不支持 AVX2 的老 CPU 的（Nehalem～Ivy Bridge），代价是吞吐略低。i7-6700 是 Skylake，用普通版。

#### 服务层

```bash
apt install -y samba nfs-kernel-server qbittorrent-nox
```

Jellyfin 走官方源：

```bash
apt install -y curl gnupg
curl -fsSL https://repo.jellyfin.org/install-debuntu.sh | bash
```

装完立刻停掉 —— 它还等着建库和配权限：

```bash
systemctl disable --now jellyfin
```

VAAPI 驱动在 `non-free` 组件里。Debian 13 的源可能是 deb822 格式（`/etc/apt/sources.list.d/debian.sources`），也可能是从旧系统带过来的老格式（`/etc/apt/sources.list`），**两个都要先确认再改**：

```bash
grep -h "Components" /etc/apt/sources.list.d/debian.sources 2>/dev/null
grep -E "^deb " /etc/apt/sources.list 2>/dev/null
# deb822 应为：Components: main contrib non-free non-free-firmware
# 老格式应为：deb ... trixie main contrib non-free non-free-firmware
# 老格式补齐（三条线一起改）：
sed -i 's/ main non-free-firmware$/ main contrib non-free non-free-firmware/' /etc/apt/sources.list
apt update
apt install -y intel-media-va-driver-non-free vainfo libva-drm2
vainfo --display drm --device /dev/dri/renderD128
```

#### 阶段 2 完成状态（2026-11-15 实机）

软件全部就位，**所有新装的服务都是 `disabled` + `inactive`**，等各自的阶段再开 —— 这一步只往磁盘上放东西，不动网络、不占端口：

| 组件 | 版本 | 状态 |
| --- | --- | --- |
| `ppp` / `pppoe` | 2.5.2 / 4.0 | 包已装，链路未配 |
| `nftables` | 1.1.3 | 包已装，服务 inactive（还没有规则集） |
| `dnsmasq` | 2.91 | disabled / inactive |
| `samba` | 4.22.11 | disabled / inactive（`smbd`、`nmbd` 都是；`winbind` 也一并停掉，不加入域用不到） |
| `nfs-kernel-server` | 2.8.3 | disabled / inactive（`rpcbind` 会随即启动，NFS 需要它，保留） |
| `qbittorrent-nox` | 5.1.0 | 模板单元 `qbittorrent-nox@.service`，未实例化 |
| `jellyfin` | 12.4 | disabled / inactive，媒体库与权限待配置 |
| `mihomo` | v1.19.34 | `/usr/local/bin/mihomo` + 空目录 `/etc/mihomo`，无单元文件 |
| VAAPI | iHD 25.2.3 | `/dev/dri/renderD128` 可用，HEVC 硬编实测通过 |
| 工具链 | curl vim htop iotop iftop tcpdump mtr-tiny ethtool iperf3 bind9-dnsutils rsyslog smartmontools | 已装 |

`smartmontools` 是唯一设为 enabled 的新服务（磁盘温度要持续盯着），单元名是 `smartmontools.service`，`smartd.service` 只是它的别名 —— `systemctl enable smartd` 报 "Unit does not exist" 时用前者。

**体检结果**（`dpkg --audit` 空、`apt-get check` 通过、无 failed 单元、22 个二进制逐个冒烟通过）：

- **监听端口只有 22 和 111**（SSH + rpcbind），外加 `rpc.statd` 的临时端口。`8096`、`445`、`53` 都没人监听 —— 服务确实没起来。
- **`samba-ad-dc.service` 是 enabled 但不启动**，因为它的 `ExecCondition=/usr/share/samba/is-configured samba` 在未做 AD 域配置时不满足。这是 samba 包的正常行为，不用去 disable。
- **NetworkManager 装着但没启用**（桌面组件带进来的），当前网络由 `systemd-networkd` 管；`/etc/network/interfaces` 里只有 `lo`，ifupdown 不会碰网卡。**这三者同时存在就是「谁在配网」的隐患**，重启后要确认 networkd 仍是唯一管理者（`networkctl status`、`ip route`）。
- 系统装过桌面（`xfce4` 元包在，`lightdm` disabled），开机不会进图形界面，但多占一份磁盘。想清掉可以 `apt purge` 桌面组，属于可选项，不影响路由功能。
- `pkg` 侧无半配置状态、无 hold、无待升级包；时间同步正常（`Asia/Shanghai`，`synchronized: yes`）；DNS 解析正常（静态 `resolv.conf` 指向 `192.168.30.1` + `223.5.5.5`）。

**重启后的持久性还没验证**（要人在机器跟前才敢重启）。阶段 3 改网络之前必须把这一步补上，否则网络一改就分不清是网络配置的问题还是包没装对。

#### 记录接口名

```bash
ip -br link
ethtool -i <接口名> | grep driver
```

| 角色 | 驱动 |
| --- | --- |
| WAN | `igb`（I210） |
| LAN | `e1000e`（板载 I219-LM） |

**不改名。** Debian 的接口名按 PCI 位置生成，不换插槽就永远不变。下文一律用 `wan0` / `lan0` 作占位，在阶段 3 末尾一次性替换。

### 六、阶段 3：系统层

> **状态（2026-11-17）：配置已预置，全部未启用。** 实机接口名：WAN = `enp1s0`（I210，`igb`），LAN = `enp0s31f6`（板载 I219，`e1000e`）。已写入并有校验结果：`10-wan41.netdev`、`20-wan.network`、`30-wan41.network`、`40-lan.network`（networkd 未启用）、`/etc/sysctl.d/90-router.conf`、`/etc/nftables.conf`（`nft -c` 通过）、`/etc/dnsmasq.d/10-lan.conf`（`dnsmasq --test` 通过）、`/etc/ppp/peers/pppoe-wan` + chap/pap secrets（凭据为占位）、`pppoe.service`、`/etc/mihomo/config.yaml`（`mihomo -t` 通过，已下载 GeoIP/GeoSite）、`mihomo.service`。当前网络仍由 NetworkManager 管理（KDE 带进来的），切换窗口里要先 `disable --now NetworkManager` 再启用 networkd——两套栈并存会互相覆盖路由表。

> **2026-11-22 实测修正：这台光猫不需要 7040 再套 VLAN。** 光猫的「VLAN 模式 = 改写(tag)」是它在**WAN 侧（朝 OLT）自己打 VLAN 41**，LAN 侧给路由器的是普通以太网帧。实测：`pppoe-discovery -I enp1s0` 有 PADO，`-I wan41` 无应答；pppd 绑 `wan41` 时日志一直是 `Timeout waiting for PADO`，改成 `enp1s0` 后立刻拨通。
>
> 所以本机最终配置是 **pppd 直接跑在 `enp1s0`**。对应的三个 VLAN 文件已于 2026-11-22 清理：`10-wan41.netdev` 和 `30-wan41.network` 删除，`20-wan.network` 里的 `VLAN=wan41` 去掉，残留的 `wan41` 接口用 `ip link del wan41` 删除。现在 `/etc/systemd/network/` 只剩 `20-wan.network` 和 `40-lan.network`。
>
> **什么时候才需要 VLAN 子接口**：光猫把 VLAN 41 以 **tagged 帧透传**到 LAN 口（「VLAN 模式 = 透传 / transparent」）时，路由器才必须建 `wan41` 并在上面拨号。判断方法就是上面那两条 `pppoe-discovery`：哪个接口有 PADO，pppd 就绑哪个。


#### WAN：物理口 + VLAN 41 子接口

> **本机已删除以下三个 VLAN 文件（2026-11-22）**——光猫「改写(tag)」自己打 VLAN 41，7040 直接在不带 tag 的 `enp1s0` 上拨号。下面的片段保留作参考：只有当光猫把 VLAN 41 以 tagged 帧透传到 LAN 口时，才需要重建它们（并把 pppd 绑到 `wan41`）。

```ini
# /etc/systemd/network/10-wan41.netdev
[NetDev]
Name=wan41
Kind=vlan

[VLAN]
Id=41
```

```ini
# /etc/systemd/network/20-wan.network
[Match]
Name=wan0

[Network]
DHCP=no
LinkLocalAddressing=no
IPv6AcceptRA=no
VLAN=wan41
```

```ini
# /etc/systemd/network/30-wan41.network
[Match]
Name=wan41

[Network]
DHCP=no
LinkLocalAddressing=no
IPv6AcceptRA=no
```

**第三个文件不能省**：`.netdev` 只负责创建，`networkd` 要有匹配它的 `.network` 才会把接口 up 起来。缺了它，`ip link` 里看得到 `wan41` 但状态是 DOWN，`pppd` 一启动就报接口未就绪。

#### LAN

```ini
# /etc/systemd/network/40-lan.network
[Match]
Name=lan0

[Network]
Address=192.168.10.10/24
LinkLocalAddressing=no
IPv6AcceptRA=no
```

#### 内核参数

```ini
# /etc/sysctl.d/90-router.conf
net.ipv4.ip_forward = 1
net.ipv4.conf.all.rp_filter = 0
net.ipv4.conf.default.rp_filter = 0
net.ipv4.tcp_mtu_probing = 1
net.ipv6.conf.all.forwarding = 0
net.ipv6.conf.default.forwarding = 0
```

**用 `default` 而不是逐接口写**：`conf/default/*` 是内核新建接口时的模板，`ppp0`、`tun0` 都在运行期才出现，自动继承，配置和接口名彻底解耦。

**`rp_filter` 两行都必须为 0**：生效规则是取 `all` 与具体接口的较大值，只写 `all` 不够。不关的后果是 TUN 回包被静默丢弃——`ping` 通、网页打不开。这是自建 TUN 路由器最容易踩的坑之一。

#### 宿主机 DNS

```conf
# /etc/resolv.conf
nameserver 223.5.5.5
nameserver 119.29.29.29
```

**不能指 127.0.0.1**：本机 53 端口归 mihomo，它重启时宿主机自己也解析不了域名，`apt` 会一起卡住。宿主机走直连 DNS，内网设备走 mihomo，两条路分开。

#### 替换占位名并启用

```bash
WAN_IF=enp3s0     # ← 实测值
LAN_IF=enp2s0     # ← 实测值

sed -i "s/\bwan0\b/$WAN_IF/g" \
       /etc/ppp/peers/pppoe-wan \
       /etc/systemd/network/20-wan.network

sed -i "s/\blan0\b/$LAN_IF/g" \
       /etc/systemd/network/40-lan.network \
       /etc/nftables.conf \
       /etc/dnsmasq.d/10-lan.conf

systemctl enable --now systemd-networkd
systemctl restart systemd-networkd
sysctl --system
```

**这一步之后 7040 换到 192.168.10.10，会脱离旧网络**，所以必须等阶段 2 全部装完再做。

验证：

```bash
ip -br addr                        # enp0s31f6 应有 192.168.10.10/24
ip -br link | grep enp1s0          # WAN 物理口应为 UP / LOWER_UP
```

### 七、阶段 4：拨号

#### 账号

```bash
# /etc/ppp/chap-secrets 与 /etc/ppp/pap-secrets 各写一份
"<宽带账号>" * "<宽带密码>" *
chmod 600 /etc/ppp/chap-secrets /etc/ppp/pap-secrets
```

默认权限是 644，同机任何用户都能读到明文宽带密码，`chmod 600` 不是形式主义。

#### peers 文件

```bash
# /etc/ppp/peers/pppoe-wan
plugin rp-pppoe.so
enp1s0
name "<宽带账号>"
noauth
persist
maxfail 0
holdoff 10
mtu 1492
mru 1492
defaultroute
replacedefaultroute
noipdefault
+ipv6
```

| 参数 | 作用 |
| --- | --- |
| `plugin` + `enp1s0` | PPPoE 跑在不带 tag 的物理口上——本机光猫自己打 VLAN 41 tag（见阶段 3 的实测修正）；若光猫是 tagged 透传，这里要写 `wan41` |
| `persist` `maxfail 0` | 断线无限重拨 |
| `mtu/mru 1492` | PPPoE 头 8 字节，1500 − 8 |
| `replacedefaultroute` | 拨通后默认路由指向 `ppp0` |
| `+ipv6` | 协商 IPv6CP，为阶段 8 准备 |

`rp-pppoe` 插件本身不打 VLAN tag。光猫「改写(tag)」模式下，tag 由光猫在 WAN 侧加，7040 直接绑物理口；只有光猫把 tagged 帧透传到 LAN 口时，才需要内核 VLAN 设备垫一层 `wan41`，并把这里的 `enp1s0` 换成 `wan41`。

#### systemd 单元

```ini
# /etc/systemd/system/pppoe.service
[Unit]
Description=PPPoE WAN (pppd on enp1s0)
After=network-pre.target systemd-networkd.service
Wants=network-online.target
Before=mihomo.service nftables.service

[Service]
Type=simple
ExecStart=/usr/sbin/pppd call pppoe-wan nodetach
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
```

`nodetach` 让 pppd 留在前台，systemd 才管得住它。

**不 enable、不 start。** 光猫还在路由模式，现在启动必然失败。

### 八、阶段 5：防火墙

```nft
#!/usr/sbin/nft -f
flush ruleset

table inet nat {
    # 把所有内网 DNS 查询强行拽到本机，设备自己写死 8.8.8.8 也跑不掉
    chain prerouting {
        type nat hook prerouting priority dstnat; policy accept;
        iifname "lan0" udp dport 53 redirect to :53
        iifname "lan0" tcp dport 53 redirect to :53
    }

    chain postrouting {
        type nat hook postrouting priority srcnat; policy accept;
        oifname "ppp0" masquerade
    }
}

table inet filter {
    chain input {
        type filter hook input priority filter; policy drop;

        ct state established,related accept
        iifname "lo" accept

        icmp type { echo-request, destination-unreachable, time-exceeded } accept
        icmpv6 type { echo-request, destination-unreachable, packet-too-big } accept

        iifname "lan0" udp dport 67 accept
        iifname "lan0" udp dport 53 accept
        iifname "lan0" tcp dport 53 accept
        iifname "lan0" tcp dport 22 accept
        iifname "lan0" tcp dport { 111, 445, 2049 } accept
        iifname "lan0" udp dport { 111, 2049 } accept
        iifname "lan0" tcp dport 8096 accept
        iifname "lan0" udp dport 1900 accept
        iifname "lan0" tcp dport 8080 accept
        iifname "lan0" tcp dport { 9090, 9091 } accept   # 9090=Cockpit, 9091=mihomo
        iifname "lan0" udp dport 514 accept
        iifname "lan0" icmp type echo-request accept

        iifname "ppp0" ct state new drop
    }

    chain forward {
        type filter hook forward priority filter; policy drop;

        # 必须第一条：命中即终止
        tcp flags syn tcp option maxseg size set rt mtu

        # 显式拒绝 DoT，让设备快速回落到明文 53（不写这条是静默丢包，设备会卡到超时）
        iifname "lan0" tcp dport 853 reject with tcp reset

        ct state established,related accept
        iifname "lan0" oifname { "tun0", "ppp0" } accept
        iifname "ppp0" ct state new drop
    }
}
```

#### 四个关键决定

**DNS 要在 `prerouting` 里重定向，不能在 mihomo 里等。** `redirect to :53` 把内网发往任意地址的 53 端口查询改写到本机，写死 `8.8.8.8` 的设备也会被拽回 mihomo 的 fake-ip。这条不能省——`tun.dns-hijack` 只对进了 TUN 的流量生效，而普通 DNS 包根本不会进 TUN（见阶段 7 的覆盖范围一节）。

**NAT 挂在 `postrouting`。** mihomo 是本机进程，它发出的流量走 **output** 路径，不进 forward 链。写在 forward 里，结果是「内网设备能出去、mihomo 自己代理的流量出不去」。`postrouting` 是 forward 和 output 的公共出口，一条规则覆盖两种。

**MSS 钳制必须是 forward 链第一条。** 防火墙命中即终止，写在 `accept` 后面就永远轮不到。这是 PPPoE 1492 环境下「网页能开、图片加载一半」的根因。

**input 默认 drop。** `ppp0` 是公网侧，没显式放行的端口一律不暴露。

#### 校验

```bash
nft -c -f /etc/nftables.conf
```

### 九、阶段 6：DHCP

```conf
# /etc/dnsmasq.d/10-lan.conf
port=0
interface=lan0
bind-dynamic
except-interface=wan0
dhcp-range=192.168.10.100,192.168.10.200,255.255.255.0,12h
dhcp-option=option:router,192.168.10.10
dhcp-option=option:dns-server,192.168.10.10
dhcp-option=option:domain-name,lan
dhcp-authoritative
log-dhcp
```

**`port=0` 是最关键的四个字符。** 53 端口归 mihomo 的 fake-ip；两个程序抢同一端口，后启动的那个直接失败，失败方式是「DNS 没响应」，很容易被误判成网络问题。

分工一句话：**dnsmasq 只知道「你是谁、网关是谁、DNS 是谁」；mihomo 才知道「这个名字对应哪个地址」。**

`dhcp-option=option:dns-server,192.168.10.10` 是分流生效的前提——客户端如果自己配了 8.8.8.8 或用了 DoH，就绕过了 fake-ip。

```bash
dnsmasq --test
```

### 十、阶段 7：mihomo

```yaml
# /etc/mihomo/config.yaml
mixed-port: 7890
allow-lan: true
bind-address: "*"
mode: rule
log-level: info
external-controller: 0.0.0.0:9091
external-ui: ui            # metacubexd 解到 /etc/mihomo/ui，浏览器访问 :9091/ui/
secret: "<面板密码>"

# 让内网设备能用 gyc01.lan 访问本机（见阶段 0 命名约定）
hosts:
  "gyc01.lan": 192.168.10.10

# 刻意关闭：让国外域名只能用 IPv4，从而必须走代理
ipv6: false

dns:
  enable: true
  listen: 0.0.0.0:53
  enhanced-mode: fake-ip
  fake-ip-range: 198.18.0.0/16
  fake-ip-filter:
    - "*.lan"
    - "*.local"
    - "+.msftconnecttest.com"
    - "+.msftncsi.com"
  default-nameserver:
    - 223.5.5.5
    - 119.29.29.29
  nameserver:
    - https://doh.pub/dns-query
    - https://dns.alidns.com/dns-query
  proxy-server-nameserver:
    - 223.5.5.5
  nameserver-policy:
    "geosite:cn":
      - https://doh.pub/dns-query

tun:
  enable: true
  stack: system
  device: tun0
  auto-route: false
  auto-detect-interface: true
  dns-hijack:
    - "any:53"
  mtu: 1500

proxies: []
proxy-groups:
  - name: PROXY
    type: select
    proxies:
      - DIRECT

rules:
  - DOMAIN-SUFFIX,lan,DIRECT
  - IP-CIDR,192.168.10.0/24,DIRECT,no-resolve
  - GEOSITE,cn,DIRECT
  - GEOIP,CN,DIRECT
  - MATCH,PROXY
```

#### 三个必须理解的设置

| 设置 | 为什么 |
| --- | --- |
| `auto-route: false` + 手动 `198.18.0.0/16` 路由 | 只让 fake-ip 网段进 TUN，不接管整张路由表，避免环路。代价：绕过 DNS 直接用 IP 的连接不走代理 |
| `ipv6: false` | 不返回 AAAA，国外域名只能用 v4，必须走代理。开着会让 v6 绕过规则，等于规则失效 |
| `proxy-server-nameserver` | 节点域名必须直连解析，否则「解析代理地址」这一步本身被代理，形成死循环 |

#### 服务单元

```ini
# /etc/systemd/system/mihomo.service
[Unit]
Description=mihomo
After=pppoe.service network-online.target
Wants=network-online.target
Before=dnsmasq.service

[Service]
Type=simple
ExecStart=/usr/local/bin/mihomo -d /etc/mihomo
ExecStartPost=/bin/sh -c 'for i in $(seq 1 50); do ip link show tun0 >/dev/null 2>&1 && exit 0; sleep 0.2; done; exit 1'
ExecStartPost=/sbin/ip route replace 198.18.0.0/16 dev tun0
ExecStopPost=-/sbin/ip route del 198.18.0.0/16 dev tun0
Restart=always
RestartSec=5
LimitNOFILE=1000000

[Install]
WantedBy=multi-user.target
```

`LimitNOFILE` 必须放开，默认 1024 会触发 `too many open files`，表现是「用一会儿就断，重启又好」。

```bash
mihomo -t -d /etc/mihomo
```

#### 全量 TUN 会把管理通道自己代理死

`auto-route: false` 只把 `198.18.0.0/16` 指进 TUN，**frpc 连的是 frp 服务器的真实 IP，根本不进 TUN**，所以远程管理通道不受影响。

如果哪天改成 `auto-route: true`（全量接管），frpc 的出站连接也会被 TUN 接住；一旦代理规则把它路由到某个节点，而节点本身又依赖这条连接，就会形成「代理把自己代理死」的环路——表现为**隧道永远连不上，而这台机器只有 frp 一条远程入口**。

真要做全量 TUN，必须先在规则最前面给 frp 服务器 IP 加直连：

```yaml
rules:
  - IP-CIDR,154.37.213.158/32,DIRECT,no-resolve
  - IP-CIDR,192.168.10.0/24,DIRECT,no-resolve
  - ...
```

并且保留一条不经过这台机器的后路（LAN SSH / Console）。

#### 全屋设备覆盖范围：谁会被代理、谁会漏

一句话：**只有「域名解析成了 fake-ip」的流量才会进 TUN**，其余全走直连。所以「全屋能翻墙」不是拓扑决定的，是 DNS 决定的。

数据流走一遍：

```
客户端 ──DHCP──> 网关 192.168.10.10、DNS 192.168.10.10
   │
   ├─ 查 google.com ──> mihomo 返回 198.18.x.x
   │                      └─> 主路由表里 198.18.0.0/16 指向 tun0
   │                          └─> mihomo 从 fake-ip 还原域名，按规则选出口
   │                              └─> ppp0 ──masquerade──> 公网
   │
   └─ 查 baidu.com ──> 返回真实 IP ──> 直接走 ppp0，不碰 tun
```

三个前提，缺一个就有设备漏：

| 前提 | 现状 | 不满足时的表现 |
| --- | --- | --- |
| 代理组里真有节点 | ⚠️ 上面的 `proxies: []` 是空的，`PROXY` 组只有 `DIRECT`，`MATCH,PROXY` 等于全直连 | 一切正常，但**谁都不翻墙**，最容易误判成「规则没生效」 |
| 网关和 DNS 都指向 7040 | 由 DHCP 下发；写死 DNS 的靠阶段 5 的 `prerouting redirect` 兜 | 那台设备直连，且解析可能被污染 |
| 内网不放 IPv6 | 方案 A 天然满足 | v6 流量完全绕开 mihomo，规则形同虚设 |

**一个容易忽略的漏洞：`tun.dns-hijack` 在这份配置里不生效。** 它只在流量**已经进入 TUN** 时才有机会劫持，而 `auto-route: false` 只把 `198.18.0.0/16` 指到 tun0——客户端发往 `8.8.8.8:53` 的包走的是 ppp0，根本进不了 TUN，那一行永远轮不到执行。所以硬编码 DNS 必须靠 nftables 的 `prerouting redirect`（阶段 5 已加），不能指望 mihomo 自己兜。

例外清单，按「漏没漏」分三档：

| 设备行为 | 结果 | 补法 |
| --- | --- | --- |
| 用 DHCP 下发的 DNS | ✅ 完全按规则 | 不用管 |
| 写死 `8.8.8.8` / `114.114.114.114` | ✅ 被 `prerouting redirect` 拽回来 | 阶段 5 的 nat 规则 |
| Android「私人 DNS」填了域名（走 853） | ❌ 加密查询绕开明文劫持 | 设备侧改回「自动」；forward 里的 `reject 853` 让它快速失败而不是卡超时 |
| Chrome / Edge「使用安全 DNS」、Firefox DoH | ⚠️ 域名形式的 DoH 会被 fake-ip 接住，可加规则 REJECT；**IP 形式的 `https://1.1.1.1/dns-query` 漏** | 规则 REJECT + 设备侧关掉 |
| iCloud 私密代理 | ❌ 走 Apple 自家入口 IP，全程不经过你的 DNS | 设备侧关掉 |
| 应用直接连 IP（部分游戏、P2P） | ❌ 不进 fake-ip，永远直连 | 无解，除非改成全量 TUN 接管 |
| ping / ICMP | 不代理 | 预期行为，见[透明代理为什么代理不了 ICMP](../../tech/network/2026-10-25-开透明代理后ping不通但网页能开-ICMP为什么不会被代理.md) |
| 连在光猫 Wi-Fi 或光猫多余 LAN 口上 | ❌ 压根不在这个网段 | 桥接后把光猫 Wi-Fi 关掉、多余 LAN 口空着 |
| 访客网络 / 其它 VLAN | ❌ 不在 VLAN 10 | 需要单独给那段配网关和 DNS |

域名形式的 DoH 用规则掐掉，加在 `rules:` 的 `MATCH` 之前：

```yaml
  - DOMAIN-SUFFIX,dns.google,REJECT
  - DOMAIN-SUFFIX,cloudflare-dns.com,REJECT
  - DOMAIN-SUFFIX,dns.quad9.net,REJECT
  - DOMAIN-SUFFIX,mozilla.cloudflare-dns.com,REJECT
```

⚠️ **别把自己的上游也加进去**——`nameserver` 里的 `doh.pub`、`dns.alidns.com` 是 mihomo 自己用的，写进 REJECT 会把解析整个搞死。

**怎么判断某台设备到底有没有被代理**：在设备上查一个国外域名，看拿到的地址。

```bash
nslookup www.google.com
```

| 返回 | 含义 |
| --- | --- |
| `198.18.x.x` | 该设备的查询进了 mihomo，会按规则走 |
| 真实公网 IP | 绕过了 mihomo 的 DNS，这台设备是直连 |
| 解析失败 | DNS 根本没到 7040 |

确认后再看出口：设备上执行 `curl https://ipinfo.io/ip`，返回节点 IP 就是走了代理，返回运营商 IP 就是直连。

**为什么不必追求 100%**：剩下漏掉的是「设备自己加密了 DNS」「应用自己连 IP」「IPv6」这三类，要补就得做全量 TUN + SNI 嗅探 + 屏蔽 DoH IP，复杂度陡增，而这三类里真正需要翻墙的场景很少。**先把 DHCP + redirect + 853 拒绝这三层做齐，日常设备 95% 都在网内。**

### 十一、阶段 8：IPv6（方案 A：只到 7040）

只有路由器自己拿 v6 地址，内网不下发。目的不是「用 IPv6」，而是先验证线路给不给、能不能出去，避免直接上全屋双栈后陷在「到底哪一层没通」里。

| 项 | 做法 |
| --- | --- |
| IPv6CP | 阶段 4 的 `+ipv6` 已写 |
| 转发 | `forwarding = 0`（阶段 3 已写） |
| LAN 不发 RA | `40-lan.network` 的 `IPv6AcceptRA=no` + `LinkLocalAddressing=no` |
| 防火墙 | 已放行 `packet-too-big`（IPv6 版 PMTU 通告，丢了大包会静默卡死） |
| 分流 | mihomo `ipv6: false` |

**不要设 `accept_ra = 2`。** 那个值是给「开了转发还要收 RA」用的；方案 A 转发关闭，默认的 `accept_ra = 1` 正常工作。设成 2 会在以后切方案 B 时掩盖真实状态。

验证（切桥后）：

```bash
ip -6 addr show scope global
ip -6 route show default
curl -6 -s https://test-ipv6.com/ip/
```

| 现象 | 含义 | 下一步 |
| --- | --- | --- |
| 有地址 + 能出去 | 线路 v6 完整 | 停在方案 A |
| 有地址但出不去 | 只有城域网内 v6 | 停在方案 A |
| 完全没有地址 | 需 PD 或线路未开 | 装 `wide-dhcpv6-client` 主动申请 |

### 十二、阶段 9：服务层

#### 目录

```bash
mkdir -p /srv/data/{media/movies,media/tv,downloads,backup}
```

路径现在定死，将来加盘只改 fstab，服务一行都不用动。

#### Samba

```ini
# /etc/samba/smb.conf 追加
[media]
   path = /srv/data/media
   browseable = yes
   read only = no
   valid users = @smbusers
   create mask = 0664
   directory mask = 0775
```

```bash
groupadd -r smbusers
usermod -aG smbusers <用户>
smbpasswd -a <用户>
systemctl enable --now smbd
smbclient -L localhost -U <用户>
```

#### NFS

```conf
# /etc/exports
/srv/data   192.168.10.0/24(rw,sync,no_subtree_check)
```

```bash
exportfs -ra
systemctl enable --now nfs-server
showmount -e localhost
```

`sync` 比 `async` 慢一点，但断电不丢已确认的写入，没有 UPS 时值得。

#### Jellyfin

```bash
usermod -aG render,video jellyfin
systemctl enable --now jellyfin
sudo -u jellyfin vainfo
```

`vainfo` 能列出 `VAProfileH264High` 才算硬解可用。`render` 组是关键——`/dev/dri/renderD128` 属于它，不加进去会**默默退回软解**，界面上只表现为 CPU 占用高。i7-6700 软解 4K 会直接卡死。

浏览器开 `http://192.168.10.10:8096`，媒体库指向 `/srv/data/media`。DLNA 必须走主机网络（apt 安装天生如此），桥接容器会导致 SSDP 组播出不去。

#### 下载

```bash
systemctl enable --now qbittorrent-nox
```

Web UI 在 `http://192.168.10.10:8080`，保存目录 `/srv/data/downloads`。

短期注意：1TB 是 SSD，BT 做种会持续写。限上传、限做种数，等机械盘到了再全速。

### 十三、阶段 10：存储

1TB NVMe 同时承载系统和数据，`/srv/data` 只是它上面的目录，可用约 900GB。**没有第二块盘 = 没有备份**，这是本方案最大的实际缺口，比内存和容量都重要。

| 顺序 | 放什么 | 目的 |
| --- | --- | --- |
| 第一块 HDD | `media` + `downloads` | 停止磨损 SSD |
| 第二块 HDD | 备份目标（borg） | 补上备份 |

不建议 RAID 0。一块存数据、一块做增量备份更划算——能回滚到任意历史版本，而 RAID 1 防不了误删。

加盘迁移：

```bash
mkfs.ext4 -L data /dev/sdX1
mkdir -p /mnt/newdisk && mount /dev/sdX1 /mnt/newdisk
rsync -aHAX --info=progress2 /srv/data/ /mnt/newdisk/

systemctl stop smbd nfs-server jellyfin qbittorrent-nox
blkid /dev/sdX1
# /etc/fstab: UUID=xxxx  /srv/data  ext4  defaults,noatime  0 2
mount -a
systemctl start smbd nfs-server jellyfin qbittorrent-nox
df -h /srv/data
```

用 UUID 而不是 `/dev/sda`：加盘后设备名会重排，写死会在下次重启挂错盘。

硬件前置：开侧板确认盘位；OEM 线材往往只带一根 SATA 电源线，加第二块盘前买一根一分二线。

监控：

```bash
systemctl enable --now smartd
smartctl -a /dev/nvme0
```

#### 光猫 Web 登录的坑（实测，2026-11-20）

这台光猫是中兴代工的 **H3-2sLite**，登录流程有两个反直觉的地方：

| 现象 | 原因 |
| --- | --- |
| 登录成功后，短时间内再登会弹「账号错误，请重新输入后登录！」 | **只允许一个管理会话**：上一次登录没注销，新登录一律被拒 |
| 连续失败几次后登录一直失败 | 页面提示「错误登录次数已经达到三次，系统将延时进行校验」，进入冷却期 |

**用无头浏览器可以登录**（chromium + chromedriver + selenium，页面是 JS 表单、密码在客户端做 MD5，`dosubmit()` 提交）：

```bash
# 7040 上已装好
chromium / chromedriver / python3-selenium
/root/router/ont_read.py     # 登录 -> 读 WAN/LAN 页面 -> 主动注销
```

但**只能用一次**：登录成功后如果脚本退出而没有点注销，设备会保留会话，后续任何登录都报「账号错误」。所以脚本必须做到「登录 → 一次读完 → 主动注销」，失败后等 10–15 分钟再试，或者重启光猫清掉会话与失败计数。

**不要并发登录**：浏览器和脚本同时登会互相踢掉对方，还会累加失败计数。

**2026-11-21 复测**：用无头浏览器把表单字段直接按 `md5(密码)` 填好提交，错误提示从「账号错误」变成了「**密码错误**」——说明 `CMCCAdmin` 这个用户名设备认识，但密码（默认值，实际已被装维改过）与设备里存的不一致（可能被装维改过）。要进管理页只能：① 用浏览器确认密码并抓取登录请求的实际 Payload；② 找装维；③ 走备选拓扑二的二级路由方案，完全不碰光猫。

---

### 十四、阶段 11：切换 Runbook

**切换后 frp 会自己回来**：frpc 是**出站**连接（`154.37.213.158:7000`），不依赖公网入站、不需要端口映射；配置里用的是 IP 不是域名，所以 DNS 没起来也不影响。拨号成功、默认路由出现后，frpc 会自动重连（`loginFailExit = false`，断线不退出）。防火墙侧三项都不挡它：`input drop` 管不到出站、`postrouting masquerade` 正好给它做 NAT、`iifname "lo" accept` 保证它回连本机 22。

验证顺序：`systemctl is-active frpc` → `journalctl -u frpc -n 5` → 从外部 `ssh -p 7224`。三条都过，说明 PPPoE → NAT → frp → SSH 整条链通了。

> **脚本已就位（2026-11-17）**：`/root/router/` 下三个脚本，均已 `bash -n` 通过、`--check` 预检实测会因 enp1s0 无载波而正确中止。

| 脚本 | 作用 |
| --- | --- |
| `switch-to-router.sh` | 预检 → 停 NM → 启 networkd → 拨号（等 120 秒）→ 失败自动回退 → 加载 nftables → 启 dnsmasq → 有节点才启 mihomo，全程写 `/var/log/switch-to-router.log` |
| `switch-to-router.sh --check` | **只做预检不动网络**：配置文件、占位符、语法、`enp1s0` 载波 |
| `rollback-to-oldnet.sh` | 停 mihomo/dnsmasq/nftables/pppoe → `nft flush ruleset` → 停 networkd → 启 NetworkManager，并提示把线插回板载口 |
| `status.sh` | 只读：当前管理栈、地址、路由、ppp0、六个服务、规则行数、DHCP 租约数、连通性 |

**必须用 `systemd-run` 脱离会话执行**——脚本第一步就会停掉 NetworkManager，SSH 会立刻断：

```bash
systemd-run --unit=router-switch --collect /root/router/switch-to-router.sh
journalctl -u router-switch -f
```

回退同理（虽然它一般在 console 里跑，不依赖网络）。


#### 先纠正一个常见误解

「先在旁边把桥接预演一遍、家里继续用旧路由上网」**做不到**——光猫一旦改成桥接就不再 NAT，旧路由立刻失去上游。只要动光猫，全屋就断。

正确做法不是避免断网，而是**把窗口压到最短，并设一个明确的止损点**。

#### 切换前门槛（前一天，全部打勾才能开始）

| # | 门槛 | 验证 |
| --- | --- | --- |
| G1 | 交换机配置完成并保存 | `display vlan 10` 全在 |
| G2 | 上联 trunk 正确 | `display port trunk` 只放行 10 |
| G3 | 7040 全部软件装完 | `dpkg -l` 有 ppp/nftables/dnsmasq/samba |
| G4 | mihomo 二进制就位 | `mihomo -v` |
| G5 | 配置语法全绿 | `nft -c`、`dnsmasq --test`、`mihomo -t`、`pppoe-discovery -I enp1s0` 有 PADO |
| G6 | 光猫原状截图 | ≥ 4 张 |
| G7 | 凭据在纸上 | 手边能看到 |

**G5 四条全部通过，才有资格去动光猫。**

#### A 段 · 预检（10 分钟，不动任何东西）

| 步 | 动作 | 通过标准 |
| --- | --- | --- |
| A1 | `nft -c -f /etc/nftables.conf; dnsmasq --test; mihomo -t -d /etc/mihomo` | 三条都无报错 |
| A2 | `pppoe-discovery -I enp1s0` | 有 PADO 响应（说明光猫已桥接、链路可达） |
| A3 | `systemctl list-unit-files \| grep -E 'pppoe\|mihomo'` | 显示 disabled |
| A4 | `ls -l /etc/ppp/chap-secrets /etc/ppp/pap-secrets` | `-rw-------` |
| A5 | 把 A1–A4 输出截图存手机 | — |
| A6 | `ip -br link` 确认 enp1s0 UP / LOWER_UP | — |
| A7 | 通知家人 15–30 分钟断网 | — |

**A 段任何一条不通过，今天到此为止。** 这一步的价值就是在还有网的时候发现问题。

#### B 段 · 光猫改桥接（5 分钟，断网窗口从这里开始）

| 步 | 动作 | 通过标准 |
| --- | --- | --- |
| B1 | 笔记本直连光猫 LAN2，`192.168.1.1` 超级管理员登录 | 能进管理页 |
| B2 | 截图当前 WAN 连接列表（改之前最后一张） | 存好 |
| B3 | 找到「上网」连接，核对**模式 PPPoE / VLAN 41 / 绑定 LAN1** | 三项与记录一致 |
| B4 | 模式改为 Bridge，其余字段不动，保存 | — |
| B5 | 重启光猫 | 重启完成，LAN1 灯亮 |
| B6 | `tcpdump -ni wan0 -e -c 5 'ether proto 0x8863 or ether proto 0x8864'` | **帧里能看到 `vlan 41`** |

**B6 是全流程最关键的判定。** 没有 `vlan 41` 说明 tag 没打上或连接没绑到 LAN1，此时不要往下走——账号层面的排查在这个阶段毫无意义。

**B3 之前不要点保存。** 字段核对错了再保存，等于制造同样一次故障。

#### C 段 · 拨号（5 分钟）

| 步 | 命令 | 通过标准 |
| --- | --- | --- |
| C1 | `systemctl start pppoe` | 无报错 |
| C2 | `journalctl -u pppoe -f` | 看到认证成功 + 分配 IP |
| C3 | `ip -4 addr show ppp0` | 有地址（本线路是 CGNAT 的 `10.50.x.x`，不是公网 IP） |
| C4 | `ip route \| grep default` | `default dev ppp0` |
| C5 | `curl -I -m 10 https://www.baidu.com` | 200/301 |
| C6 | `ping -M do -s 1464 -c3 8.8.8.8` | 通 |
| C7 | `ping -M do -s 1472 -c3 8.8.8.8` | 不通（**预期**） |

C 段失败对照：

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| `LCP: timeout` | 绑定端口错 / MAC 绑定 / 旧会话未老化 | 先重启光猫等 5 分钟；仍不行克隆 MAC |
| 认证失败 | 账号密码错 / 被旧会话占用 | 核对凭据；等老化 |
| 拨上但 curl 超时 | 光猫还有多余 WAN 连接抢路由 | 删掉多余的「上网」连接 |
| 1464 都不通 | MSS 未生效 / MTU 不对 | 查 forward 链第一条 |

第三条最隐蔽：能拨上、能拿 IP，但流量走错方向，现象和「没网」一模一样，区别只在 `journalctl` 里拨号是成功的。

MAC 绑定兜底：

```bash
ip link set dev wan0 down
ip link set dev wan0 address XX:XX:XX:XX:XX:XX   # 光猫 WAN 口 MAC
ip link set dev wan0 up
```

持久化写在 `/etc/systemd/network/10-wan.link` 的 `[Link] MACAddress=`。绑定的是 PPPoE 帧的源 MAC，即**父网卡**，不是 `wan41`。

#### D 段 · 起内网服务（5 分钟，严格按序）

| 步 | 命令 | 为什么在这个位置 | 通过标准 |
| --- | --- | --- | --- |
| D1 | `systemctl start mihomo` | 先占 53、先建 `tun0` | `ip -br addr show tun0` 存在 |
| D2 | `ip route \| grep 198.18` | 确认 fake-ip 路由注入 | 指向 tun0 |
| D3 | `systemctl start nftables` | 在 mihomo 后，`tun0` 已存在 | `nft list ruleset \| head` |
| D4 | `systemctl start dnsmasq` | 在 nftables 后，67/UDP 已放行 | `is-active` = active |
| D5 | `dig @192.168.10.10 google.com +short` | fake-ip | `198.18.x.x` |
| D6 | `dig @192.168.10.10 baidu.com +short` | 国内直连 | 真实 IP |
| D7 | `curl -x http://127.0.0.1:7890 -I https://www.google.com` | 代理链路 | 200 |

#### E 段 · 全屋接入（10 分钟）

| 步 | 动作 | 通过标准 |
| --- | --- | --- |
| E1 | 7040 `lan0` 接交换机 `GE1/0/24` | 口灯亮 |
| E2 | `ping -c3 192.168.10.2` | 通 |
| E3 | **先关 AP 的 DHCP**，再把 AP 网线从 WAN 口改插 LAN 口 | AP 管理页能进 |
| E4 | 交换机 GE1/0/5～8 接 AP（四个口都预留） | 口灯亮 |
| E5 | 旧路由断电 | — |
| E6 | 手机重连 WiFi，看 IP | `192.168.10.1xx` |
| E7 | 手机打开网页 + 一个需要代理的站 | 都能开 |
| E8 | 笔记本查看网关和 DNS | 都是 .10 |

**E3 的顺序不能反**：先关 DHCP 再改接线。反过来的话两台 DHCP 同时在线，设备随机拿到错网关，现象是「一半设备能上网一半不能」，每次重连结果还不同。

#### F 段 · 固化（10 分钟）

| 步 | 命令 | 通过标准 |
| --- | --- | --- |
| F1 | `systemctl enable pppoe mihomo nftables dnsmasq` | 四个都成功 |
| F2 | `reboot` | 正常重启 |
| F3 | 等 60 秒，`ip -4 addr show ppp0` | 自动拨上 |
| F4 | `ip -br addr show tun0` | 存在 |
| F5 | 手机再开网页 | 能上 |
| F6 | 交换机 `save force` | — |
| F7 | 备份配置 | `tar czf /root/router-conf-$(date +%F).tgz /etc/{nftables.conf,ppp,systemd/network,mihomo,dnsmasq.d}` |

**F2–F5 是全流程唯一真正的「自愈测试」。** 之前的验证只证明「能拨」，不证明「断电后能自己起来」。

#### G 段 · 收尾

| 步 | 动作 |
| --- | --- |
| G1 | 光猫管理页确认没有多余「上网」连接 |
| G2 | 删掉原路由模式连接（若用过双连接方式） |
| G3 | 文档补实际值（接口名等） |
| G4 | 观察 24 小时：`journalctl -u pppoe \| grep -c 'link down'` |
| G5 | 一周后复查光猫是否还是桥接（TR-069 可能改回去） |

#### 断网窗口与止损

| 情形 | 断网时长 |
| --- | --- |
| 一切顺利 | 约 15–20 分钟 |
| B6 无 tag，立即回退 | 约 5 分钟 |
| C 段拨不上，到止损点回退 | ≤ 15 分钟 |
| 回退本身 | 约 5 分钟 |

**止损点定在 15 分钟**：光猫改回路由并重启约 3 分钟、旧路由上电约 1 分钟，理论上 5 分钟能恢复，15 分钟留了三倍余量。

#### 切换实录（2026-11-22）

**结果：成功。** 光猫桥接生效（连接名 `3_INTERNET_B_VID_41`），7040 拨号成功，全屋网关上线。

| 项 | 结果 |
| --- | --- |
| 光猫 | 桥接，LAN1 透传，SSID/DHCP/NAT 全关 |
| `ppp0` | `10.50.0.187 peer 100.64.1.1/32`（**CGNAT**） |
| 默认路由 | `default dev ppp0` |
| nftables / dnsmasq / mihomo / frpc | 全部 active + enabled |
| 百度 | HTTP 200 |
| frp | 拨号成功后自动重连，远端 SSH 恢复 |

**过程中踩的两个坑（都已修复并写回配置）：**

1. **VLAN 41 不需要在 7040 上再套一层**。光猫「改写(tag)」是它自己在 WAN 侧打标签，LAN 侧是普通帧。判据：`pppoe-discovery -I enp1s0` 有 PADO、`-I wan41` 没有；pppd 绑 `wan41` 时日志全是 `Timeout waiting for PADO`。把 peers 文件里的 `wan41` 改成 `enp1s0` 后立刻拨通。
2. **脚本用 `ip -br addr show ppp0 | grep 'inet '` 判断拨号成功是错的**——`-br` 简洁输出里没有 `inet` 字样，导致 ppp0 明明拿到地址却白等 120 秒后自动回退。改成 `ip -4 addr show ppp0 | grep -q 'inet '`。`status.sh` 里有同样的写法，一并改了。

**CGNAT：没有公网 IPv4。** 运营商给的是 `10.50.x.x`，对端 `100.64.1.1`。影响：

| 能做 | 不能做 |
| --- | --- |
| 全屋上网、透明代理、NAS | 从公网直接访问家里端口 |
| frp 出站隧道（远程 SSH 可用） | 传统端口映射 / DDNS 指向家里 |
| BT 下载（连接性略差） | 自建公网服务 |

**收尾清理**：`enp1s0` 上 NM 遗留的 `192.168.1.2` 和旧默认路由已 flush；主机 `/etc/resolv.conf` 从失效的 `192.168.1.1` 改成 `223.5.5.5 / 119.29.29.29`；`pppoe.service` 补了 `enable`（脚本只 start 没 enable，重启会不拨号）。

#### 切换后同一天的四层故障（2026-11-22）

切过去当天暴露出来的四个问题，按「从底层到上层」排列，每个都有独立的判别方法：

| # | 现象 | 判据 | 根因 | 修法 |
| --- | --- | --- | --- | --- |
| 1 | 手机只有 B 站能开，其他全挂 | 本机 `curl --resolve host:443:<fake-ip>` 超时，但走 `7890` 正常；客户端 conntrack 大量 `SYN_SENT → 198.18.x` | `tun.stack: system` 在 Linux 上要配合 `auto-redirect`，手工路由方案里没人装重定向规则，TCP 的 SYN 进 tun0 无人应答（UDP 由 mihomo 自己处理所以正常） | `stack: gvisor`，或 `system` + `auto-redirect: true` |
| 2 | 健康节点从 46/101 掉到 2/101，延迟 200–900ms | 节点域名用公共 DNS 解析出的 IP 连不上 | 机场防阻断要求节点域名走它自带的 DoH，自建配置时丢了订阅里的 `proxy-server-nameserver` | 从订阅 YAML 抄回 `proxy-server-nameserver`、`default-nameserver`、`respect-rules: true`；健康数回到 56/58、延迟 91–108ms |
| 3 | 节点偶尔全超时，过一阵又自己好 | `PROXY` 组选中的节点 TCP 直接 FAIL | `url-test` + 300s 健康检查选路滞后，订阅里大半节点已失效 | 改 `fallback` + 60s + `lazy: false` + `expected-status: 204`，并按地区过滤节点池 |
| 4 | 境外域名偶尔被判成国内直连 | `/dns/query` 看到 `www.google.com → 69.171.235.22`（Facebook 段） | 国内 DoH 上游对境外域名返回污染应答，`GEOIP,CN,DIRECT` 强制解析后被带偏 | 改成 `GEOIP,CN,DIRECT,no-resolve`，域名归属交给 GeoSite |

当天链路体检还修了几处小问题：`ppp0` 实际协商 MTU 是 **1480** 不是 1492（MSS 用 `rt mtu` 自动跟随）；Debian 的 `50-default.conf` 用通配把每个接口的 `rp_filter` 设成 2，只在 `90-router.conf` 写 `all/default` 覆盖不掉，要补 `net.ipv4.conf.*.rp_filter = 0`；forward 链按出接口放行后 LAN 客户端 ping 外网会被丢，补一条 `icmp type echo-request accept`；交换机与 AP 的地址用 `dhcp-host` 固定。

#### 2026-11-23 重启验证：断电自愈通过

`systemctl reboot` 后：

| 检查 | 结果 |
| --- | --- |
| 启动耗时 | 19.9 秒（firmware 5.1 + loader 7.0 + kernel 2.9 + userspace 4.8） |
| 服务自启 | pppoe / nftables / dnsmasq / mihomo / frpc / smbd / nmbd / jellyfin 全部 active |
| PPPoE | 自动拨号成功，CGNAT 地址从 `10.50.0.187` 变为 `10.50.0.192`（正常，地址不固定） |
| 路由 | `default dev ppp0` 与 `198.18.0.0/16 dev tun0` 自动恢复 |
| 内核参数 | `ip_forward=1`、逐接口 `rp_filter=0` |
| 分流 | 客户端 DNS 返回 fake-ip，国内站 200、代理 204 |
| DHCP | 8 条租约保留，开机后 3 次 DHCPACK |
| frp | 1 分钟内重连，远端 SSH 恢复 |
| 启动错误 | 只有 SGX/ALSA udev/FTDI 控制线之类的无害告警 |

**重启前修掉的一个启动顺序环**：`pppoe.service` 同时写了 `After=network-pre.target` 和 `Before=nftables.service`，而 `nftables.service` 又 `Before=network-pre.target`，形成 `pppoe → nftables → network-pre → pppoe` 的循环。systemd 每次开机都会报 `Found ordering cycle` 并删掉一个 job 强行打破，等于开机顺序靠运气。改成 pppoe 只依赖 networkd：

```ini
[Unit]
Description=PPPoE WAN (pppd on enp1s0)
After=systemd-networkd.service
Wants=network-online.target
Before=mihomo.service
```

`systemd-analyze verify` 无输出、开机日志里 `ordering cycle` 消失。nftables 作为 `WantedBy=sysinit.target` 的单元本来就会先于 pppoe 执行，不需要再显式写 `Before`。

### 十五、阶段 12：验证清单

| # | 检查 | 命令 | 期望 |
| --- | --- | --- | --- |
| 1 | WAN 物理口 | `pppoe-discovery -I enp1s0` | 有 PADO（不需要 wan41 子接口） |
| 2 | 拨号 | `ip -4 addr show ppp0` | 有 inet 地址（CGNAT 是 10.x） |
| 3 | 默认路由 | `ip route` | `default dev ppp0` |
| 4 | 转发 | `sysctl net.ipv4.ip_forward` | 1 |
| 5 | rp_filter | `for f in /proc/sys/net/ipv4/conf/*/rp_filter; do cat $f; done` | **逐接口**全是 0（只看 all 会被 50-default.conf 的通配骗过） |
| 6 | NAT | `nft list ruleset \| grep masquerade` | 命中 ppp0 |
| 7 | MSS | `nft list chain inet filter forward` | 第一条是 maxseg |
| 8 | DHCP | 客户端地址 | 192.168.10.100–200 |
| 9 | fake-ip | `dig @192.168.10.10 google.com` | 198.18.x.x |
| 10 | 国内直连 | 面板连接列表里访问国内站 | `rule=GeoSite(cn)`、`chain=DIRECT`（客户端拿到的一律是 fake-ip） |
| 11 | 代理出口 | 设备访问 `ip.sb` | 节点 IP |
| 12 | MTU 边界 | `MTU=$(cat /sys/class/net/ppp0/mtu); ping -M do -s $((MTU-28)) 223.5.5.5` | 通 |
| 13 | MTU 边界 | 同上，`-s $((MTU-27))` | 不通 |
| 14 | 硬解 | 播放时 `top` | CPU < 30% |
| 15 | 共享 | `\\192.168.10.10\media` | 可读写 |
| 16 | NFS | `showmount -e 192.168.10.10` | 列出 /srv/data |
| 17 | mihomo 面板 | `http://192.168.10.10:9091/ui/` | 有连接列表 |
| 18 | 交换机 | `display vlan 10` | 1–28 全在 |
| 19 | 断电自愈 | `reboot` 后重跑 1–3 | 全部恢复 |
| 20 | 代理组有节点 | 面板 `:9091/ui/` → 代理 | `PROXY` 里有真实节点，不是只有 DIRECT |
| 21 | DNS 兜底 | 某台设备手动把 DNS 改成 `8.8.8.8`，再 `nslookup google.com` | 仍返回 `198.18.x.x` |
| 22 | DoT 阻断 | 设备上 `curl -v telnet://8.8.8.8:853` | 被 reset，不是挂起 |

12/13 两条按**实际协商 MTU** 取值，不要照抄 1492：`ppp0` 的 MTU 可能是 1480（本轮实测就是），此时 1452 + 28 通、1464 不通。MSS 钳制规则用的是 `rt mtu`，会自动跟随这个实际值。

### 十六、阶段 13：回退顺序

**自动化版本**：`/root/router/rollback-to-oldnet.sh` 覆盖下表的 R1 与 R7（停服务、禁自启、清空 nftables、恢复 NetworkManager），并提示把光猫线插回板载口或把光猫改回路由模式。**R2–R5 涉及光猫 Web 与物理接线，脚本替代不了。**

回退不是「随便把东西插回去」，顺序错了会二次破坏：

| 步 | 动作 | 为什么这个顺序 |
| --- | --- | --- |
| R1 | `systemctl stop dnsmasq nftables mihomo pppoe` | 先停服务，避免继续抢接口和 DHCP |
| R2 | 光猫照截图改回**路由模式**（VLAN 41、绑定 LAN1 不变），保存 | 先恢复上游 |
| R3 | 光猫重启，等 PPPoE 灯常亮 | 确认光猫自己拨上了 |
| R4 | 旧路由 WAN 接光猫 LAN，上电 | 恢复内网 |
| R5 | AP 网线插回旧路由 | 恢复无线 |
| R6 | 手机确认能上网 | 回退完成 |
| R7 | `systemctl disable pppoe mihomo nftables dnsmasq` | **防止下次重启时它又把光猫的活抢了** |
| R8 | 记录本次失败点 | 下次从那一环重来 |

**R7 很容易漏。** 服务如果还是 enabled，某天 7040 重启后会在光猫路由模式下强行拨号，并把自己的 192.168.10.10 挂出来，制造一个「看起来正常、其实有东西在打架」的状态。

### 十七、阶段 14：日常运维

| 事项 | 频率 | 命令 |
| --- | --- | --- |
| 系统更新 | 每月 | `apt update && apt full-upgrade` |
| 拨号日志 | 出问题时 | `journalctl -u pppoe --since -2h` |
| 代理日志 | 出问题时 | `journalctl -u mihomo -n 200` |
| 磁盘 | 每月 | `df -h`、`smartctl -a /dev/nvme0` |
| 内存 | 偶尔 | `ps aux --sort=-rss \| head` |
| 交换机 | 改配置后 | `save force` + 存 `display current-configuration` |
| 光猫模式 | 每月 | 确认还是桥接（TR-069 可能改回去） |
| 备份 | 加盘后 | `borg create` 到第二块盘 |

**关于自动更新**：本机启用了 `unattended-upgrades`，但保持 `Automatic-Reboot` 为默认的 false——只自动装安全更新、**不自动重启**。路由器的重启时机仍然自己控制，需要重启生效的更新（内核）等下次手动重启再做。这样既不长期漏安全补丁，也不会半夜断网。

### 轻量监控（2026-11-23）：Prometheus + node_exporter + snmp_exporter

```text
http://192.168.10.10:9095        # Prometheus 查询界面，仅内网口放行
```

三个组件全部来自 Debian 官方源，不执行任何外部安装脚本：

| 组件 | 作用 | 实测占用 |
| --- | --- | --- |
| `prometheus` | 时序库 + 查询/绘图界面 | ~83 MB |
| `prometheus-node-exporter` | 7040 本机 CPU/内存/磁盘/网络 | ~25 MB |
| `prometheus-snmp-exporter` | 轮询交换机 SNMP | ~22 MB |

合计约 130 MB，空闲 CPU 接近 0。

**为什么不用现成的**：Netdata 不在 Debian 13 源里（官网 kickstart 属于外部脚本，未采用）；LibreNMS 要 MySQL + PHP，对 8 GB 的机器偏重。Prometheus 这套是主流、能用 apt 管理、配置就是几个 YAML。

**端口**：Prometheus 默认 9090 被 Cockpit 的 `cockpit.socket` 占着，改到 **9095**；两个 exporter 只监听 `127.0.0.1`，不对外暴露。

**交换机侧（Comware 7）**：

```text
system-view
snmp-agent
snmp-agent sys-info version v2c
snmp-agent community read <随机串> acl 2000
quit
save force
```

ACL 2000 只放行 `192.168.10.0/24`。community 是随机的，只存在交换机配置和 `/etc/prometheus/snmp.yml` 里，不写进笔记。

**snmp.yml**：Debian 因许可原因不附带现成文件（只有 generator 示例），按官方 schema 手写了 `if_mib` 模块，覆盖接口描述/别名/状态/速率、64 位进出流量、错包与丢包、`sysUpTime`、`sysName`。踩过的坑：YAML 里 `help:` 文本含冒号（`Operational status: 1=up`）必须加引号，否则 exporter 直接起不来，日志只报 `mapping values are not allowed in this context`。

**验证**：

```bash
# exporter 直采
curl -s "http://127.0.0.1:9116/snmp?target=192.168.10.2&module=if_mib&auth=switch_v2" | head
# Prometheus 目标状态
curl -s http://127.0.0.1:9095/api/v1/targets?state=active
```

三个目标 `prometheus` / `node` / `snmp-switch` 应全部 `up`，交换机侧能看到 31 个接口的序列。

**常用查询**：

```promql
ifOperStatus                                                        # 接口状态，1=up 2=down
rate(ifHCInOctets[5m])*8                                            # 接口入向速率 bit/s
rate(ifInErrors[5m])                                                # 错包速率
node_filesystem_avail_bytes{mountpoint="/"} / node_filesystem_size_bytes{mountpoint="/"}  # 根分区剩余
node_load1                                                          # 负载
```

Prometheus 自带规则引擎，但发通知需要额外的 Alertmanager；当前阶段先用查询界面看，需要推送时再加。

### 后续待办（2026-11-23 决定）

| 事项 | 决定 |
| --- | --- |
| 备份 | 暂缓。数据量大，等有第二块盘或云存储再规划 |
| SSH 密钥 | 不使用密钥登录。后续如需加固，走「禁 root 直登 + fail2ban + 强密码」路线 |
| Jellyfin 家庭用户 | 不需要，单人使用 |
| UPS | 不做。软路由断电即断网，投入产出不划算 |
| IPv6 方案 B | 不做，IPv4 够用 |
| NFS / 独立数据盘 / DLNA / Wi-Fi 信道优化 / TMM 批量刮削 | 用到再说 |



### 十八、风险与失败模式

| 风险 | 概率 | 应对 |
| --- | --- | --- |
| 光猫桥接后拨不上 | **高** | 15 分钟止损；先确认 VLAN tag；准备 MAC 克隆 |
| 光猫配置被 TR-069 改回 | 中 | 每月检查一次模式 |
| 全屋断网且无法查资料 | 中 | 文档与回退步骤存手机；旧路由随时可插回 |
| 无第二块盘，数据无备份 | **高** | 首要补齐项，优先于内存和容量 |
| AP 透传 BPDU 导致端口 error-down | 中 | AP 口 `undo stp edged-port` + 自动恢复 300s |
| 交换机配置未 save | 中 | 每次改完 `save force` |
| NVMe 长期做种磨损 | 低 | 限速限做种，尽快上机械盘 |
| 8GB 内存不够 | 低 | 只影响虚拟机/多容器，路由与 1080p 硬解不受影响 |

### 十九、参数速查

| 参数 | 值 |
| --- | --- |
| 运营商 / 接入 | 中国移动 / PPPoE |
| VLAN ID | 41 |
| PPPoE MTU / MRU | 1492 |
| MSS | 1452 |
| 内网网段 | 192.168.10.0/24 |
| 网关 / DNS | 192.168.10.10 |
| 交换机管理 | 192.168.10.2 |
| DHCP 池 | .100–.200 |
| fake-ip 段 | 198.18.0.0/16 |
| Cockpit | 9090（HTTPS） |
| mihomo 面板 | 9091（`/ui/`） |
| Jellyfin | 8096 |
| qBittorrent | 8080 |

## 参考资料

- [7040 家庭主路由与 NAS 落地清单：硬件升级、交换机端口地址规划](2026-10-31-7040-家庭主路由与NAS落地清单-硬件升级-交换机端口地址规划-加I210网卡直接做主路由的阶段划分与回退.md)
- [7040 家庭服务器保姆级搭建手册：现状盘点与采购清单、逐步操作与性能边界](2026-10-31-7040-家庭服务器保姆级搭建手册-现状盘点与采购清单-两种拓扑接线-从装系统到SMB与Jellyfin与mihomo跑通的逐步操作-性能边界评估.md)
- [Debian 13 做主路由的完整配置：PPPoE、MTU 1492、MSS 钳制、nftables、rp_filter 与 mihomo TUN](2026-10-31-Debian-13-做主路由的完整配置-PPPoE与MTU1492-MSS钳制-nftables-NAT与rp_filter-dnsmasq只发DHCP-mihomo-TUN的fake-ip分流.md)
- [7040 上的服务层配置：Samba 与 NFS 共享、Jellyfin 用 VAAPI 硬解、mihomo 策略组与订阅更新](2026-10-31-7040-上的服务层配置-Samba与NFS共享-Jellyfin用VAAPI硬解并让投影仪直连-mihomo策略组与分流规则及订阅自动更新-开机自启.md)
- [软路由系统选型：OpenWrt 与 Debian 各自适合什么、为什么 NAS 一体机不该裸装 OpenWrt](../../tech/network/2026-11-14-软路由系统选型-OpenWrt与Debian各自适合什么-为什么NAS一体机不该裸装OpenWrt-要OpenWrt就跑在虚拟机里.md)
- [旁路由与软路由的区别：单臂路由数据流、网关指向与 DNS 劫持两种实现](../../tech/network/2026-10-30-旁路由与软路由的区别-单臂路由数据流与网关指向和DNS劫持两种实现.md)
- [OpenWrt 官方文档（对比参考）](https://openwrt.org/docs/start)

Dell 侧的官方文档：

- [OptiPlex 7040 手册列表（中文入口）](https://www.dell.com/support/product-details/zh-cn/product/optiplex-7040-desktop/resources/manuals)
- [OptiPlex 7040 在线手册：System Setup 章节](https://www.dell.com/support/manuals/zh-cn/optiplex-7040-desktop/opti7040mt_om/)
- [OptiPlex 7040 用户手册（中文 PDF，52 页，含系统设置 / Boot Sequence / 各选项说明）](https://downloads.dell.com/topicspdf/optiplex-7040-desktop_Owners-Manual_zh-cn.pdf)
- [OptiPlex 7040 Mini Tower Owner's Manual（英文 PDF，含 System Setup / Boot Sequence / 各选项说明）](http://downloads.dell.com/Manuals/all-products/esuprt_desktop/esuprt_optiplex_desktop/optiplex-7040-desktop_Owner%27s%20Manual_en-us.pdf)
- [OptiPlex 7040 驱动与 BIOS 下载（中文）](https://www.dell.com/support/product-details/zh-cn/product/optiplex-7040-desktop/drivers)

## 一句话总结

这套方案的重心不在「怎么配」，而在**什么时候允许动哪一层**：能提前一周做的配置绝不留到切换日，光猫的改动放在最后且必须有截图与止损点兜底，`enable` 永远等在验证之后——三个闸门把一次不可逆的网络改造，拆成了十几步每步都能退回来的操作。
