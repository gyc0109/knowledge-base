---
title: KDE 登录界面允许 root 直接登录：SDDM 的 MinimumUid 配置与隐患
date: 2026-11-17
category: tech/linux
tags: [KDE, SDDM, root, 登录, Debian]
status: resolved
---

## 问题

Debian 13 装 KDE Plasma 后，登录界面（SDDM）里只有普通用户，想直接以 root 登录桌面却找不到入口，手动输入 `root` 也可能被拒。怎么让 root 出现在登录界面并直接登录？

## 结论

SDDM 按 UID 范围过滤用户列表，默认 `MinimumUid=1000`，root 的 UID 是 0 所以被隐藏。把 `MinimumUid` 改成 0 即可让 root 出现在登录界面；Debian 的 PAM 侧默认不拦 root，所以这一个配置就够了。

## 详细分析

### 一、为什么 root 不在登录界面

SDDM 的 greeter（Breeze 主题）列出的是「UID 在 `MinimumUid` ~ `MaximumUid` 之间」的系统用户，默认值是 `1000 ~ 65000`——这是给「普通用户」划的范围，root（UID 0）和系统账户（daemon、bin 等 UID < 1000）都被排除在外。

这是**显示层**的过滤，不是 PAM 拒绝：手动输入 `root` 走的是另一条路径（greeter 允许「输入任意用户名」时），能走到 PAM 就能登录。两种现象要分清：

- 手动输入 root 能登录 → 只有显示层过滤，改一处即可
- 手动输入也报错 → 显示层 + PAM 都要查（Debian 默认不拦，多见于自己改过 `/etc/pam.d/sddm` 的机器）

### 二、修改方法

```bash
sudo mkdir -p /etc/sddm.conf.d
sudo tee /etc/sddm.conf.d/50-root-login.conf >/dev/null <<'EOF'
[Users]
MinimumUid=0
EOF
```

然后**注销**（或 `systemctl restart sddm`，注意这会杀掉当前会话），登录界面就会出现 root。

配置文件放 `/etc/sddm.conf.d/` 而不是直接写 `/etc/sddm.conf`，是因为 SDDM 按目录合并配置、后读的覆盖先读的，`50-` 前缀保证优先级可控，包升级时也不会被 `/etc/sddm.conf` 的历史内容干扰。

### 三、前提与边界

- **root 必须已设密码**。安装时设了 root 密码的机器直接可用；用 `sudo passwd root` 可以后补。
- 手动输入用户名的入口：登录界面点用户头像，如果列表为空或提供了「其他用户」入口，可直接输 `root`。
- 锁屏解锁同样走 PAM，root 登录后锁屏，解回来不需要额外配置。

### 四、为什么一般不建议这么做

root 跑整个桌面环境的实际风险不是「被黑」，而是**自己**：文件管理器、编辑器、设置面板全部以 root 运行，一次误操作就是系统级的，没有 sudo 的确认环节兜底；且 root 的 Qt/KDE 配置会写进 `/root/.config`，和系统级配置混在一起。

更稳的替代：

- 日常用普通用户，管理动作 `sudo` 或 `pkexec` 单条提权
- 需要图形界面跑 root 程序时，`kdesu 程序名`（kde-cli-tools 提供）只对那一个程序提权

如果确实要开，建议只在维护用的工作站上开，服务器类机器保持 root 只能 SSH/控制台进入。

## 参考资料

- [SDDM 官方 wiki：Configuration（Users 段的 MinimumUid/MaximumUid）](https://github.com/sddm/sddm/wiki/Configuration)
- [KDE Plasma 设置不息屏不锁屏](2026-09-26-KDE-Plasma-设置不息屏不锁屏.md)

## 一句话总结

root 进不了 KDE 登录界面是 SDDM 用 `MinimumUid=1000` 做的显示层过滤，一行 `MinimumUid=0` 就能放开；但 root 桌面没有 sudo 的确认兜底，能不开就不开。
