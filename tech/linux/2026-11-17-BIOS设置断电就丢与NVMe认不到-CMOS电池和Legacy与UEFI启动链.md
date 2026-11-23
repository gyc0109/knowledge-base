---
title: BIOS 设置每次断电就丢、NVMe 盘认不到：CMOS 电池与 Legacy/UEFI 启动链的关系
date: 2026-11-17
category: tech/linux
tags: [BIOS, UEFI, NVMe, CMOS, 主板电池, Legacy, 装机]
status: resolved
---

## 问题

给一台 2015 年的 Dell OptiPlex 7040 换 NVMe 系统盘，遇到两个连着出现的问题：

1. 盘插到主板 M.2 槽上，BIOS 里看不到，安装器也找不到磁盘；必须先进 BIOS 把启动模式从 Legacy 改成 UEFI，盘才出现。
2. BIOS 里改好的设置，**一拔电源就全部恢复默认**；再开机 NVMe 又「消失」，得重新进 BIOS 改一遍。

一开始怀疑是盘不兼容，换过盘、换过槽都没用。

## 结论

两个问题分别对应两件事：

- **NVMe 认不到**是启动链问题：Legacy BIOS 没有 NVMe 的 option ROM，NVMe 盘进不了启动设备列表；这块板子上「用 NVMe」就等于「必须 UEFI」。
- **设置断电就丢**是主板 CMOS 纽扣电池没电：同一块电池既维持 RTC 走时，也负责断电时保住 CMOS 里的设置。

## 详细分析

### 一、怎么确认是电池

不用拆机，开机后看内核从 RTC 读到的时间：

```bash
dmesg | grep rtc_cmos
```

正常机器会显示当前时间；电池没电的机器会读到一个陈旧或复位的时间，例如：

```
rtc_cmos 00:04: setting system clock to 2022-07-14T03:22:40 UTC
```

**注意系统时间看起来仍然正确**——那是开机后 NTP 校正的结果，掩盖了 RTC 停止走时的事实。所以不能拿 `date` 判断，要看内核启动日志。

三个症状凑齐就可以定性：

| 症状 | 说明 |
| --- | --- |
| 拔电源后 BIOS 设置恢复默认 | CMOS 没有维持供电 |
| 开机日志里 RTC 时间是旧的/异常的 | 纽扣电池无法维持走时 |
| 软重启（restart）后设置还在，只有断电才丢 | 插着电时主板待机供电兜住了，进一步印证是电池 |

还有一个旁证：断电后装系统，文件系统的时间戳会记成 RTC 那个错误的年份（`tune2fs -l` 的 "Last checked" 会显示旧日期）。

### 二、为什么 NVMe 在 Legacy 下不认

Legacy BIOS 访问磁盘靠设备自带的 option ROM 提供 16 位中断服务。SATA 控制器有主板固件支持，所以 SATA 盘能在 Legacy 下启动；**NVMe 控制器需要专门的 option ROM，2015 年前后的商用主板没有配**，于是 NVMe 盘连启动设备列表都进不去。

UEFI 固件自带 NVMe 驱动，所以只要切到 UEFI，盘立刻出现。

判断槽位本身有没有问题：`dmidecode -t 9` 里能看到 `M.2 Socket 3`（PCIe x4 插槽）就说明硬件在，问题在固件配置而不是槽坏了。

### 三、为什么从 NVMe 启动要重装系统

两套启动链对不上：

```
Legacy：BIOS → 读磁盘第一个扇区（MBR 引导代码）→ GRUB → 内核
UEFI：  固件 → 读 GPT 分区表 → 找 ESP 里的 .efi 文件 → GRUB → 内核
```

UEFI 固件**根本不看 MBR 那个扇区**。如果原系统是 Legacy 装的（`msdos` 分区表、只有 `grub-pc`、没有 ESP），切到 UEFI 后固件找不到可启动的东西，只能重装（或用 `gdisk` 转 GPT + 手工建 ESP + `grub-install --target=x86_64-efi`）。

检查当前系统是哪一种：

```bash
[ -d /sys/firmware/efi ] && echo UEFI || echo Legacy
parted -s /dev/nvme0n1 print | grep "Partition Table"   # gpt / msdos
dpkg -l | grep -E "grub-(pc|efi)"                       # grub-pc=Legacy, grub-efi=UEFI
```

### 四、修复步骤

1. **换 CR2032 纽扣电池**：关机、**拔掉电源线**（只关机不够，主板还有待机电），按卡扣取出旧电池，新电池正极朝上装回。
2. 开机进 BIOS，重设时间和你需要的选项（启动模式、SATA 模式、掉电恢复策略等）。
3. **验证**：拔电源线等 1 分钟再插回，能直接进系统、BIOS 里设置还在、RTC 时间正确，才算修好。

### 五、几个容易误判的边界

- **软重启不丢、只有断电丢**：不是 BIOS 坏了，是电池；不要因为「重启后设置还在」就排除电池。
- **系统时间正确**：NTP 会掩盖 RTC 失效，`date` 正常不代表电池正常。
- **换电池后设置仍丢**：才轮到怀疑电池座接触不良或 NVRAM 故障。
- **掉电恢复策略（AC Recovery / Power On after power loss）也会一起丢**，对需要 7×24 运行的机器是硬伤——停电复电后它不会自己起来。

## 参考资料

- [OptiPlex 7040 用户手册（中文 PDF，System Setup 章节）](https://downloads.dell.com/topicspdf/optiplex-7040-desktop_Owners-Manual_zh-cn.pdf)
- [家庭软路由与 NAS 完整实施方案：阶段 0 的 CMOS 电池与 M.2 记录](../../ops/deploy/2026-11-14-家庭软路由与NAS完整实施方案-光猫桥接VLAN41与PPPoE-交换机VLAN10与trunk-nftables的NAT与MSS钳制-dnsmasq只发DHCP-mihomo的TUN与fake-ip分流-IPv6方案A-带闸门的切换Runbook与回退顺序.md)
- [KDE 登录界面允许 root 直接登录：SDDM 的 MinimumUid 配置与风险](2026-11-17-KDE-登录界面允许root直接登录-SDDM的MinimumUid配置与风险.md)

## 一句话总结

主板电池没电和 NVMe 认不到是两件事却常一起出现：前者让 BIOS 设置每次断电回到默认，后者是 Legacy 缺 NVMe option ROM——判据看 `dmesg | grep rtc_cmos` 的时间，修复是换 CR2032，配件选对之后重装一次 UEFI 系统即可。
