---
title: mpstat 介绍：逐核心的 CPU 时间去向、十个百分比列怎么读，以及与 top/vmstat/sar/pidstat/iostat 的横向对比
date: 2026-10-16
category: tech/linux
tags: [mpstat, sysstat, CPU, 性能, 排查, 虚拟机]
status: resolved
---

## 问题

`top` 一眼就能看出 CPU 忙不忙，为什么还要 `mpstat`？一屏输出里 `%usr %nice %sys %iowait %irq %soft %steal %guest %gnice %idle` 十列，除了 `%usr` 和 `%idle` 其它都不认识：

- `%steal` 是什么？为什么虚拟机上这个值会很高？
- `%nice` 高说明什么？谁在跑 niced 进程？
- `%iowait` 高是不是就代表磁盘慢？
- `top` 里显示 CPU 才 20%，可机器就是卡，问题在哪？

## 结论

`mpstat` 做的事只有一件：**把 `/proc/stat` 里每个 CPU 的时间计数器，换算成十个百分比列**。它相对 `top` 的价值也就两条：

1. **`-P ALL` 逐核心看** —— `all` 那一行是**所有核心的平均值**，会把问题按核心数稀释掉。四核机器上一个核跑满 100%，平均行只显示 25%。
2. **`-I` 中断统计** —— 硬中断/软中断按类型或中断号分类，这是 `top`、`vmstat` 都看不到的。

最大的局限：**`mpstat` 只能实时采样，读不了历史数据**（没有 `-f` 选项）。要看"昨天下午三点的 CPU"，那是 `sar` 的活。

四列最该会读的：

| 列 | 一句话 | 容易误读的地方 |
| --- | --- | --- |
| `%usr` | 用户态（应用程序） | — |
| `%nice` | 用户态，但进程带**正的 nice 值** | 看到它高，去找被 nice 过的进程，不是"系统出问题" |
| `%steal` | **vCPU 想跑，但宿主机把物理核给了别人** | 虚拟机上最该看的一列，高说明**不是你的问题** |
| `%iowait` | CPU **空闲**且有未完成的磁盘 I/O | 它高≠磁盘慢；CPU 忙时它反而显得低 |

一条最基本的用法：

```bash
mpstat -P ALL 1        # 每秒一次，逐核心，持续输出（Ctrl-C 停）
mpstat -P ALL 1 5      # 每秒一次，共 5 次
```

## 详细分析

### 一、数据从哪来：/proc/stat 的十个累加计数器

`mpstat` 不读任何设备、不要任何权限，只解析 `/proc/stat`：

```bash
$ head -1 /proc/stat
cpu  6431075 20531 3969487 1175573913 10163057 0 534226 972203 0 0
```

这一行是**四个核心的累加和**，后面十个数依次对应十个时间类别（单位是 USER_HZ，通常是 1/100 秒）。`/proc/stat` 里还有 `cpu0`、`cpu1`… 每个核心一行——这就是 `-P ALL` 能分核心的依据。

`mpstat` 干的活就是：**采样两次，做差，再除以时间间隔，换算成百分比**。

```bash
cat /proc/stat | grep '^cpu[0-9]'      # 自己看也能看，但要手动做差和换算
```

这解释了 `mpstat` 的三个特性：

- **不需要 root**——`/proc/stat` 是全局可读的。
- **第一个数据点永远要等一个 interval**——百分比是差出来的，没有两个采样点就没有百分比。所以 `mpstat 1 3` 实际要跑 3 秒。
- **不带任何参数时给的是"开机至今的平均值"**——两个采样点变成"开机时"和"现在"。这个数几乎没有诊断价值，因为几天的平均会把任何短时尖峰抹平。

```bash
$ mpstat                     # 开机至今平均，只有一行
$ mpstat 1                   # 每秒一行，持续输出
$ mpstat 1 3                 # 每秒一行，共三行，末尾附 Average
```

### 二、十个列各是什么

下面引号里是 man page 的原文定义：

| 列 | man page 定义 | 通俗解释 |
| --- | --- | --- |
| `%usr` | "executing at the user level (application)" | 你的程序在算 |
| `%nice` | "executing at the user level with **nice priority**" | 同样在算，但进程被 nice 过 |
| `%sys` | "executing at the system level (kernel). **Note that this does not include time spent servicing hardware and software interrupts.**" | 内核在干活，**不含中断** |
| `%iowait` | "the CPU or CPUs were **idle** during which the system had an outstanding disk I/O request" | CPU 闲着**等** I/O |
| `%irq` | "time spent ... to service **hardware** interrupts" | 硬中断：网卡、磁盘控制器… |
| `%soft` | "time spent ... to service **software** interrupts" | 软中断：内核延迟处理的部分 |
| `%steal` | "**involuntary wait** by the virtual CPU ... while the hypervisor was servicing another virtual processor" | 虚拟机被宿主机抢走了 CPU |
| `%guest` | "time spent ... to run a **virtual processor**" | 你**自己**在跑虚拟机（宿主机视角） |
| `%gnice` | "time spent ... to run a **niced guest**" | 同上，但那个 guest 被 nice 过 |
| `%idle` | "the CPU or CPUs were idle **and the system did not have an outstanding disk I/O request**" | 真闲 |

几个由定义直接推出的结论：

- **`%sys` 高不等于中断多。** 硬中断在 `%irq`、软中断在 `%soft`，是分开统计的。`%sys` 高说明系统调用密集（比如频繁 `read`/`write`/`open`），不是中断。
- **`%iowait` 的分母是 CPU 时间，不是磁盘时间。** 它统计的是"CPU 空闲的同时有 I/O 挂着"。所以：CPU 很忙时，即使磁盘已经饱和，`%iowait` 也会显得很低——**它低不代表磁盘没问题**。反过来 `%iowait` 高确实是"I/O 存在且 CPU 有富余"，但慢在哪块盘、是不是真的饱和，得靠 `iostat -x` 看 `%util` 和 `aqu-sz`。
- **`%idle` 和 `%iowait` 是互斥的**：都是"CPU 没在算"，区别只在有没有未完成的 I/O 请求。这也意味着 `%idle + %iowait` 才是"CPU 真正闲着的比例"。
- **`%guest` / `%gnice` 只有宿主机才非零。** 普通虚拟机里它们恒为 0——你自己又在里面开了 KVM 才会有。

### 三、-P ALL 才是重点：平均行会把问题稀释掉

`mpstat` 默认只给 `all` 一行。这一行是**所有核心的算术平均**，用它判断"有没有核心被跑满"会得出完全错误的结论。

实测：四个核心的机器，把一个忙循环钉在 CPU 2 上，同时跑 `mpstat -P ALL`：

```text
20:39:18     CPU    %usr   %nice    %sys %iowait    %irq   %soft  %steal  %guest  %gnice   %idle
20:39:18     all    1.01   17.42    0.00    0.00    0.00    0.25    7.32    0.00    0.00   73.99
20:39:18       0    1.96    0.00    0.00    0.00    0.00    0.98    0.00    0.00    0.00   97.06
20:39:18       1    0.00    0.00    0.00    0.00    0.00    0.00    0.00    0.00    0.00  100.00
20:39:18       2    0.00   70.41    0.00    0.00    0.00    0.00   29.59    0.00    0.00    0.00
20:39:18       3    2.04    0.00    0.00    0.00    0.00    0.00    0.00    0.00    0.00   97.96
```

看出问题了吗：

- **CPU 2 的 `%idle` 是 0.00**——这个核被完全占满了。
- **`all` 行只显示 `%idle 73.99`**，看上去"机器很闲"。因为 70.41 ÷ 4 ≈ 17.6，正是 `all` 行的 `%nice` 值（实测 17.42，取整误差）。
- 任何盯着 `all` 行的监控都会漏掉这个现象。

**所以诊断 CPU 问题的第一步永远是 `mpstat -P ALL 1`，不是 `mpstat 1`。**

只关心特定核心时用列表或区间，注意此时**不会输出 `all` 行**：

```bash
mpstat -P 0,2 1        # 只看 CPU 0 和 2
mpstat -P 2-3 1        # 只看 CPU 2 到 3
mpstat -P ON 1         # 只看在线核心
```

配套的排查动作：确认真有一个核被占满后，用 `ps -eo pid,psr,pcpu,comm --sort=-pcpu | head` 找出是谁。`psr` 那一列就是进程当前在哪个 CPU 上。

### 四、%steal：虚拟机上最该看的一列

`%steal` 的定义值得逐字读：

> Show the percentage of time spent in **involuntary wait** by the virtual CPU or CPUs while the hypervisor was servicing **another virtual processor**.

翻译过来就是：**你的 vCPU 想执行指令，但物理核当时正在给别的虚拟机干活，你只能等。** 这段等待时间被记成 `steal`。

上面那段实测里，CPU 2 的 `%steal` 是 **27–29%**——意味着那个核有将近三成的时间在等宿主机。同一次采样里 `%guest`/`%gnice` 均为 0，符合"这是台 guest"的判断（`systemd-detect-virt` 输出 `kvm`）。

**为什么这列重要**：它把"我的程序慢"和"我的机器慢"区分开了。

- `%steal` 低、`%usr` 高 → 是你的程序在吃 CPU，优化代码 / 加进程有用。
- `%steal` 高 → **优化应用程序没有任何用**。你的指令根本没被调度执行。出路是升级套餐、换宿主机、或者接受它。

从监控角度，`%steal` 持续高于 5–10% 就值得记录了；持续高于 20% 基本可以判定为"邻居太吵"。这是选 VPS 时比 CPU 型号更有意义的指标。

⚠️ 注意 `%steal` **只在虚拟化环境里可能非零**，裸机上恒为 0。所以在裸机上看到它一直是 0 是正常的，不是 mpstat 坏了。

### 五、%nice：nice 值决定时间记在哪一列

`%usr` 和 `%nice` 是同一件事（用户态执行）按**进程 nice 值**分的两支：

- nice = 0 或负 → 记 `%usr`
- nice > 0（被"友好化"）→ 记 `%nice`

实测印证：把忙循环放后台启动，它拿到的 nice 不是 0：

```bash
$ taskset -c 2 timeout 8 sh -c 'echo "nice=$(nice)"; while :; do :; done' &
nice=5
$ ps -eo pid,ni,psr,comm | grep timeout
1333835   5   2 timeout          # ← NI=5，且被钉在 CPU 2
```

对应的 `mpstat` 输出里，CPU 2 的时间就落在 `%nice` 而不是 `%usr`：

```text
20:39:59       2    0.00   73.00    0.00    0.00    0.00    0.00   27.00    0.00    0.00    0.00
                 ↑%usr   ↑%nice                                 ↑%steal
```

**实践含义**：看到 `%nice` 高，要问的是"谁给进程设了 nice 值"，而不是"系统哪里不对"。常见来源：

- 启动脚本里的 `nice` / `ionice`（备份、压缩、批处理任务很常见）
- `systemd` unit 里的 `Nice=` 配置，或 `CPUSchedulingPolicy=idle`
- 容器运行时、CI runner、以及某些 shell 环境给后台任务自动加 nice（本例就是这种）

查找命令：

```bash
ps -eo ni,pid,user,comm --sort=-ni | head -15        # 谁的 nice 最高
ps -eo ni,pid,comm | awk '$1>0' | wc -l              # 有多少个 niced 进程
```

顺带一个有关联的列：`systemd` 里设了 `CPUSchedulingPolicy=idle` 或用 `chrt` 设成 SCHED_IDLE 的进程，占的 CPU 会算进 `%idle` 而不是 `%nice`——这类进程"只在没人用时才跑"，所以从统计上就体现为闲时占用。

### 六、-I：中断统计，这是 mpstat 相对 top/vmstat 的独有能力

`top` 和 `vmstat` 只给你 `%irq` / `%soft` 两个汇总量，**不告诉你是什么中断**。`mpstat -I` 能拆开：

| 选项 | 数据源 | 输出 |
| --- | --- | --- |
| `-I SUM` | 汇总 | 每个 CPU 的 `intr/s` 总数 |
| `-I SCPU` | `/proc/softirqs` | 按**软中断类型**拆 |
| `-I CPU` | `/proc/interrupts` | 按**中断号**拆（列极多） |
| `-I ALL` | 两者都要 | 全部 |

`-I SUM` 的输出就是一列：

```bash
$ mpstat -I SUM 1 2
20:39:02     all    820.00
20:39:03     all    460.00
Average:     all    640.00
```

`-I SCPU` 的列名是固定的软中断类型，实测输出：

```text
CPU       HI/s    TIMER/s   NET_TX/s   NET_RX/s    BLOCK/s IRQ_POLL/s  TASKLET/s    SCHED/s  HRTIMER/s      RCU/s
  0       0.00      19.00       0.00       3.00       0.00       0.00       0.00      61.00       0.00       3.00
```

几个常用的读法：

- **`NET_RX/s` 飙升** → 网络收包压力。单个核的 `NET_RX/s` 到几万以上时，那颗核很容易被软中断吃满，表现为 `%soft` 高、`%idle` 低但 `%usr` 不高——**应用明明不忙，机器却卡**。这是排查网络类性能问题的入口。相关场景可参考 [DDoS 与服务器连接数：哪些攻击会让连接突增](../network/2026-10-09-DDoS-与服务器连接数-哪些攻击会让连接突增.md)。
- **`TIMER/s` 异常高** → 定时器中断频繁，常见于高精度定时器被大量使用。
- **`SCHED/s` 高** → 进程调度频繁，往往伴随大量上下文切换（配合 `vmstat` 的 `cs` 列一起看）。
- **`RCU/s` 高** → RCU 回调处理多，常见于大量短命进程或网络连接频繁建立销毁。

`-I CPU` 按中断号输出，列宽会非常夸张（本机实测 49 列），适合先看 `-I SUM` 确认"中断确实多"，再切到 `-I CPU` 定位是哪个设备。

⚠️ 一个实际限制：`-I CPU` 的列是**从中断号派生的**，不同机器列不一样，**不适合直接喂给监控系统做时序**。要稳定的机器可读输出，用 `-I SUM` 或 `-I SCPU`（列名固定）。

### 七、其他实用选项

```bash
mpstat -n 1              # 按 NUMA 节点看（-N 指定节点，-N ALL 全部）
mpstat -T 1              # 额外给出 CORE / SOCK / NODE 归属列
mpstat --dec=0 -P ALL 1  # 小数位 0/1/2，默认 2；0 位在窄终端里更易读
mpstat -o JSON -P ALL 1 1  # JSON 输出，给监控管道用
mpstat -A 1              # 等价于 -n -u -I ALL，并隐含 -N ALL -P ALL
mpstat -H 1              # 同时检测热插拔的 vCPU
mpstat -V                # 版本
```

`-T` 会在 `CPU` 右边插入三列，实测：

```text
20:41:19     CPU CORE SOCK NODE    %usr   %nice    %sys %iowait ...
20:41:20     all                   1.00    0.00    0.25    0.00 ...
```

`-n` 把行标从 `CPU` 换成 `NODE`，用于跨 NUMA 节点的 CPU 分布观察。单节点机器上只有 `all` 一行——不是坏了，是确实只有一个节点。

`-o JSON` 实测输出结构：

```json
{"sysstat": {"hosts": [{"nodename": "...", "number-of-cpus": 4,
  "statistics": [{"timestamp": "20:39:04",
    "cpu-load": [{"cpu": "0", "usr": 1.01, "nice": 0.00, "sys": 0.00, ...}]}]}]}}
```

这是 `mpstat` 相对 `top` 的另一个优势：`top` 的交互式输出需要 `-bn1` 加 `sed` 才能解析，而 `mpstat -o JSON` 直接就是结构化数据。

### 八、mpstat 没有进程维度，也读不了历史

**`mpstat` 只按 CPU 切分。** 它回答"哪个核、哪类时间"，但**永远不告诉你是哪个进程**——那是 `pidstat` / `top` 的活。它**也没有 `-f` 选项**，读不了历史数据——那是 `sar` 的活。

所以它在工具链里的位置是**第一步**：先用 `-P ALL` 定位"哪个核、哪类时间"，再拿这个线索往进程或磁盘方向追。完整的横向对比见下一节。

### 九、安装与权限

`mpstat` 属于 **sysstat** 包，Debian 系默认不装：

```bash
# Debian / Ubuntu
apt install sysstat

# RHEL / CentOS / Rocky
dnf install sysstat
```

免 root 运行——实测以 `nobody` 身份执行 `mpstat 1 1` 正常输出，因为它只读 `/proc/stat` 这类全局可读文件。这一点让它很适合放进非特权容器做监控。

两个 Debian 特有的细节：

- 包里的 `sar` 实际文件名是 **`/usr/bin/sar.sysstat`**，安装时通过 alternatives 机制软链成 `/usr/bin/sar`，避免与其它包提供的同名命令冲突。所以直接拷二进制文件用的话，命令名是 `sar.sysstat` 而不是 `sar`。
- sysstat 还带一个**定时采集**机制（`/etc/cron.daily/sysstat`、systemd timer、`/usr/lib/sysstat/sa1`/`sa2`），默认可能处于禁用状态，需要改 `/etc/default/sysstat` 里的 `ENABLED="true"`。**不开这个，`sar` 就没有历史数据可读**——这是"装了 sysstat 但 `sar` 查不到昨天"的常见原因。

## 同类工具对比

### 工具总表：数据源、粒度、能否读历史、能否脚本化

| 工具 | 所属包 | 数据源 | 粒度 | 读历史 | 可脚本化 | 独有价值 |
| --- | --- | --- | --- | --- | --- | --- |
| `mpstat` | sysstat | `/proc/stat` | **每核心 × 十类** | ❌ | ✅ | 中断分类（`-I`）、权威的十列拆分 |
| `sar` | sysstat | `sadc` 采集的 sa 文件 | 汇总 / 每核心 / 每设备 | ✅ | ✅ | **唯一能回看全部资源类型的历史**，视图最全 |
| `pidstat` | sysstat | `/proc/*/stat` | **每进程** | ❌ | ✅ | 按进程追踪 CPU / IO / 内存 / 栈 |
| `iostat` | sysstat | `/proc/diskstats` | **每设备** | ✅（`-f` 指目录） | ✅ | `%util`、`aqu-sz`，判断磁盘是否饱和 |
| `top` | procps | `/proc/stat` + `/proc/*/stat` | 每核心 + 每进程 | ❌ | ✅（`-bn1`） | 交互；一屏同时给负载、内存、进程 |
| `htop` | htop | 同 top | 同 top | ❌ | ❌ **无批处理模式** | 交互体验：树形、过滤、鼠标、彩色 |
| `vmstat` | procps | `/proc/stat`、`meminfo`、`vmstat` | 汇总 | ❌ | ✅ | 一行同时给 6 组指标（见下） |
| `free` | procps | `/proc/meminfo` | 汇总 | ❌ | ✅ | 内存一行，最轻 |
| `uptime` | procps | `/proc/loadavg` | 汇总 | ❌ | ✅ | 负载一行 |
| `sadf` | sysstat | sa 文件 | 同 sar | ✅ | ✅ | 把 sa 导出成 CSV / JSON / XML |
| `/proc/stat` | 内核 | — | 每核心累加值 | ❌ | ✅ | 一切的本源，无需装任何东西 |

### 包归属：vmstat、top、free 属于 procps，不是 sysstat

这是被文档传错最多的一点。`vmstat` 历史上确实和 sysstat 有渊源，但**现代 Debian 上它来自 procps**：

```bash
$ dpkg -S $(command -v vmstat) $(command -v top) $(command -v free)
procps: /usr/bin/vmstat
procps: /usr/bin/top
procps: /usr/bin/free
```

两个包的分工：

| 包 | 提供 | 装它的理由 |
| --- | --- | --- |
| **procps** | `top`、`vmstat`、`free`、`uptime`、`ps` | 基础系统工具，**任何 Linux 默认都有** |
| **sysstat** | `mpstat`、`sar`、`pidstat`、`iostat`、`sadf`、`cifsiostat`、`tapestat` | 需要额外装，换来历史采集和细粒度拆分 |
| **htop** | `htop` | 只是想换个好看的 `top` |

实测 `sysstat 12.7.5` 的 `/usr/bin/` 下**只有** `cifsiostat`、`iostat`、`mpstat`、`pidstat`、`sadf`、`sar.sysstat`、`tapestat`——**没有 `vmstat`、`top`、`free`**。所以"装 sysstat 来获得 vmstat"是错的，那是 procps 的活。

推论：**`mpstat` 是 sysstat 里唯一能看中断分类的工具，而它是唯一需要额外安装的**。裸机上只想快速看一眼时，`top` 和 `vmstat` 永远在。

### 列名对照：同一份 CPU 时间，六种叫法

`/proc/stat` 里的十个计数器是**唯一事实**，但每个工具给它们起了不同的名字，而且**有些会合并、有些会重复计数**。这张表是横向对比时最容易出错的地方：

| 内核里的概念 | `mpstat` | `sar -u`（默认） | `sar -u ALL` | `vmstat` | `top` | `/proc/stat` |
| --- | --- | --- | --- | --- | --- | --- |
| 用户态 | `%usr` | `%user` ⚠️含 guest | `%usr` | `us` ⚠️含 nice | `us` | `user` |
| nice 用户态 | `%nice` | `%nice` | `%nice` | *（并入 `us`）* | `ni` | `nice` |
| 内核态 | `%sys` ⚠️**不含中断** | `%system` ⚠️**含中断** | `%sys` ⚠️不含中断 | `sy` | `sy` | `system` |
| 硬中断 | `%irq` | *（并入 `%system`）* | `%irq` | *（并入 `sy`）* | `hi` | `irq` |
| 软中断 | `%soft` | *（并入 `%system`）* | `%soft` | *（并入 `sy`）* | `si` | `softirq` |
| 等 I/O | `%iowait` | `%iowait` | `%iowait` | `wa` | `wa` | `iowait` |
| 被宿主机抢 | `%steal` | `%steal` | `%steal` | `st` | `st` | `steal` |
| 跑 guest | `%guest` | *（并入 `%user`）* | `%guest` | `gu` | — | `guest` |
| niced guest | `%gnice` | — | `%gnice` | *（并入 `gu`）* | — | `guest_nice` |
| 空闲 | `%idle` | `%idle` | `%idle` | `id` | `id` | `idle` |

三个必须记住的点：

**（1）`sar -u` 的 `%system` 和 `mpstat` 的 `%sys` 不是同一个指标。**

两条 man page 原文恰好互为反面：

> `%system` — ... Note that this field **includes** time spent servicing hardware and software interrupts.（sar）
> `%sys` — ... Note that this field **does not include** time spent servicing hardware and software interrupts.（mpstat）

实测印证——同一秒的数据：

| 命令 | `%sys` / `%system` | `%irq` | `%soft` |
| --- | --- | --- | --- |
| `sar -u`（默认） | **1.00** | 不显示 | 不显示 |
| `sar -u ALL` | **0.75** | 0.00 | 0.25 |

`0.75 + 0.00 + 0.25 = 1.00` ✓ 正好对上。**所以拿 `sar -u` 的 `%system` 去和 `mpstat` 的 `%sys` 比较，会平白多算中断那部分。**

同理，`sar -u` 的 `%user` **包含** guest 时间，`sar -u ALL` 的 `%usr` **不包含**。要对齐 mpstat 的口径，用 **`sar -u ALL`**。

**（2）`sar -u` 默认只给 6 列，`-u ALL` 才给全 10 列。**

```bash
sar -u -f /var/log/sysstat/sa16        # %user %nice %system %iowait %steal %idle
sar -u ALL -f /var/log/sysstat/sa16    # + %usr %sys %irq %soft %guest %gnice
```

**（3）`vmstat` 没有 `ni`、`hi`、`si` 三列。**

procps 的 man page 明确写了 `us` "includes nice time"，且没有独立的中断列。所以 `vmstat` 的 `us`/`sy` 比 `mpstat` 的 `%usr`/`%sys` **口径更宽**——它把 nice 并进 `us`、把中断并进 `sy`。这解释了为什么同一个瞬间 `vmstat` 的 `sy` 常常比 `mpstat` 的 `%sys` 略高。

### 实时 vs 历史：能回看的只有 sar、sadf、iostat

实测每个 sysstat 工具是否有 `-f`：

| 工具 | `-f` | 说明 |
| --- | --- | --- |
| `sar` | ✅ | `sar -f <文件>`，不给 `-f` 时读当天的日文件 |
| `sadf` | ✅ | 同 sar，输出 CSV / JSON / XML |
| `iostat` | ✅ | `-f <目录>`——注意它要的是**目录**不是文件 |
| `mpstat` | ❌ | 只能实时 |
| `pidstat` | ❌ | 只能实时 |
| `cifsiostat` / `tapestat` | ❌ | 只能实时 |

**所以"回看历史"这件事整个 sysstat 里只有 `sar`、`sadf`、`iostat` 能做，而 `mpstat` 不行。** 想同时拥有 mpstat 的十列拆分和历史数据，只能靠 `sar -u ALL`。

采集机制实测——`sadc` 写文件，`sar` 读回来：

```bash
# 1) sadc 采集：每 1 秒采一次，共 3 次，写入指定文件
/usr/lib/sysstat/sadc 1 3 /tmp/sa_demo

# 2) sar 从该文件读回历史
sar -f /tmp/sa_demo
```

输出（注意列名是 sar 自己的 6 列）：

```text
21:05:17        CPU     %user     %nice   %system   %iowait    %steal     %idle
21:05:18        all      1.00      0.00      0.50      0.00      0.00     98.50
21:05:19        all      2.75      0.00      1.00      0.00      0.00     96.25
Average:        all      1.87      0.00      0.75      0.00      0.00     97.38
```

生产环境不需要手动跑 `sadc`——sysstat 装了定时采集（`/etc/cron.daily/sysstat`、systemd timer，最终调 `/usr/lib/sysstat/sa1`/`sa2`）。它的默认行为在 `/etc/sysstat/sysstat` 里：

```bash
HISTORY=7                      # ← 只保留 7 天！想查更早的要改这里
COMPRESSAFTER=10               # 10 天后压缩
SADC_OPTIONS="-S DISK"         # 额外采集磁盘统计（iostat 能读历史就靠它）
SA_DIR=/var/log/sysstat
ZIP="xz"
```

⚠️ **`HISTORY=7` 是最容易踩的一条**：默认只留一周，第八天的数据会被自动删掉。"上周三的 CPU"查不到通常就是这个原因，而不是 sysstat 坏了。

导出能力对比：`sadf` 可以把 sa 文件导成多种格式，实测：

```bash
$ sadf -d /tmp/sa_demo          # CSV，分号分隔
# hostname;interval;timestamp;CPU;%user;%nice;%system;%iowait;%steal;%idle
JPlite-...;1;2026-10-16 12:05:18 UTC;-1;1.00;0.00;0.50;0.00;0.00;98.50

$ sadf -j /tmp/sa_demo          # JSON
$ sadf -x /tmp/sa_demo          # XML
```

`sadf` 的 CSV 里有 `file-date` / `file-utc-time` 字段，明确标注数据来自历史文件——这是它和 `mpstat -o JSON`（实时）的区别。

### 能不能脚本化：top 可以，htop 不行

这一点在实际写监控时是硬约束：

| 工具 | 非交互输出 | 说明 |
| --- | --- | --- |
| `mpstat` | ✅ `-o JSON` | 结构化，最省事 |
| `sar` / `sadf` | ✅ `sadf -d` / `-j` / `-x` | 结构化 |
| `iostat` | ✅ `-o JSON` | 结构化 |
| `top` | ✅ `-bn1` | 文本，可 grep/awk，但格式随版本变 |
| `vmstat` | ✅ | 纯文本表格，列固定 |
| `free` / `uptime` | ✅ | 纯文本 |
| **`htop`** | ❌ | **没有批处理模式** |

实测 `htop` 拒绝批处理参数：

```bash
$ htop -bn1
htop: invalid option -- 'b'
```

`htop --help`（3.4.1）里的全部选项是 `-C -d -F -h -H -M -n -p --readonly -s -t -u -U -V`——**没有 batch/dump 类选项**。它的 `-n --max-iterations` 只是"跑 N 帧后退出"，仍然需要一个终端，输出的是终端绘图而不是文本。

**所以 `htop` 不能进监控脚本**，只能人眼看。要在脚本里拿进程级 CPU 数据，用 `top -bn1` 或 `pidstat`。

### 同一个问题「CPU 忙不忙」，各工具的输出形态

"CPU 忙不忙"这一个问题，六种回答方式：

```bash
# mpstat：十列，可逐核心
21:03:36     all    1.25    0.00    0.00    0.00    0.00    0.00    0.00    0.00    0.00   98.75

# vmstat：一行的最后 6 列是 CPU，前面还有内存/IO/上下文切换
 r  b   swpd   free   buff  cache   si   so    bi    bo   in   cs us sy id wa st gu
 0  0      0 111152  12516 506000    0    0  2458    41  370    1  1  0 98  1  0  0

# top：%Cpu(s) 一行
%Cpu(s):  8.7 us,  2.2 sy,  0.0 ni, 89.1 id,  0.0 wa,  0.0 hi,  0.0 si,  0.0 st

# uptime / free：只有负载和内存，不拆 CPU
 21:07:27 up 34 days, 17:33,  1 user,  load average: 0.08, 0.06, 0.02
               total        used        free      shared  buff/cache   available
Mem:           3.8Gi       3.6Gi       129Mi        19Mi       389Mi       234Mi
```

`vmstat` 是唯一"一行看全系统"的：`procs`（`r` 运行中、`b` 阻塞）、`memory`（`swpd` `free` `buff` `cache`）、`swap`（`si` `so`）、`io`（`bi` `bo`）、`system`（`in` 中断、`cs` 上下文切换）、`cpu`（6 列）。**排查"到底是 CPU、内存还是 IO 的问题"时，`vmstat 1` 是最快的第一次扫描**——这也是它虽然列少却不可替代的原因。

而 `mpstat` 把 CPU 那一格单独拆到极致（十列 × 每核心 + 中断分类），代价是**失去了其它所有维度**。

`free -h` 顺带一提：`available` 那列才是"应用真正能用的内存"，`free` 那列不是——Linux 会把空闲内存拿去做 `buff/cache`，`free` 小是正常现象。上面这台 `free` 只有 129Mi 但 `available` 有 234Mi，`buff/cache` 占了 389Mi。

### 按问题选工具：从「哪个核忙」到「为什么慢」

按问题选，而不是按工具选：

| 你想知道 | 用哪个 |
| --- | --- |
| 哪个核在忙 | `mpstat -P ALL 1` |
| 是什么中断在打 | `mpstat -I SCPU 1` |
| 是 CPU、内存还是 IO 的问题 | `vmstat 1`（先扫一遍） |
| 哪个进程在吃 CPU | `top` / `pidstat 1` / `ps -eo pcpu,comm --sort=-pcpu` |
| 磁盘是不是饱和了 | `iostat -x 1`（看 `%util`、`aqu-sz`） |
| 十分钟前发生了什么 | `sar -f /var/log/sysstat/sa16` |
| 昨天下午三点的 CPU | `sar -s 15:00:00 -e 15:10:00 -f ...`（注意 `HISTORY=7`） |
| 为什么这段代码慢 | `perf`（`mpstat` 只能告诉你"忙"，不能告诉你在忙什么） |
| 就想看着舒服 | `htop` |

一条实用组合：**`vmstat 1` 扫全局 → `mpstat -P ALL 1` 定位核心 → `pidstat 1` 定位进程**。三步走完，绝大多数 CPU 问题就落到具体进程上了。

### 更深的工具：mpstat 停在哪一层

上面六七个工具都在"哪个核 / 哪个进程 / 哪台设备"这一层打转。再往下还有一层：**CPU 内部到底在等什么**——缓存没命中？分支预测错了？锁竞争？这一层 `mpstat` 完全够不到，得靠硬件计数器和内核追踪。包描述取自 apt：

| 包 | apt 描述 | 补的是哪一层 |
| --- | --- | --- |
| `linux-perf` | Performance analysis tools for Linux | `perf`，读 CPU 硬件计数器（PMU）：IPC、缓存命中率、分支失败率，并能把采样落到**具体函数**——从"CPU 忙"到"忙在哪一行代码" |
| `bpftrace` | high-level tracing language for Linux eBPF | eBPF 追踪，回答"哪个函数被调了多少次""哪次系统调用在阻塞"这类运行时问题 |
| `atop` | Monitor for system resources and process activity | 把 sar 的历史采集和 top 的进程视图合起来：**回看"当时是哪个进程"**。sar 只能告诉你当时 CPU 高，atop 能告诉你是谁 |
| `nmon` | performance monitoring tool for Linux | 单文件、交互式，一屏铺开 CPU/内存/磁盘/网络，适合快速巡检 |
| `glances` | Curses-based monitoring tool | 聚合视图，还能出 Web 界面，适合盯着看而不是事后查 |

分工可以这样记：

```text
mpstat   → 哪个核、哪类时间     （本文）
pidstat  → 哪个进程
iostat   → 哪台设备
perf     → 哪个函数、哪行代码
bpftrace → 哪个内核路径
atop     → 当时是哪个进程（历史）
```

**这些都不影响本文的结论**——`mpstat` 的定位（逐核心 + 中断分类 + 可脚本化）在这一串里没有重叠。

## 实测记录

环境：sysstat **12.7.5**，内核 6.12.107+deb13-amd64，KVM 虚拟机，Intel Xeon Gold 6148，4 vCPU / 1 socket / 4 core / 1 NUMA 节点。

**分核心的稀释效应**：把一个忙循环 `taskset -c 2` 钉在 CPU 2 上，`mpstat -P ALL 1 3` 输出中 CPU 2 的三个采样值为 `%nice = 70.41 / 69.70 / 70.71`、`%steal = 29.59 / 30.30 / 29.29`、`%idle = 0.00`；同一时刻 `all` 行为 `%nice = 17.42 / 17.25 / 17.54`、`%idle = 73.99 / 74.00 / 73.18`。17.42 ≈ 70.41 ÷ 4，与核心数吻合。

**%nice 的来源**：该忙循环内部报告 `nice=5`，`ps -eo pid,ni,psr,comm` 显示 `timeout` 进程 `NI=5, PSR=2`。即其用户态时间被计入 `%nice` 而非 `%usr`。

**%steal**：`systemd-detect-virt` 输出 `kvm`；该 guest 的 CPU 2 上 `%steal` 稳定在 27–30%（宿主机争抢）。未观察到 `%guest` / `%gnice` 非零。

**列定义**：取自包内 `usr/share/man/man1/mpstat.1.gz`，`%usr`/`%nice`/`%sys`/`%iowait`/`%irq`/`%soft`/`%steal`/`%guest`/`%gnice`/`%idle` 十项原文已逐条核对。

**间隔语义**：`mpstat`（无参数）输出开机至今平均，仅一行；`mpstat 1` 持续输出；`mpstat 1 3` 输出三次采样加一个 `Average:` 块。

**`-P` 行为**：`-P ALL` 输出 `all` + 各核心；`-P 0,2` **只**输出 0 和 2，不含 `all` 行。

**`-I` 三种模式**：`-I SUM` 输出单列 `intr/s`（实测 820 / 460，平均 640）；`-I SCPU` 输出固定列 `HI/s TIMER/s NET_TX/s NET_RX/s BLOCK/s IRQ_POLL/s TASKLET/s SCHED/s HRTIMER/s RCU/s`；`-I CPU` 按中断号输出，本机为 49 列（`1/s`…`42/s` 加 `NMI/s LOC/s SPU/s PMI/s IWI/s RTR/s RES/s CAL/s TLB/s TRM/s THR/s DFR/s MCE/s MCP/s ERR/s MIS/s PIN/s NPI/s PIW/s`）。

**其他选项**：`-T` 在 `CPU` 后插入 `CORE SOCK NODE` 三列；`--dec=0` 输出整数百分比；`-o JSON` 输出带 `sysstat.hosts[].statistics[].cpu-load[]` 结构；`-n` 把行标改为 `NODE`，单节点机器下仅 `all` 一行。

**无 `-f` 选项**（`--help` 中不存在），确认只能实时采样。

**免 root**：以 `nobody` 身份运行 `mpstat 1 1` 正常输出。

**包内文件**：`usr/bin/` 下为 `cifsiostat`、`iostat`、`mpstat`、`pidstat`、`sadf`、`sar.sysstat`、`tapestat`——**`sar` 的二进制名为 `sar.sysstat`**。

**同机可用的替代工具**：`vmstat`（procps）、`top`、`htop` 已安装；`atop`、`perf` 未安装。

## 参考资料

- [mpstat(1) man page](https://man7.org/linux/man-pages/man1/mpstat.1.html) —— 十个百分比列的权威定义，本文引用均出自此处
- [proc_stat(5) man page](https://man7.org/linux/man-pages/man5/proc_stat.5.html) —— `/proc/stat` 各字段的含义与 USER_HZ 单位
- [proc_interrupts(5)](https://man7.org/linux/man-pages/man5/proc_interrupts.5.html) / [proc_softirqs(5)](https://man7.org/linux/man-pages/man5/proc_softirqs.5.html) —— `-I CPU` 与 `-I SCPU` 的数据源
- [sar(1) man page](https://man7.org/linux/man-pages/man1/sar.1.html) —— 读历史数据的那一个，与 mpstat 的分工
- [pidstat(1) man page](https://man7.org/linux/man-pages/man1/pidstat.1.html) —— mpstat 缺少的进程维度
- [iostat(1) man page](https://man7.org/linux/man-pages/man1/iostat.1.html) —— `%iowait` 高时该接着看什么（`%util`、`aqu-sz`）
- [sysstat 官网](https://sysstat.github.io/) —— 版本、`sadc` 采集机制与 `/etc/default/sysstat` 配置
- [Debian 包 sysstat](https://packages.debian.org/trixie/sysstat) —— 版本 12.7.5-2
