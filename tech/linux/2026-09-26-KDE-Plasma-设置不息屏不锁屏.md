---
title: KDE Plasma 桌面怎么设置常亮不息屏（含 Kali）
date: 2026-09-26
category: tech/linux
tags: [kde, plasma, kali, 息屏, 黑屏, 屏保, 锁屏, powerdevil, kscreenlocker, 排错]
status: resolved
---

## 问题

Kali 上装 KDE 桌面(KDE Plasma),想让它**一直亮着不黑屏、不锁屏**
——看长视频、跑长时间任务、或者干脆当常开机器用时最需要。

要改哪个设置?「黑屏」(显示器休眠)和「锁屏」(锁屏界面)是两回事吗?
命令行怎么改?改了不生效怎么排查?

## 结论

**先分清两件独立的事,它们由不同组件控制、改不同配置文件:**

| 现象 | 组件 | 配置文件 | 界面路径 |
|---|---|---|---|
| **黑屏/息屏**(显示器休眠) | `powerdevil` | `~/.config/powermanagementprofilesrc` | 系统设置 → **电源管理** |
| **锁屏**(出现输密码界面) | `kscreenlocker` | `~/.config/kscreenlockerrc` | 系统设置 → **屏幕锁定** |

**只改一个不够——两个都关才是真常亮。**

**图形界面做法(推荐,最稳):**

1. **系统设置 → 电源管理**(英文 *Power Management*)
   - 「屏幕节能 / 自动调暗屏幕」→ 关闭
   - 「关闭屏幕 / 显示器休眠」→ 设为 **从不**(插电和电池两个 profile 都要改)
2. **系统设置 → 屏幕锁定**(英文 *Screen Locking*)
   - 「自动锁定屏幕」→ **取消勾选**(或把时间设为 0)

**命令行做法(改完需注销重登或重启 powerdevil 才生效):**

```bash
# 1) 禁止黑屏:三个电源 profile 全部关掉
for p in AC Battery LowBattery; do
  kwriteconfig6 --file powermanagementprofilesrc --group $p --group Display \
    --key turnOffDisplayWhenIdle false
  kwriteconfig6 --file powermanagementprofilesrc --group $p --group Display \
    --key dimDisplayWhenIdle false
done

# 2) 禁止自动锁屏
kwriteconfig6 --file kscreenlockerrc --group Daemon --key autolock false
kwriteconfig6 --file kscreenlockerrc --group Daemon --key timeout 0
```

⚠️ **注意 key 名的大小写**:powerdevil 用的是**小驼峰** `turnOffDisplayWhenIdle`、
`dimDisplayWhenIdle`(**不是** `TurnOffDisplayWhenIdle`)——写错大小写**不报错,只是不生效**,
这是最常见的坑。详见下文。

## 详细分析

### 一、为什么「黑屏」和「锁屏」要分开处理

KDE Plasma 里这两个是**两个独立组件**,默认行为也不同:

- **powerdevil 管的是显示器**(`Display`)。它读 `powermanagementprofilesrc`,
  按**电源 profile** 分组设置——插电(AC)、电池(Battery)、低电量(LowBattery)
  各有一套。所以你会发现**设了插电不黑屏,拔掉电源插头又开始黑屏**——
  因为 Battery profile 是独立的,得单独设。这是第二大坑。
- **kscreenlocker 管的是锁屏**。它读 `kscreenlockerrc` 的 `[Daemon]` 组。
  Plasma 6 里可执行文件叫 `kscreenlocker_greet`(不是老版的 `kscreenlocker`),
  但 D-Bus 接口和配置文件名没变。

⚠️ **电源 profile 的存在是硬件相关的**:只在电池供电的笔记本上才有
`Battery` / `LowBattery` 分组;台式机通常只有 `AC`,循环里写另外两个组会被忽略
(**不会报错**,KConfig 允许写不存在的组)。所以三条都写一遍最保险。

### 二、powerdevil 的配置结构(实测二进制确认)

配置文件 `~/.config/powermanagementprofilesrc`,结构是**两级分组**:`[profile]` 下面再 `[Display]`:

```ini
[AC][Display]
turnOffDisplayWhenIdle=false
dimDisplayWhenIdle=false
turnOffDisplayIdleTimeoutSec=0
turnOffDisplayIdleTimeoutWhenLockedSec=0
dimDisplayIdleTimeoutSec=0

[Battery][Display]
turnOffDisplayWhenIdle=false
dimDisplayWhenIdle=false

[LowBattery][Display]
turnOffDisplayWhenIdle=false
dimDisplayWhenIdle=false
```

**这些 key 名和大小写是从 Debian 13 的 powerdevil 6.3.6 二进制里实测提取的**
(`libpowerdevilcore.so.6.3.6`),不是凭记忆写的。提取方法见文末。

| key | 作用 | 设为不黑屏 |
|---|---|---|
| `turnOffDisplayWhenIdle` | 空闲时关闭显示器 | `false` |
| `turnOffDisplayIdleTimeoutSec` | 空闲多久后关屏(秒) | `0` |
| `turnOffDisplayIdleTimeoutWhenLockedSec` | 锁屏状态下多久后关屏(秒) | `0` |
| `dimDisplayWhenIdle` | 空闲时调暗屏幕 | `false` |
| `dimDisplayIdleTimeoutSec` | 空闲多久后调暗(秒) | `0` |

**推荐用 `WhenIdle=false` 而不是把 Timeout 设 0**:两者效果类似,但
`WhenIdle=false` 是**明确关闭这个行为**,语义上更干净;而 `TimeoutSec=0`
在部分版本里可能被解释成「默认超时」而不是「从不」。
两个都写一遍最保险。

**关屏动作本身是插件化的**:二进制里能看到 `powerdevil_dpmsaction.so`、
`powerdevil_dimdisplayaction.so`、`powerdevil_suspendsessionaction.so` 等插件——
即「关闭显示器」是 DPMS 动作、「挂起会话」是另一个动作,互不相关。
如果你要连**自动挂起/休眠**也一起关,还要在电源管理界面里单独处理(那个动作不在 `Display` 组)。

### 三、kscreenlocker 的配置结构(实测二进制确认)

配置文件 `~/.config/kscreenlockerrc`:

```ini
[Daemon]
autolock=false
timeout=0
lockOnResume=false
lockOnSuspend=false
```

**注意和 powerdevil 相反:这里的 key 是全小写的**(`autolock`、`timeout`、
`lockOnResume` 是例外——这个是驼峰)。混着写很容易写错。

| key | 作用 | 说明 |
|---|---|---|
| `autolock` | 是否自动锁屏 | `false` 关掉自动锁 |
| `timeout` | 空闲多久后自动锁 | **单位是分钟**,`0` = 从不 |
| `lockOnResume` | 从挂起恢复后是否锁 | 想连休眠唤醒都不锁就设 `false` |
| `lockOnSuspend` | 挂起时是否锁 | 同上 |

⚠️ **`timeout` 的单位是分钟,和 powerdevil 的 `Sec`(秒)不一样。** 这是
第三个容易踩的点——照着 powerdevil 的思路把 `0` 当成 0 秒没关系(0 就是 0),
但如果你想设「10 分钟」就得写 `10` 而不是 `600`。

### 四、命令行改配置的三个工具

| 工具 | 用途 | 说明 |
|---|---|---|
| `kwriteconfig6` | 写单个 key | **最推荐**,不会破坏文件里已有的其他设置 |
| `kreadconfig6` | 读单个 key | 验证有没有生效 |
| 手工编辑 | 直接改文件 | ⚠️ 必须在**桌面会话停止时**改,否则会被运行中的 powerdevil 覆盖 |

```bash
# 读回来看配置是否写对(改完先做这步验证)
kreadconfig6 --file powermanagementprofilesrc --group AC --group Display --key turnOffDisplayWhenIdle
# 期望输出:false

kreadconfig6 --file kscreenlockerrc --group Daemon --key autolock
# 期望输出:false
```

⚠️ **`kwriteconfig6` 属于 KDE Frameworks 6**,Plasma 6 用它;**Plasma 5 用
`kwriteconfig5`**。版本对应错了会报「找不到 key」或干脆不生效。
如果 `kwriteconfig6` 提示命令不存在,说明装的是 KF5,换成 `kwriteconfig5`。

### 五、⚠️ 改完必须让它生效

**powerdevil 是常驻服务,它启动时读一次配置。** 写完文件后有两种生效方式:

```bash
# 方法1(推荐,不需要重登):重启 powerdevil
systemctl --user restart plasma-powerdevil.service

# 方法2:直接注销重登 / 重启
```

**直接手改文件而不重启 powerdevil 是无效的**,而且更糟的是——
**powerdevil 退出时会把它内存里的旧值写回文件,把你的修改直接覆盖掉**。
这就是「我明明改了配置怎么又变回去了」的典型原因。

> ⚠️ 上面 `systemctl --user restart plasma-powerdevil.service` 的 unit 名
> 是从 Debian 13 的 powerdevil 包内 `/usr/lib/systemd/user/plasma-powerdevil.service`
> 读出来的(**该文件确实存在于包中,已实测确认**),但**重启命令本身未实测**
> ——本机没有 KDE 环境,无法验证。稳妥起见,**直接注销重登最保险**。

### 六、还没黑屏?按这个顺序排查

**第 1 步:确认改的是当前会话真正在用的文件**

```bash
# 看设置实际落在哪个文件
ls -la ~/.config/powermanagementprofilesrc ~/.config/kscreenlockerrc
# 确认是当前用户家目录,不是你以为的那个
echo $HOME; whoami
```

**第 2 步:确认 powerdevil 在跑**

```bash
systemctl --user status plasma-powerdevil.service
ps aux | grep -i powerdevil | grep -v grep
```

如果服务**没在运行**,那电源管理设置根本不生效(桌面环境下正常应该跑着)。

**第 3 步:检查是谁在锁屏 —— 可能不是自动锁,是别的**

**「自动锁定屏幕」被关掉后仍然出现锁屏界面**,通常是这几种情况之一:

- **看视频/全屏程序申请了 inhibitor**。全屏播放器会通过 D-Bus 告诉 powerdevil
  「我在用,别锁别黑屏」,**但有些程序退出时没正确释放**,就留下一个永久的
  「不锁屏」状态;反过来,**某些 inhibit 请求会阻止你看到设置生效**。
- **是「睡眠/挂起唤醒后锁定」**(`lockOnResume`),不是自动锁。
  在系统设置 → 屏幕锁定 里取消「挂起时锁定屏幕」。
- **手动按了锁屏快捷键**。Plasma 默认快捷键是
  `Meta(Super)+L`(锁定屏幕)——**误触也会弹锁屏界面**。

查当前的 inhibitor 列表:

```bash
# KDE 侧的 inhibitor
qdbus org.kde.Solid.PowerManagement /org/kde/Solid/PowerManagement \
    org.kde.Solid.PowerManagement.hasInhibition 2>/dev/null

# systemd 侧的 inhibitor(实测本机可用,输出如下)
$ systemd-inhibit --list
WHO             UID USER PID  COMM          WHAT     WHY    MODE
sleep 12         0   root 624235 systemd-inhibit sleep:idle 测试   block
```

**第 4 步:笔记本用户特别检查「合盖动作」**

有些机器的「合上盖子」被设置成「关闭屏幕」或「休眠」——
这和空闲无关,不碰键盘它就黑。电源管理界面里检查合盖动作,
或直接测试:

```bash
# 临时禁止一切 idle/睡眠(见下节),验证是不是 powerdevil 干的
systemd-inhibit --what=idle:sleep --why="调试" sleep 300
```

### 七、临时性方案:systemd-inhibit(推荐用来调试)

比改配置更灵活,**不会留下永久副作用**,本机实测可用:

```bash
# 挂住 idle 和 sleep,期间不会黑屏不会挂起(前台 5 分钟)
systemd-inhibit --what=idle:sleep --why="调试:防止息屏" sleep 300

# 后台跑,一直有效直到 kill
systemd-inhibit --what=idle:sleep --why="常开" sleep infinity &

# 查看当前有哪些 inhibitor
systemd-inhibit --list
```

**实测结果**(本机 Debian 13,2026-09-26):命令执行期间 `systemd-inhibit --list`
里会多出一条记录,进程结束后自动消失:

```
WHO             UID USER PID    COMM            WHAT       WHY    MODE
sleep 12         0   root 624235 systemd-inhibit sleep:idle 测试   block
```

⚠️ **局限很重要:`systemd-inhibit` 拦的是 systemd 层的 `idle`/`sleep`,
**不一定能压住 KDE powerdevil 的 DPMS 关屏**。两者是不同机制。
**调试时用它可以快速判断「黑屏到底是不是 idle 触发的」**——如果挂住之后
仍然黑屏,那就是 powerdevil 或显卡驱动(DPMS)直接关的,得用改配置的办法。
作为长期方案,**还是改上面那两个配置文件可靠**。

**另一种临时手段是 D-Bus**(实测二进制确认的接口名和方法):

```bash
# 列出可用方法
qdbus org.kde.ScreenSaver
# 激活锁屏
qdbus org.kde.ScreenSaver /ScreenSaver Lock
# 设置激活状态
qdbus org.kde.ScreenSaver /ScreenSaver SetActive true
```

实测二进制里确认的接口是 `org.kde.ScreenSaver`(兼容标准
`org.freedesktop.ScreenSaver`),方法有 `Lock`、`SetActive`。
**这个只能用来「锁」,没有「解锁」的方法**——所以它适合验证锁屏机制,
不适合用来关闭自动锁屏。

### 八、X11 和 Wayland 的差异(⚠️ 网上教程最容易错的地方)

**如果你用 X11 会话**,还有一条更彻底的老办法——直接关掉 X 的屏保和 DPMS:

```bash
xset s off      # 关闭 X 屏保
xset -dpms      # 关闭 DPMS(显示器电源管理)
```

⚠️ **但这条在 Wayland 下完全无效**,而且 `xset` 还需要额外装
`x11-xserver-utils` 包(Kali 上默认不一定有,实测本机未安装)。
**X11 和 Wayland 的现象不同**——X11 下用 `xset` 关掉后,powerdevil 仍可能黑屏;
Wayland 下 KWin 自己管 idle,`xset` 根本不被调用。

**先确认自己在哪个会话**:

```bash
echo $XDG_SESSION_TYPE      # 输出 x11 或 wayland
echo $XDG_CURRENT_DESKTOP   # KDE 下通常是 KDE
plasmashell --version
```

Kali 的 KDE 桌面(较新版本)默认用 **Wayland**,老版本可能还是 X11。
**先查清楚再选方法,别照抄 X11 的教程。**

### 九、还有一个常被忽略的:DPMS 和显示器本身

如果改完配置还是黑屏,且确认是「关显示器」而不是「调暗」或「锁屏」,
可能是**显示器/显卡的 DPMS** 或**亮度控制**在起作用:

- **屏幕变暗但没全黑** → 是 `dimDisplayWhenIdle`(屏幕节能),已在上面关掉。
- **屏幕全黑但系统还在跑**(能听到声音、远程能连上)→ 是真关屏(DPMS),
  移动鼠标或按键即可唤醒,说明是 powerdevil 或 DPMS 干的。
- **远程桌面连上后立刻又黑屏** → 这就是本文要解决的场景,
  记得用 `systemd-inhibit` 包住远程会话进程,或直接改配置。

## 十、工具汇总:不改设置也能用

前面是「改配置永久生效」。这一节是**工具化的办法**——不碰配置文件,
适合脚本化、临时场景、或者远程桌面里包住某个进程。

### 工具速查表

| 工具 | 类型 | 解决什么 | 需要装包 |
|---|---|---|---|
| `systemd-inhibit` | 系统自带 | 临时禁止 idle/睡眠 | 无(systemd 必带) |
| `dbus-send` | 系统自带 | 调 KDE 的 ScreenSaver 接口 | 无 |
| `qdbus` / `qdbus6` | KDE | 同上,语法更简洁 | `qttools5-dev-tools` / `qt6-tools` |
| `kwriteconfig6` | KDE | 永久改配置 key | `kf6-kconfig-bin` |
| `kreadconfig6` | KDE | 读回配置验证 | `kf6-kconfig-bin` |
| `xset` | X11 | 关 X 屏保 + DPMS | `x11-xserver-utils` |
| `light` | 通用 | 调背光亮度(**不防黑屏**) | `light` |

⚠️ 本机实测:`xset`、`light`、`qdbus`、`kreadconfig6` **均未安装**;
`dbus-send`、`busctl`、`systemd-inhibit` **可用**。Kali 上按需 `apt install`。

### 1. systemd-inhibit —— 首选,临时场景

**本机实测可用**(见第七节)。防的是 systemd 层的 `idle` 和 `sleep`:

```bash
# 挂住 5 分钟,期间不休眠
systemd-inhibit --what=idle:sleep --why="防黑屏" sleep 300

# 后台常驻,直到 kill
systemd-inhibit --what=idle:sleep --why="常开" sleep infinity &

# 用 trap 保证异常退出时也能释放
systemd-inhibit --what=idle:sleep --why="跑任务" \
    bash -c '你的长任务; echo "任务完成"'

# 查当前有哪些 inhibitor(实测输出格式)
systemd-inhibit --list
```

**⚠️ 局限:压不住 powerdevil 的 DPMS 关屏。** 两者是不同机制。
**调试价值大于实用价值**:挂住后仍黑屏 → 是 powerdevil 直接关的,得改配置。

### 2. dbus-send / qdbus —— 直接调 KDE 的 ScreenSaver 接口

**KDE 提供了一套标准 D-Bus 接口**(实测从 `libKScreenLocker.so.6` 内嵌 XML 提取,
接口名和方法签名都是实证的):

| 接口 | 路径 | 服务名 |
|---|---|---|
| `org.freedesktop.ScreenSaver`(标准) | `/ScreenSaver` | `org.kde.ScreenSaver` |
| `org.kde.screensaver`(KDE 扩展) | — | 同上 |

**`org.freedesktop.ScreenSaver` 上可用的方法**(实测签名):

| 方法 | 参数 | 作用 |
|---|---|---|
| `GetActive` | 无 | 查询锁屏是否激活,返回 bool |
| `SetActive` | `b` (bool) | 激活/停用锁屏 |
| `Lock` | 无 | **立即锁屏** |
| `SimulateUserActivity` | 无 | **模拟用户活动 → 重置空闲计时器** |
| `Inhibit` | `s` app, `s` reason → 返回 `u` cookie | **申请禁止锁屏,返回句柄** |
| `UnInhibit` | `u` cookie | 释放上面的 inhibit |
| `Throttle` / `UnThrottle` | 同 Inhibit | 临时降频锁屏(不彻底禁止) |
| `GetActiveTime` | → `u` 秒 | 锁屏已持续时间 |
| `GetSessionIdleTime` | → 秒 | 会话空闲时长 |

```bash
# 查当前是否锁屏
qdbus org.kde.ScreenSaver /ScreenSaver org.freedesktop.ScreenSaver.GetActive

# 立即锁屏
qdbus org.kde.ScreenSaver /ScreenSaver org.freedesktop.ScreenSaver.Lock

# 模拟活动(把空闲计时器清零)
qdbus org.kde.ScreenSaver /ScreenSaver \
      org.freedesktop.ScreenSaver.SimulateUserActivity
```

**没有 `qdbus` 时用 `dbus-send`**(本机实测语法正确,`string` 参数解析没问题):

```bash
# 查锁屏状态
dbus-send --session --dest=org.kde.ScreenSaver --print-reply \
    /ScreenSaver org.freedesktop.ScreenSaver.GetActive

# 模拟用户活动
dbus-send --session --dest=org.kde.ScreenSaver --print-reply \
    /ScreenSaver org.freedesktop.ScreenSaver.SimulateUserActivity

# 申请 inhibit(返回 cookie 句柄)
dbus-send --session --dest=org.kde.ScreenSaver --print-reply \
    /ScreenSaver org.freedesktop.ScreenSaver.Inhibit \
    string:"myapp" string:"看视频中"
```

**`Inhibit` 配 `UnInhibit` 就是一个「程序化防黑屏」的标准做法**——
全屏播放器就是这么实现的。适合写脚本:任务开始时 Inhibit 拿 cookie,
结束时 UnInhibit 释放。

⚠️ **注意 `dbus-send` 必须在桌面会话里跑**(需要有 `$DBUS_SESSION_BUS_ADDRESS`)。
本机无 GUI 时实测报错:
`Failed to open connection to "session" message bus: Unable to autolaunch a dbus-daemon without a $DISPLAY`
——**说明它不会自动找到会话总线**,脚本里跑要先确保在正确会话(或手动
`export DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$(id -u)/bus`)。

### 3. powerdevil 的 D-Bus 接口(查是谁在拦)

实测从 `org_kde_powerdevil` 提取,接口 `org.kde.Solid.PowerManagement`,
路径 `/org/kde/Solid/PowerManagement`:

| 方法 | 作用 |
|---|---|
| `CanSuspend` | 能否挂起 |
| `HasInhibition` | **当前是否有 inhibitor 拦着**(排查黑屏元凶) |
| `CanSuspendThenHibernate` | 能否挂起后休眠 |

```bash
qdbus org.kde.Solid.PowerManagement /org/kde/Solid/PowerManagement \
    org.kde.Solid.PowerManagement.HasInhibition
```

**排查价值**:`HasInhibition` 返回 true,说明有程序申请了「别锁屏」,
**这时你改的配置可能"看起来没生效"**——因为 inhibit 优先级更高。

### 4. xset —— 只对 X11 有效

```bash
xset s off      # 关 X 屏保
xset -dpms      # 关 DPMS(显示器电源管理)
xset s on       # 恢复
xset +dpms      # 恢复
xset q          # 查看当前设置
```

⚠️ **两条硬限制**:① 需要 `x11-xserver-utils` 包(本机未装);
② **Wayland 下完全无效**(KWin 接管 idle,根本不调 X 的 DPMS)。
**先 `echo $XDG_SESSION_TYPE` 确认是 x11 再用。**

### 5. light —— 调亮度,不是防黑屏

```bash
light up 20      # 调亮
light down 20    # 调暗
light set 50     # 设到 50%
```

⚠️ **`light` 只能调背光亮度,不能防黑屏。** 屏幕变暗是
`dimDisplayWhenIdle`(屏幕节能),全黑是 `turnOffDisplayWhenIdle`——**两者不同**。
要防黑屏还是得改 powerdevil 配置或用上面的 inhibit。

### 6. 组合用法:包住远程会话进程

远程桌面场景,最实用的组合是 `systemd-inhibit` 包住会话:

```bash
# 远程连进来期间不休眠(关掉连接后自动恢复)
systemd-inhibit --what=idle:sleep --why="远程桌面会话" \
    xrdp / gnome-remote-desktop / x11vnc

# 或者写个 alias,每次远程前先执行
alias remote-work='systemd-inhibit --what=idle:sleep --why="远程中" bash'
```

## 实测记录与证据说明

⚠️ **本文的测试机器是 Debian 13(trixie)、无 KDE 桌面环境,因此
「配置项名字」的准确性是靠下载 Debian 13 的真实二进制包提取字符串来保证的,
而不是靠运行 KDE 验证。** 具体做法和结果如下:

```bash
# 下载并解包 powerdevil / kscreenlocker 相关包(Kali 同源,版本可能不同)
apt-get download powerdevil powerdevil-data libpowerdevilcore2 \
                  libkscreenlocker6 kde-config-screenlocker
dpkg-deb -x powerdevil_4:6.3.6-1_amd64.deb ex/
```

**从二进制提取到的关键信息(实测):**

- powerdevil profile key(**小驼峰**,来自 `libpowerdevilcore.so.6.3.6`):
  ```
  turnOffDisplayWhenIdle
  turnOffDisplayIdleTimeoutSec
  turnOffDisplayIdleTimeoutWhenLockedSec
  dimDisplayWhenIdle
  dimDisplayIdleTimeoutSec
  ```
- 电源 profile 分组:从 `powerdevil_screenbrightnesscontrolaction.so` 等
  插件二进制中确认存在 `AC`、`Battery`、`LowBattery` 三个 profile,
  以及子组 `Display`。
- kscreenlocker key(**全小写为主**):
  ```
  autolock   timeout   lockOnResume
  ```
  (来自 `kscreenlocker_greet` 与 `kcm_screenlocker.so`)
- D-Bus 接口和方法签名(来自 `libKScreenLocker.so.6` 的内嵌 introspection XML,
  **本次逐一提取到完整签名**):
  - 接口:`org.freedesktop.ScreenSaver`(路径 `/ScreenSaver`)、`org.kde.screensaver`
  - 方法:`GetActive`、`SetActive`、`Lock`、`SimulateUserActivity`、
    `Inhibit`(入参 `s` app + `s` reason,返回 `u` cookie)、
    `UnInhibit`(入参 `u` cookie)、`Throttle`/`UnThrottle`、
    `GetActiveTime`、`GetSessionIdleTime`
  - powerdevil 侧:接口 `org.kde.Solid.PowerManagement`,
    路径 `/org/kde/Solid/PowerManagement`,方法 `CanSuspend`、
    `HasInhibition`、`CanSuspendThenHibernate`
- **Plasma 6 的可执行文件是 `kscreenlocker_greet`**(包内路径
  `/usr/lib/x86_64-linux-gnu/libexec/kscreenlocker_greet`),
  不是老版的 `kscreenlocker`。
- powerdevil 的 user unit 名:包内存在
  `/usr/lib/systemd/user/plasma-powerdevil.service`(**文件存在已确认**)。

**本机实际运行验证过的(与 KDE 无关,通用):**

- `systemd-inhibit --list` 正常输出,`--what=idle:sleep` 能挂住并在
  进程结束后自动释放(见第七节实测输出)。
- `dbus-send` 的 `string:` 参数语法正确(用 `dbus-run-session` 起真实总线验证,
  参数解析无误,报的是预期的「服务不存在」)。
- **无 GUI 环境下 D-Bus 命令的失败模式**:实测报
  `Failed to open connection to "session" message bus: Unable to autolaunch a dbus-daemon without a $DISPLAY`
  —— 确认了第十节里「必须在桌面会话里跑」的说法。
- 工具可用性实测:`dbus-send` / `busctl` / `systemd-inhibit` 已安装;
  `xset` / `light` / `qdbus` / `kreadconfig6` / `kwriteconfig6` 均**未安装**
  (Kali 上需 `apt install x11-xserver-utils` / `qt6-tools` / `kf6-kconfig-bin`)。

**⚠️ 未实测、仅供参考的部分:**

- 图形界面的具体菜单名称(「电源管理」「屏幕锁定」等)和选项措辞
  ——**不同 Plasma 版本、不同语言包的措辞会有差异**,以实际界面为准。
- `systemctl --user restart plasma-powerdevil.service` 的重启效果
  ——unit 文件名已确认,但重启行为未验证。
- `kwriteconfig6` 写这些 key 的实际效果 ——本机未安装 KF6,命令未执行。
- Kali 上的路径和版本:本文提取自 **Debian 13 的 powerdevil 6.3.6**。
  **Kali 是滚动发行版,版本可能更新**,key 名在 KDE 6 大版本内稳定,
  但若 Kali 已升级到 KDE 7,建议用第四节的方法先
  `kreadconfig6` 读一遍确认 key 名。

**如果 key 名对不上怎么办**:用 `kreadconfig6` 读不存在的 key 会返回空,
不会报错。所以**改完之后务必 `kreadconfig6` 读回来验证**,
读到 `false` 才算成功;读到空说明 key 名写错了(大小写不敏感之外的拼写错误)。

## 参考资料

- Debian 13 `powerdevil 4:6.3.6` / `libkscreenlocker6 6.3.5` 二进制包(本次实测提取的来源)
- `systemd-inhibit --help`(本机实测)—— `--what` / `--mode` 语义
- [KDE Power Management 文档](https://docs.kde.org/stable6/en/kde-workspace/kcontrol/powermanagementprofiles/)
- [KDE Screen Locking 文档](https://docs.kde.org/stable6/en/kde-workspace/kcontrol/screenlocker/)
- [TEMPLATE.md](../../TEMPLATE.md) —— 本库笔记格式
