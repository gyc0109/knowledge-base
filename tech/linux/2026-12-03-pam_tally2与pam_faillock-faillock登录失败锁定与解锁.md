---
title: pam_tally2 与 pam_faillock/faillock 是什么：登录失败计数、账号锁定、查看与解锁的两代 PAM 模块
date: 2026-12-03
category: tech/linux
tags: [PAM, pam_faillock, pam_tally2, faillock, 账号锁定, 登录失败, sshd, 安全]
status: resolved
---

## 问题

在 `/etc/pam.d/` 里看到 `pam_tally2.so` 或 `pam_faillock.so`，或者登录时被告知
「账号已被锁定」，但不清楚：

- 这两个模块各是干什么的，为什么会有两套？
- `pam_faillock` 和 `faillock` 是同一个东西吗？
- 失败几次会锁、锁多久、记录存在哪、重启后还在不在？
- 账号被锁之后，除了等，还能怎么解？

## 结论

**它们是同一件事的两代实现：连续输错密码 N 次后，暂时拒绝这个用户登录。**
不是防火墙、不是改 `/etc/shadow`，而是在 PAM 认证流程里加了一道「失败计数 + 闸门」。

| | `pam_tally2`（旧） | `pam_faillock`（新） |
| --- | --- | --- |
| 状态 | 1.4.0 起弃用，**1.5.0 已删除** | 当前方案，新系统只有它 |
| 模块文件 | `pam_tally2.so` | `pam_faillock.so` |
| 命令行工具 | `pam_tally2`（与模块同名） | **`faillock`**（模块叫 pam_faillock，命令叫 faillock） |
| 失败记录 | `/var/log/tallylog`，全库一个二进制文件 | `/var/run/faillock/<用户名>`，每用户一个文件 |
| 重启后 | 记录保留 | **默认丢失**（`/run` 是 tmpfs） |
| PAM 栈写法 | 一条 `auth` + 一条 `account` | 拆成 `preauth` / `authfail` / `authsucc` 多次调用 |
| 参数配置 | 写在 `/etc/pam.d/*` 的模块行里 | 集中在 `/etc/security/faillock.conf` |
| 默认自动解锁 | 不写 `unlock_time` 就一直锁到管理员重置 | `unlock_time=600` 秒 |
| root 会不会被锁 | 默认不会，`even_deny_root` 才锁 | 默认不会，`even_deny_root` 才锁 |

三条最实用的结论：

```bash
# 看某人的失败记录
faillock --user alice

# 解锁（清空计数）
sudo faillock --user alice --reset

# 看这套机制到底启用了没有
grep -rn pam_faillock /etc/pam.d/
```

⚠️ **装了模块不等于启用。** 模块文件在，只是「可用」；只有当某个服务的 PAM 栈
（`/etc/pam.d/sshd`、`common-auth` 等）真的引用了它，才会开始计数。
Debian 13 的默认 `common-auth` 里就没有 `pam_faillock`。

⚠️ **这里的「锁」不是 `passwd -l`。** `/etc/shadow` 里的密码字段不变，
`passwd -S alice` 照样显示 `P`。用 `passwd -u` 解不开，只能 `faillock --reset`
或者等 `unlock_time` 到期。

## 详细分析

### 一、PAM 是什么，这两个模块插在认证流程的哪一步

下图展示各服务的模块链如何按四个阶段执行，以及 `pam_faillock` 插在 `auth` 与 `account` 两个阶段。

```mermaid
flowchart LR
    S["服务 sshd / login / su / sudo / gdm"] --> F["/etc/pam.d/服务名 模块链"]
    F --> A["auth 阶段 验证你是谁"]
    F --> AC["account 阶段 验证现在是否允许登录"]
    F --> PW["password 阶段 改密码"]
    F --> SE["session 阶段 登录后动作"]
    A --> M["pam_unix.so 与 pam_faillock.so"]
    AC --> M
```

PAM（Pluggable Authentication Modules）把「认证」拆成一条可配置的模块链，
每个服务（`sshd`、`login`、`su`、`sudo`、`gdm`）在 `/etc/pam.d/<服务名>` 里
各有一条链。链按四个阶段执行：

| 阶段 | 管什么 | 典型模块 |
| --- | --- | --- |
| `auth` | 验证「你是谁」 | `pam_unix.so`（查密码）、`pam_faillock.so` |
| `account` | 验证「你现在允许登录吗」 | `pam_unix.so`、`pam_faillock.so` |
| `password` | 改密码 | `pam_unix.so` |
| `session` | 登录后要做什么 | `pam_systemd.so`、`pam_limits.so` |

`pam_tally2` 和 `pam_faillock` 都只做两件事：

1. 在 `auth` 阶段检查该用户的失败次数是否超限，超了就返回 `PAM_AUTH_ERR`；
2. 在认证失败/成功后，更新失败计数。

它们**不是守护进程**，没有服务要重启。改完配置，下一次认证就生效；
已经登录的会话不受影响。

### 二、pam_tally2：第一代方案

`pam_tally2` 把每个用户的失败次数写进一个二进制文件 `/var/log/tallylog`，
模块和命令行工具同名。典型配置长这样：

```pam
# /etc/pam.d/system-auth（RHEL 7 风格）
auth    required    pam_tally2.so deny=4 even_deny_root unlock_time=1200
account required    pam_tally2.so
```

参数含义：

| 参数 | 作用 |
| --- | --- |
| `deny=n` | 失败次数**超过** n 就拒绝，即第 n+1 次开始被挡 |
| `unlock_time=n` | 锁定 n 秒后自动恢复；**不写就一直锁到管理员重置** |
| `lock_time=n` | 每次失败后无条件拒绝 n 秒（和 `unlock_time` 不是一回事） |
| `even_deny_root` | 连 root 也锁 |
| `root_unlock_time=n` | root 的单独解锁时间，隐含 `even_deny_root` |
| `magic_root` | 调用方 uid=0 时**不改计数**（给 `su` 这类用户发起的服务用），不是「root 不锁」 |
| `file=/path` | 换计数文件，默认 `/var/log/tallylog` |

查看和重置：

```bash
pam_tally2 --user alice              # 看失败记录
pam_tally2 --user alice --reset      # 清零
pam_tally2 --reset                   # 清所有人的
```

**它已经退出历史舞台。** Linux-PAM 1.4.0 起默认不再编译，1.5.0 正式删除，
官方 NEWS 写得很直接：

> Removed deprecated pam_tally and pam_tally2 modules, use pam_faillock instead.

所以在新系统上看到旧文档让你改 `pam_tally2.so`，先确认模块文件还在不在：

```bash
ls /usr/lib/x86_64-linux-gnu/security/pam_tally2.so    # Debian 系路径
ls /usr/lib64/security/pam_tally2.so                   # RHEL 系路径
```

不存在就说明这套系统只能上 `pam_faillock`。

### 三、pam_faillock：为什么拆成 preauth / authfail / authsucc

下图把一次登录在 PAM 栈里的分支画出来：`preauth` 先查计数、`pam_unix` 校验密码、成功走 `authsucc` 清零、失败走 `authfail` 记一条。

```mermaid
flowchart TD
    A["一次登录尝试"] --> B{"preauth 检查有效失败次数是否超过 deny"}
    B -->|"是"| C["直接拒绝 不再校验密码"]
    B -->|"否"| D["pam_unix.so 校验密码"]
    D -->|"成功"| E["配了 authsucc 时清空该用户失败记录"]
    D -->|"失败"| F["authfail 记一次失败"]
    F -->|"再次尝试"| A
    C -->|"到达 unlock_time"| H["恢复为可登录"]
    C -->|"执行 faillock --reset"| H
```

`pam_faillock` 做的是同一件事，但 PAM 的栈式执行决定了它没法像 `pam_tally2`
那样「一条 `auth required` 全包」——一个模块在密码校验之前执行时，
根本不知道这次认证最后成不成功。所以它按位置拆成三种角色：

| 角色 | 放在哪 | 做什么 |
| --- | --- | --- |
| `preauth` | 密码校验**之前** | 查计数，已锁定就直接拒绝（可选，但能提前告诉用户） |
| `authfail` | 密码校验**失败**时 | 记一次失败 |
| `authsucc` | 密码校验**成功**时 | 清空该用户的失败记录；不配它就分不清「连续失败」和「累计失败」 |

典型栈（来自 `man pam_faillock`，结构示意）：

```pam
auth    required                    pam_faillock.so preauth
auth    sufficient                  pam_unix.so
auth    [default=die]               pam_faillock.so authfail
auth    required                    pam_deny.so
account required                    pam_faillock.so
```

`account` 那一行同样重要：它让「已锁定」在 `account` 阶段也被强制执行。
否则有些服务不做密码认证（比如 SSH 公钥登录），就绕过了 `auth` 阶段的检查。

⚠️ **往 Debian 的 `common-auth` 里插时，`success=N` 的跳转数要重算。**
PAM 的 `[success=N]` 是「跳过后面 N 个模块」，多插一行 `authfail` 就要把原来的
`success=1` 改成 `success=2`，否则成功路径会撞上 `pam_deny.so`。
改之前先备份，并留一个已登录的 root 会话——配置写错会把自己锁在门外。

#### 参数集中在 `/etc/security/faillock.conf`

新版本推荐把参数写在配置文件里，PAM 行只保留 `preauth` / `authfail`：

```ini
# /etc/security/faillock.conf
deny = 3
fail_interval = 900
unlock_time = 600
# even_deny_root
# root_unlock_time = 900
# admin_group = wheel
# silent
# audit
```

| 参数 | 默认值 | 含义 |
| --- | --- | --- |
| `deny` | `3` | 失败次数**超过** n 就锁，即第 n+1 次尝试被拒 |
| `fail_interval` | `900` | 失败必须在最近 900 秒内发生才连续计数，更早的记录作废 |
| `unlock_time` | `600` | 锁 n 秒后自动恢复；`0` 表示永不自解，只能手工重置 |
| `even_deny_root` | 关 | root 也会被锁 |
| `root_unlock_time` | 同 `unlock_time` | root 单独的解锁时间，隐含 `even_deny_root` |
| `admin_group` | 未设 | 该组成员按 root 对待（`even_deny_root` / `root_unlock_time` 适用） |
| `dir` | `/var/run/faillock` | 计数文件目录 |
| `audit` | 关 | 用户不存在时也记录用户名到系统日志 |
| `silent` | 关 | 不向用户提示「账号被锁」，避免暴露账号是否存在 |

`faillock.conf` 出厂时几乎全是注释，注释里写的就是默认值，可以直接
`grep -n 'Default:' /etc/security/faillock.conf` 对照。

### 四、`faillock` 命令：看记录、解锁

模块叫 `pam_faillock.so`，命令行工具叫 `faillock`，两者不是一个东西：
前者被 PAM 调用，后者给人用。

```bash
$ faillock --user alice
alice:
When                Type  Source                                           Valid
2026-12-03 10:12:01 RHOST 203.0.113.9                                      V
2026-12-03 10:12:09 RHOST 203.0.113.9                                      V
2026-12-03 10:12:17 RHOST 203.0.113.9                                      V
```

四列的含义：

| 列 | 含义 |
| --- | --- |
| `When` | 失败发生的时间 |
| `Type` | 失败来源类型，`RHOST` = 远程（SSH），`TTY` = 本地终端，`SVC` = 服务名 |
| `Source` | 具体 IP 或终端名 |
| `Valid` | `V` = 仍在 `fail_interval` 内、还会计数；`I` = 已过期，下次不再计入 |

常用操作：

```bash
faillock                              # 看所有有记录的用户
faillock --user alice                 # 看单个用户
sudo faillock --user alice --reset    # 清零单个用户 → 立即解锁
sudo faillock --reset                 # 清零所有用户
faillock --dir /var/lib/faillock      # 指定非默认目录时
```

`pam_tally2` 的等价操作是 `pam_tally2 --user alice` 和
`pam_tally2 --user alice --reset`。

#### 记录文件在哪，重启后为什么好了

`pam_faillock` 每个用户一个文件：

```bash
$ ls -l /run/faillock/
-rw-rw---- 1 alice root 0 Dec  3 10:12 alice
```

默认目录 `/var/run/faillock` 指向 `/run/faillock`，而 `/run` 是 **tmpfs**，
所以**重启会清空所有失败计数**——这不是 bug，是默认设计。
「重启一下就能登录了」通常就是因为它。

要把计数持久化，在 `faillock.conf` 里指定一个磁盘目录：

```ini
dir = /var/lib/faillock
```

然后建目录并收紧权限（该目录**不能被普通用户写**，否则计数可被篡改）：

```bash
sudo install -d -m 0700 -o root -g root /var/lib/faillock
```

对比 `pam_tally2`：它的 `/var/log/tallylog` 在磁盘上，天然跨重启保留，
所以老方案里「重启解锁」不成立。

### 五、怎么确认启用了没有，以及在哪个文件里改

#### 1. 模块在不在

```bash
# Debian/Ubuntu
ls /usr/lib/x86_64-linux-gnu/security/pam_faillock.so
# RHEL/Fedora
ls /usr/lib64/security/pam_faillock.so
```

#### 2. PAM 栈里有没有引用

```bash
grep -rn 'pam_faillock\|pam_tally2' /etc/pam.d/
```

一条输出都没有 = 模块装了但没启用，失败多少次都不会锁。

#### 3. 各发行版的启用方式

**RHEL 8+** 用 `authselect` 管理，不手工改文件：

```bash
authselect current                        # 看当前 profile 和已启用的特性
sudo authselect enable-feature with-faillock
sudo authselect apply-changes
```

**Debian 系**没有现成的 `pam-auth-update` 配置档（Debian 13 的
`/usr/share/pam-configs/` 里没有 faillock），只能手工编辑
`/etc/pam.d/common-auth` 和 `/etc/pam.d/common-account`，
或者自己写一个 pam-configs 文件。手工改的要点：

- 先备份：`cp -a /etc/pam.d/common-auth{,.bak}`；
- 保留一个已登录的 root 终端，改完在**另一个**终端测试；
- 用一个一次性测试账号验证，不要拿自己的账号试；
- 确认成功路径和失败路径都能走通（正确密码能进、错误密码计数增加）。

#### 4. 安全地测试

```bash
# 用测试账号连错几次（注意别在 root 会话里操作）
ssh testuser@localhost

# 在另一个终端看计数
faillock --user testuser

# 验证锁定后正确密码也进不去
ssh testuser@localhost

# 解锁
sudo faillock --user testuser --reset
```

`pamtester` 可以直接对着某个 PAM 服务模拟认证，不用真的开 SSH：

```bash
pamtester login testuser authenticate
```

### 六、常见坑与边界

**「锁了」和「密码错了」要分清。** 被 faillock 锁定时，`preauth` 会直接返回失败，
有时提示 `Account locked due to N failed logins`；如果配了 `silent`，用户看到的
可能只是普通的 `Permission denied`。日志里才有真相：

```bash
journalctl -u ssh -u sshd -n 50 | grep -i faillock
grep -i faillock /var/log/auth.log        # Debian
grep -i faillock /var/log/secure          # RHEL
```

典型日志：

```
pam_faillock(sshd:auth): Consecutive login failures for user alice account temporarily locked
```

**`passwd -S` 显示 `P` 不代表没锁。** 这里的锁是 PAM 层的运行时闸门，
不写 `/etc/shadow`。`passwd -u`、`usermod -U` 都解不开。

**SSH 公钥登录的失败不计入。** 公钥认证由 `sshd` 自己完成，成功时不会调用
PAM 的 `auth` 阶段，所以「拿一堆错钥匙试」不会增加 faillock 计数。
反过来，如果 `account` 阶段配了 `pam_faillock.so`，账号处于锁定状态时，
**即使公钥正确也会被拒**——因为 `account` 阶段仍然会执行。

**只对引用了它的服务生效。** `sshd` 的栈里有，`sshd` 就受管；某个服务
（比如自定义的 PAM 应用）没引用，就不受管。排查时要确认「是哪个服务在拒绝」。

**`unlock_time=0` 是个陷阱。** 它表示永不自动解锁，只能人工 `faillock --reset`。
远程机器上把 root 也锁了（`even_deny_root`）又没留后路，就只能进救援模式。

**`deny` 是「超过 n」不是「达到 n」。** `deny=3` 时前 3 次失败只记录，
第 4 次尝试被拒绝。看日志时别把「3 条记录」和「已经锁了」画等号。

**`fail_interval` 决定「连续」的含义。** 默认 900 秒；隔了 20 分钟再错一次，
旧的失败记录已经过期（`Valid` 列变 `I`），不会叠加。

**成功一次会清零（前提是配了 `authsucc` 或 `account` 调用）。** 如果只配了
`authfail` 没配 `authsucc`，模块无法区分连续失败和非连续失败，计数会一直累积。

### 七、从 pam_tally2 迁移到 pam_faillock

1. 删掉 `/etc/pam.d/*` 里的 `pam_tally2.so` 行（`auth` 和 `account` 两处）。
2. 按新写法加入 `pam_faillock.so` 的 `preauth` / `authfail` / `account`。
3. 参数搬到 `/etc/security/faillock.conf`。
4. 旧的 `/var/log/tallylog` 不再有人读，可以直接删；迁移时所有计数归零，
   相当于给所有人解了锁——如果正有人被锁着，这是好事，但要心里有数。
5. 测试成功/失败两条路径。

**不要两套同时留着。** 双份计数只会让「失败几次被锁」变得无法解释，
而且 `pam_tally2` 在新版 Linux-PAM 里根本不存在，配置会直接报模块找不到。

## 实测记录

环境：Debian 13，`libpam-modules 1.7.0-5`。

模块目录里只有 `pam_faillock.so`，没有 `pam_tally2.so`：

```bash
$ ls /usr/lib/x86_64-linux-gnu/security/ | grep -E 'tally|faillock'
pam_faillock.so
```

`pam_tally2` 和 `pam_tally` 的 man page 也已不存在（`No manual entry`）。

默认 PAM 栈没有启用 faillock：

```bash
$ grep -vE '^\s*#|^\s*$' /etc/pam.d/common-auth
auth	[success=1 default=ignore]	pam_unix.so nullok
auth	requisite			pam_deny.so
auth	required			pam_permit.so

$ grep -rln pam_faillock /etc/pam.d/
（无输出）
```

`/etc/security/faillock.conf` 存在，配置行全部处于注释状态，注释中给出的默认值：

```text
dir = /var/run/faillock
deny = 3
fail_interval = 900
unlock_time = 600
# even_deny_root
# root_unlock_time = 900
```

`faillock` 命令存在，`--help` 不支持，用法输出为：

```text
Usage: faillock [--dir /path/to/tally-directory] [--user username] [--reset] [--legacy-output]
```

查询一个存在的用户会创建空的计数文件并打印表头：

```bash
$ faillock --user root
root:
When                Type  Source                                           Valid
```

查询不存在的用户直接报错：

```bash
$ faillock --user nosuchuser
faillock: Error no such user: nosuchuser
```

`/run/faillock/` 目录权限为 `0755`，用户计数文件为 `-rw-rw---- user root`。

## 参考资料

- `man pam_faillock` —— `preauth` / `authfail` / `authsucc` 的位置要求与示例栈
- `man faillock` —— 查看/重置命令的参数
- `man faillock.conf` —— `deny` / `fail_interval` / `unlock_time` / `even_deny_root` 的默认值
- [pam_tally2(8) 历史文档](https://man7.org/linux/man-pages/man8/pam_tally2.8.html) —— 旧方案的参数语义
- [Linux-PAM NEWS](https://github.com/linux-pam/linux-pam/blob/master/NEWS) —— 1.5.0 删除 `pam_tally`/`pam_tally2`
- [RHEL authselect 文档](https://docs.redhat.com/en/documentation/red_hat_enterprise_linux/9/html/security_hardening/assembly_managing-user-authentication-with-authselect_security-hardening) —— `with-faillock` 特性
- [Linux 新建用户并切换：adduser 与 useradd、su 与 su -、加 sudo 权限](2026-10-12-新建用户并切换-su-与-sudo-加权限.md) —— 账号、组与 sudo 的基础操作
- [查看 Linux 有哪些用户](2026-10-12-查看-Linux-有哪些用户.md) —— `getent passwd` / `passwd -S` 等账号查询
- [TEMPLATE.md](../../TEMPLATE.md) —— 本库笔记格式

## 一句话总结

`pam_tally2` 和 `pam_faillock` 都是「连续登录失败就暂时拒绝该用户」的 PAM 模块，
前者已在 Linux-PAM 1.5.0 被删除，后者靠 `preauth`/`authfail` 分工和
`faillock` 命令工作；它们只改运行时计数、不碰 `/etc/shadow`，而默认记在
`/run` 下的计数重启即清空——所以「锁了」和「重启就好了」都不该用密码锁定那套经验去解释。
