---
title: ss 与 netstat 查看网络连接的区别与选择
date: 2026-10-05
category: tech/network
tags: [ss, netstat, 网络排查, 端口占用, iproute2, net-tools, TIME_WAIT]
status: open
---

## 问题

`ss` 和 `netstat` 都能看网络连接，参数长得也像，实际有什么区别？
什么场景该用哪个？为什么很多资料说「ss 比 netstat 快」，这个说法在什么条件下成立？

## 结论

两者查的是同一份内核数据（`/proc/net/*`），但**过滤语法和默认行为差别很大**：

- **`ss` 是 iproute2 自带**，原生支持按状态/地址/端口过滤（`ss -tn state established dst 1.2.3.4`），不需要 `grep`
- **`netstat` 是 net-tools**，过滤只能靠 `grep`；且 `-s` 参数语义与 `ss -s` 完全不同
- **性能**：连接数上万时 `ss` 快约 1.3~1.4 倍；连接数很少时两者差异不大，甚至 netstat 略快
- **新配置一律用 `ss`**，netstat 属于遗留工具

## 详细分析

### 一、默认行为完全不同

这是最容易踩的一点——**不加参数时两者含义不一样**。

```bash
ss        # 列出所有 socket：TCP + UDP + UNIX(domain)
netstat   # 只列出 TCP 连接的已建立部分
```

`ss` 裸跑会输出 `u_str` / `u_dgr`（UNIX domain socket），在有 dbus、systemd 的机器上
数量极其庞大——实测某台机器 `ss` 裸跑输出 47KB，其中绝大部分是 `u_str`。

**实际影响**：`ss` 裸跑基本没法用，必须显式指定协议类型：

```bash
ss -tan      # TCP + UDP + 监听
ss -tuln     # TCP/UDP 监听态
```

`netstat` 裸跑输出少，但只因为它压根不列 UNIX socket。

### 二、等价命令对照

| 用途 | ss | netstat |
|---|---|---|
| 所有监听的 TCP/UDP | `ss -tuln` | `netstat -tuln` |
| 看已建立连接 | `ss -tn state established` | `netstat -tn \| grep ESTAB` |
| 看监听 + 进程 | `ss -tulnp` | `netstat -tulnp \| grep LISTEN` |
| 只看某端口 | `ss -tn dst :8080` | `netstat -tn \| grep :8080` |
| 只看某对端 IP | `ss -tn dst 10.0.0.1` | `netstat -tn \| grep '10\.0\.0\.1'` |
| TCP 状态统计 | `ss -s` | **无对应**（`netstat -s` 是协议栈报文统计） |
| 带定时器信息 | `ss -tano` | 无对应 |

**输出列也不同**：`ss` 有 `Netid`（socket 类型）和 `State` 两列，`netstat` 只有 `Proto`，
TCP 状态混在最后一列。

### 三、状态过滤：ss 的原生语法

`ss` 可以把过滤条件下推给内核，不用 `grep`：

```bash
ss -tn state established                    # 已建立
ss -tn state time-wait                      # TIME_WAIT
ss -tn state listening                      # 监听
ss -tn state all
ss -tn dst 127.0.0.1                        # 对端地址
ss -tn src 192.168.1.0/24                   # 源地址
ss -tn sport = :8080                        # 源端口
ss -tn dport != :22                         # 目的端口排除
ss -tn dst 10.0.0.1 dport = :443            # 多条件组合
```

条件之间是**与**关系，可以叠加。`= :8080` 这种写法支持端口匹配（也可用 `dport 8080`）。

netstat 除了 grep 没有任何过滤手段。

### 四、`-s` 参数语义冲突（重点）

两者都支持 `-s`，但**含义完全不同**，脚本里最容易搞混：

```bash
$ ss -s
Total: 233
TCP:   91 (estab 17, closed 54, orphaned 0, timewait 53)
Transport Total     IP        IPv6
TCP          37        32         5
INET         50        39        11
```

→ **连接状态统计**（有多少 TCP 连接、状态分布）

```bash
$ netstat -s
Ip:
    Forwarding: 1
    28043931 total packets received
    3 with invalid addresses
    0 forwarded
...
```

→ **协议栈报文统计**（收发包数、错误数、路由统计）

**排 TIME_WAIT 堆积要看 `ss -s`，不是 `netstat -s`。**

### 五、常用排查场景

**1. 端口被谁占了**

```bash
sudo ss -tulnp | grep :8080
# 输出末尾直接带进程名和 pid：
# users:(("python3",pid=12345,fd=3))
```

netstat 同理但要自己 grep：

```bash
sudo netstat -tulnp | grep :8080
```

两者都需要 root（`-p` 读 `/proc/<pid>/fd`）。

**2. TIME_WAIT 堆积排查**

```bash
ss -s | head -2
# TCP: 91 (estab 17, ..., timewait 53)

ss -tan state time-wait | wc -l      # 精确计数
```

TIME_WAIT 大量堆积通常来自短连接场景（HTTP keep-alive 没配好、扫描器、端口探测）。
排查方向见文末「排错」。

**3. 谁在连我**

```bash
ss -tn state established dst 10.0.0.5      # 找出所有连向 10.0.0.5 的连接
ss -tn state established src 10.0.0.5      # 找出所有从 10.0.0.5 发起的
```

**4. 找僵死连接**

```bash
ss -tnp state established | grep -v 已知进程名
```

`ss -tnp` 把进程名直接贴在每行末尾，比 netstat 好 grep。

### 六、性能实测

`socket` 数量对两者差异影响很大。同一条命令跑 20 次的耗时：

**连接数少时（约 233 个 socket）**

| 命令 | 20 次耗时 |
|---|---|
| `ss -tan` | 0.164 s |
| `netstat -tan` | 0.084 s |

**netstat 更快。** 「ss 一定比 netstat 快」在这里不成立。

**连接数多时（约 10014 个 ESTABLISHED）**

| 命令 | 耗时 |
|---|---|
| `ss -tan` ×20 | 0.889 s |
| `netstat -tan` ×20 | 1.177 s |
| `ss -tanp` ×10 | 2.073 s |
| `netstat -tanp` ×10 | 2.853 s |

| 场景 | 优势方 | 差距 |
|---|---|---|
| 1 万连接，不带 `-p` | ss | 约 1.3 倍 |
| 1 万连接，带 `-p` | ss | 约 1.4 倍 |
| 两百来连接 | netstat | 约 2 倍（但绝对耗时都在百毫秒级） |

**怎么理解这个结果**：

- 两者都是遍历 `/proc/net/tcp` + `/proc/net/tcp6` 这类文本文件，`ss` 一次读取并解析，
  `netstat` 按 IPv4/IPv6 分多次读取——连接数越大，重复读取的代价越明显
- 带 `-p` 时两者都要逐个 socket 去关联 `/proc/<pid>/fd`，这个开销远大于解析本身，所以差距比例变化不大
- 连接数少时绝对耗时都在几十毫秒级，**人感知不到差异**，选哪个纯粹看功能
- **真正需要在意性能的场景是「上万个连接 + 高频查询」**（比如监控脚本每秒轮询一次），
  这时 `ss` 的优势才有实际意义

### 七、选型建议

| 场景 | 选择 |
|---|---|
| 新写的脚本、日常排查 | `ss`（功能是 netstat 超集，且没有过滤短板） |
| 连接数上万的高频查询 | `ss` |
| 查协议栈报文/错误统计 | `netstat -s`（`ss` 无对应功能） |
| 查 TIME_WAIT / 连接状态分布 | `ss -s` |
| 读老脚本、老文档 | 保持 `netstat`，行为兼容 |

**netstat 属于遗留工具**（来自独立的 `net-tools` 包），而 `ss` 随 `iproute2` 一起安装——
后者也是 `ip`、`tc`、`ip route` 等现代网络工具的同源工具包。新环境默认装 `iproute2`，
`net-tools` 在部分发行版上已是可选包甚至默认不装。

### 八、两者都没有的能力

这两个工具都只看 `/proc`，所以：

| 需求 | 用什么 |
|---|---|
| 谁发的这个包（按五元组） | `tcpdump` / `tshark` |
| 进程实际用了多少流量 | `nethogs` / `iftop` / `pidstat` |
| 连接的详细状态机跟踪 | `ss -ti`（看 TCP 拥塞窗口、RTT、重传等内部信息） |
| 历史连接记录 | 需要 eBPF / auditd / 日志 |

**特别提一个被低估的能力**：`ss -ti` 会输出每条连接的 TCP 内部状态，这是 netstat 完全没有的：

```bash
ss -tin dst 10.0.0.5
```

输出里包含 `rtt`、`cwnd`、`retrans`、`delivery_rate` 等，是排查「连接慢/卡顿」的关键信息。
把 `-i` 放在 `-t` 后面即可。

## 排错：ss 和 netstat 常见问题

**1. `ss -p` 看不到进程名**

`-p` 需要 root 读别人的 `/proc/<pid>/fd`：

```bash
sudo ss -tulnp
```

部分内核在非容器环境下对其他用户的进程仍会隐藏 `cmdline`，此时加上 `-p` 也可能只看到 `users:(("nginx",pid=123,fd=5))` 而没有完整路径。

**2. `ss -s` 显示的 TCP 数和 `ss -tan | wc -l` 对不上**

正常。`ss -s` 里的 `TCP:` 是内核统计的连接数（含所有状态和未命名空间隔离的部分），
而 `ss -tan` 受过滤条件影响。要精确计数就显式过滤：

```bash
ss -tan state established | wc -l
```

**3. `netstat -s` 里某个数字持续增长**

这是协议栈层面的错误计数，常见项：

| 项 | 含义 |
|---|---|
| `invalid addresses` | 收到格式错误的 IP 包 |
| `unknown protocol` | 协议号无法识别 |
| `truncated` | 缓冲区不足被截断的包 |
| `retransmits` | 重传次数，持续高说明链路丢包 |

配合 `ss -s` 看连接状态分布，两边交叉验证。

**4. 想找占用端口但查不到**

可能是：
- 端口被 UDP 占用（`-t` 漏了 UDP，加 `-u`）
- 端口被 IPv6 占用而你只看了 IPv4（`ss -tuln` 会同时列出 IPv4 和 IPv6 两行）
- 容器内的进程占用，宿主机的 `ss` 看不到，需要进容器查

## 实测记录

- 工具版本：`ss`（iproute2-6.15.0）、`netstat`（net-tools 2.10）
- 内核：Linux 6.12.107，Debian 13
- 性能对比在同一台机器上完成，分别在约 233 个 socket 和约 10014 个 ESTABLISHED 连接两种负载下测得
- 大连接数场景的负载由本机脚本构造：Python 监听 9999 端口并保持 5000 条 TCP 连接，双向各 5000 条
- 计时方式为 shell 内建 `time`，各命令执行 20 次（带 `-p` 的执行 10 次）

## 参考资料

- [ss(8) man page](https://man7.org/linux/man-pages/man8/ss.8.html)
- [netstat(8) man page](https://man7.org/linux/man-pages/man8/netstat.8.html)
- [iproute2 官方仓库](https://github.com/iproute2/iproute2)
- [proc(5) — /proc/net/tcp 的格式说明](https://man7.org/linux/man-pages/man5/proc.5.html)
- [五元组是什么：源目 IP、端口与协议，以及它在 NAT 与哈希分流里的作用](./2026-10-30-五元组是什么-源目IP端口与协议的作用.md)
