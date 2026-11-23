---
title: /var/spool/exim4 是什么：cron 输出堆成邮件队列、exim 停着文件照样涨、inode 被小文件占满怎么查和清
date: 2026-11-03
category: tech/linux
tags: [exim4, 邮件队列, inode, cron, sendmail, 磁盘, 排错]
status: resolved
---

## 问题

`df -i` 显示 inode 用满，`df -h` 却还剩很多空间。逐层 `du` 下去，发现 `/var/spool/exim4/` 里堆了几十万个小文件。但 `systemctl status exim4` 明明是停的——

- exim4 是干什么的，这个目录里为什么会有这么多文件？
- 服务都停了，文件为什么还在增加？
- 这些文件能直接删吗？删完还会不会再涨？

## 结论

`/var/spool/exim4/` 是 **exim 邮件服务器的队列落盘目录**，里面每一封排队中的邮件占 **3 个 inode**（`input/<id>-H`、`input/<id>-D`、`msglog/<id>`）。

文件在服务停止后仍持续增加，是因为**收信和投递是两个独立入口**：任何程序调用 `/usr/sbin/sendmail` 投一封信，这封信就立刻写进 spool；而负责把队列投递出去的 `-q30m` 队列运行器隶属于 exim 守护进程，进程停了它也就没了。于是**只进不出**。

最常见的源头是 **cron**：脚本只要往 stdout/stderr 输出了任何内容，cron 就会把这段输出当成邮件投出去。一个每分钟输出一行的任务，一天产生 `1440 × 3 = 4320` 个 inode。

清理用 `exiqgrep -i | xargs exim4 -Mrm`；根治靠 `MAILTO=""` 或把脚本输出重定向到日志。

## 详细分析

### 一、现象：空间没满，却写不进去

```bash
$ df -h /var
Filesystem      Size  Used Avail Use% Mounted on
/dev/vda3        40G  8.1G   30G  22% /

$ df -i /var
Filesystem      Inodes  IUsed   IFree IUse% Mounted on
/dev/vda3      2621440 2621440      0  100% /
```

两个配额是独立的。ext4 在 `mkfs` 时就固定了 inode 总数（`-N` / `-i` 参数决定），

```bash
dumpe2fs -h /dev/vda3 2>/dev/null | grep -E 'Inode count|Inode size|Free inodes'
```

inode 用尽后，即使还有几十 G 空间，新建文件、写日志、甚至 `apt install` 都会返回 `No space left on device`。

按目录找消耗者（`du --inodes` 比数文件快）：

```bash
du --inodes -x -d1 /var 2>/dev/null | sort -rn | head
```

典型的输出里 `/var/spool/exim4` 会排前几名。要知道 inode 与空间的整体关系、以及大目录该怎么数文件，见
[查看磁盘使用量和可用空间：df、du、inode，以及 ls 数不清的大目录怎么数](2026-10-01-查看磁盘使用量和可用空间.md) 的第三、四节。

### 二、这个目录是什么：exim 的队列放在哪

exim 是 Debian 系默认的 MTA（邮件传输代理）。它收到的每一封待投递邮件都要先落盘，落盘位置由编译期常量 `SPOOL_DIRECTORY` 决定，Debian 包内 `EDITME` 写明：

```text
SPOOL_DIRECTORY=/var/spool/exim4
```

目录结构：

| 子目录 / 文件 | 放什么 | 每封信占几个 |
| --- | --- | --- |
| `input/<id>-H` | 信封与头部（发件人、收件人、Subject、Received 链） | 1 |
| `input/<id>-D` | 正文数据本体 | 1 |
| `msglog/<id>` | 每次投递尝试的结果日志；投递成功后即删除 | 1 |
| `db/` | 重试、等待等提示数据库（`retry`、`wait-*`、`misc` 等） | 全局共用，个位数 |
| `scan/` | 队列扫描的临时目录，平时为空 | 0 |
| `msglog.OLD/` | 投递完成后的 msglog 归档位（若配置了保留） | 视配置 |

`<id>` 的形态是 `1kQ8Zx-000123-AB`——时间戳 + 进程号 + 后缀，所以**同一批文件的前缀相同**，一眼能看出是不是同一时段涌进来的。

如果开了 `split_spool_directory`，`input/` 会被拆成 `0`～`61` 共 62 个哈希桶子目录（按 id 的字符散列），避免单目录几十万项导致 `ls` 极慢。**文件总数不变**，只是分布变了。

一句话：**inode 消耗 = 排队邮件数 × 3**，而邮件体积通常只有几 KB，所以 `du -sh` 常年只有几十 MB，完全不报警。

### 三、为什么服务停了文件还在涨：收信与投递是两个入口

这是最容易误解的一点。看 Debian 的 `exim4.service`：

```ini
Environment="EXIMSERVICE=-bdf -q30m" "UPEX4OPTS="
ExecStartPre=/usr/sbin/update-exim4.conf $UPEX4OPTS
ExecStart=/usr/sbin/exim4 $EXIMSERVICE
```

`-bdf` 是前台监听 SMTP，**`-q30m` 是每 30 分钟跑一次队列投递**。两者绑在同一个进程里——**`systemctl stop exim4` 把这两个功能一起停掉了**。

而收信走的是另一条路：

```bash
ls -l /usr/sbin/sendmail
# /usr/sbin/sendmail -> /etc/alternatives/sendmail -> /usr/sbin/exim4
```

`sendmail` 只是 exim 二进制的另一个调用名。被调用时它**不需要守护进程在场**，直接把邮件写进 spool 就返回。cron、`logwatch`、`unattended-upgrades`、`mdadm` 告警、任何 web 框架的发信功能，走的都是这条路。

于是形成一个只进不出的漏斗：

```text
cron 脚本有输出
   ↓  fork/exec /usr/sbin/sendmail
exim4 以「收信」模式运行，写 input/<id>-H、-D、msglog/<id>
   ↓
队列等待投递 …… 但投递器属于守护进程，已经停了
   ↓
文件永久堆积
```

**顺带纠正一个常见预期**：`/etc/cron.daily/exim4-base` 这个每日脚本**不刷队列**。逐行看过它只做两件事——检查 `paniclog` 非空则告警、用 `exim_tidydb` 整理 `db/` 里的过期条目。而且它在 systemd 环境下会直接 `exit 0` 让位给 `exim4-base.timer`，那个 timer 跑的也是同一个脚本。所以不要指望“每天自动清”。

想手动跑一次队列投递，是 `exim4 -q`（投一次）或 `exim4 -qff`（强制重试所有，忽略重试间隔）。

### 四、排查第一步：确认是历史遗留还是仍在增长

```bash
# 队列计数
exim4 -bpc

# 文件数与最早/最晚时间
find /var/spool/exim4/input -type f -printf '%TY-%Tm-%Td %TH:%TM\n' | sort | uniq -c | tail -20
```

- **时间集中在过去某几天** → 历史遗留，当时有任务在刷，清理即可。
- **最新时间就是刚才** → 还在增长，必须先掐源头，否则删了立刻回来。

看最近进入队列的邮件：

```bash
ls -lt /var/spool/exim4/input | head -20
find /var/spool/exim4/input -type f -newermt '-10 minutes' | wc -l
```

把最后一个数字除以 3，就是最近十分钟投进来的邮件数。和你 cron 里任务的执行频率对一下，基本就能对上号。

> 数总量时别用 `ls | wc -l`：几十万文件的目录里 `ls` 要把所有条目读进内存排序，可能直接 `memory exhausted`，
> 而且漏隐藏文件、遇到换行名还会多数。用 `find /var/spool/exim4/input -maxdepth 1 -type f -printf '.' | wc -c` 或 `du --inodes -s`。

### 五、排查第二步：读一封信，直接读出是哪条 cron

`-bp` 列出队列，每行是 `年龄 大小 message-id 发件人`：

```bash
exim4 -bp | head -30
```

输出形如：

```text
 2h   1.2K 1kQ8Zx-000123-AB root@host
 2h   1.2K 1kQ8Zx-000124-CD root@host
```

取一封的 id 看头部和正文：

```bash
id=$(exim4 -bp | awk '/^[ 0-9]+[A-Za-z]/{print $3; exit}')

exim4 -Mvh "$id"    # 头部：From / To / Subject
exim4 -Mvb "$id"    # 正文：脚本到底打印了什么
```

cron 投出来的信，`Subject` 里带**完整命令行**：

```text
From: root@yourhost (Cron Daemon)
To: root@yourhost
Subject: Cron <root@yourhost> /usr/local/bin/backup.sh
```

这一行就是罪魁祸首。正文里则是脚本那一次的 stdout/stderr 原文。

统计一下各类发件人，能看出是不是单一源头：

```bash
exim4 -bp | awk 'NF>=4 {print $4}' | sort | uniq -c | sort -rn | head
```

### 六、清理：优先用 exim 自己的接口删

直接 `rm` 会留下 `msglog` 孤儿和 `db/` 里指向不存在邮件的记录。用 exim 的命令删，它会一起清理关联状态。

```bash
# 只看数量
exim4 -bpc

# 精确删除：只删 cron 投的
exiqgrep -f 'root@' -i | xargs -r exim4 -Mrm

# 或者清空整个队列
exiqgrep -i | xargs -r exim4 -Mrm
```

`exiqgrep` 是 `exim4-base` 自带的 Perl 脚本，`-i` 只输出 message id（一行一个），常用筛选：

| 选项 | 含义 |
| --- | --- |
| `-f <regexp>` | 匹配发件人 |
| `-r <regexp>` | 匹配收件人 |
| `-y <秒>` / `-o <秒>` | 比 N 秒更年轻 / 更老 |
| `-z` / `-x` | 只要 frozen / 排除 frozen |
| `-c` | 只输出匹配数量 |
| `-i` | 只输出 message id |

先数一遍再删，别直接管道到底：

```bash
exiqgrep -f 'root@' -c      # 先看有多少
exiqgrep -f 'root@' -i | head   # 抽查几个 id
```

**exim 命令已经跑不起来时**（配置损坏、二进制被误删），才直接删文件，前提是先停服务：

```bash
systemctl stop exim4
rm -rf /var/spool/exim4/input/* \
       /var/spool/exim4/msglog/* \
       /var/spool/exim4/db/* \
       /var/spool/exim4/scan/*
```

服务在跑时删 `db/` 会让 exim 的提示数据库与实际队列不一致，所以必须先停。

### 七、根治：不修源头，删完还会再满

**第一层：让脚本闭嘴。** cron 在脚本**有输出**时就会发信（Debian 的 cron 对“仅退出码非零但无输出”不单独发信）。把输出交给日志文件，别留给 cron：

```cron
*/5 * * * * /usr/local/bin/backup.sh >> /var/log/backup.log 2>&1
```

写成 `>/dev/null 2>&1` 也能止血，但连报错一起扔了。写日志文件更划算：不再产生邮件，出问题还能翻。

**第二层：关掉这个 crontab 的邮件。** 在 crontab 顶部加：

```cron
MAILTO=""
```

之后这个 crontab 的任何任务都不再发信。代价是不再有告警，适合“输出本来就没人在看”的定时任务。
想保留告警就改成真实可达的地址：

```cron
MAILTO="ops@example.com"
```

**第三层：这台机器不需要 MTA 就卸掉。** 从根上消灭队列：

```bash
apt purge exim4-base exim4-daemon-light exim4-config
```

`purge` 会连 spool 一起清掉。卸载前确认没有程序依赖 `/usr/sbin/sendmail`（`logwatch`、`mdadm` 告警、web 应用的发信功能都可能是），否则它们会静默失败。

### 八、验证：删完还要盯十分钟

```bash
df -i /var
exim4 -bpc
find /var/spool/exim4/input -type f | wc -l
```

三个数都该立刻回落。然后**观察一段时间**，这才是判断源头是否真被掐掉的关键：

```bash
watch -n 30 'exim4 -bpc; find /var/spool/exim4/input -type f | wc -l'
```

计数不再增长 = 源头已断。仍在涨就回到第五节，看新进来的 Subject 变成了哪条任务——**很可能不止一个脚本在输出**。

最后给 inode 加监控，别等写不进去才发现：

```bash
df -i --output=source,ipcent /var | awk 'NR==2 && $2+0 > 80 {print "inode 用量 "$2"%"}'
```

## 参考资料

- [exim(8) man page](https://manpages.debian.org/trixie/exim4-daemon-light/exim4.8.en.html) —— `-bp`、`-Mrm`、`-Mvh`、`-q` 等队列操作的权威说明
- [exiqgrep(8) man page](https://manpages.debian.org/trixie/exim4-base/exiqgrep.8.en.html) —— 按条件筛选队列邮件，`-i` 输出 id 供批量删除
- [The Exim Specification](https://www.exim.org/exim-html-current/doc/html/spec_html/index.html) —— spool 目录结构、`split_spool_directory`、队列运行器机制
- [Debian exim4 配置](https://wiki.debian.org/Package/exim4) —— `update-exim4.conf`、拆分配置、`/etc/default/exim4`
- [cron(8) man page](https://manpages.debian.org/trixie/cron/cron.8.en.html) —— 任务输出转邮件的规则与 `MAILTO` 的作用

## 一句话总结

exim 的收信入口（`sendmail`）不依赖守护进程，而投递入口（`-q30m`）依赖——所以停掉 exim 之后，cron 每输出一行就多三封永不投递的邮件，直到 inode 被吃光；清理只是止血，真正要做的是让 cron 不再产生邮件。
