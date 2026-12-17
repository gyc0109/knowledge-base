---
title: BIRD 是什么：控制平面路由守护进程、配置语言与过滤器、birdc、选路算法，以及从静态路由到 BGP 的入门与逐项配置（eBGP/iBGP/路由反射/过滤/社区/上限）和邻居排错
date: 2026-09-24
category: tech/network
tags: [BIRD, BGP, BGP入门, 静态路由, eBGP, iBGP, 路由反射, birdc, 路由过滤, 过滤器, 路由守护进程, BGP配置, 安装, 排错]
status: open
---

## 问题

「BIRD 语法」指的是什么，想搞清楚 BIRD 的配置语言和 `birdc` 控制台怎么写。

**先避坑**：BIRD 这个缩写至少指两个毫不相干的东西——

1. **BIRD Internet Routing Daemon**（CZ.NIC 的 BGP 路由守护进程）——本篇讲的是这个
2. BIRD（text-to-SQL 基准测试，NeurIPS 2023）——完全无关

看到「BIRD 基准」「BIRD 榜」是第 2 个；看到「birdc」「路由」「BGP 配置」是第 1 个。

## 结论

BIRD 是 CZ.NIC 的开源**动态路由守护进程**：和别的路由器交换路由、算出路由表、把结果写进内核，本身不转发数据包。它有**两套完全不同的语法**——`bird.conf` 的自研配置语言（核心是过滤器语言），以及 `birdc` 控制台的 CLI 命令。过滤器语言最需要记住的三条：**必须以 `accept`/`reject` 结束**、**路由表条目是隐式参数**、**相等用 `=` 不是 `==`**。当前主流是 **2.x**。

想系统学 BIRD 的前置知识路径，见 [学 BIRD 需要哪些前置知识](./2026-09-24-学-BIRD-需要哪些前置知识.md)；只想看 BGP 怎么配，直接跳到下文「BGP 配置详解」。

## BIRD 是什么

### 一句话定义：名字、作者与许可证

**BIRD = BIRD Internet Routing Daemon**，纯 C 写的、GPLv2 的开源动态路由守护进程。

### 出身：从学生项目到 CZ.NIC 的主力路由守护进程

起源很接地气——**布拉格查理大学数学与物理学院的一个学生项目**，最初为 .cz 域名注册局（CZ.NIC）而写。设计目标就是收拾当年 `routed`、`GateD`、`Zebra`、`MRTD` 这批老路由守护进程的毛病，换来一个「干净的、可扩展、方便加新协议」的架构。

### 关键理解：它只做控制平面

普通 Linux/UNIX 系统只认你手工配的静态路由表，而现实网络是动态的。BIRD 补的就是这一块：

```
外部 BGP 邻居  ──►  协议实例（如 BGP）
                      │  import 过滤器（收 / 拒 / 改）
                      ▼
               路由表（按 nettype 分类）
                      │  选路算法挑出最优路由
                      │  export 过滤器
                      ▼
               协议实例（Kernel 协议）
                      ▼
               内核 FIB  ← 数据包在这里被真正转发
```

官方原话：**「BIRD 的心脏是路由表」**。它维护多张互相独立的表，每张只装一种网络类型。默认两张：`master4`（IPv4）和 `master6`（IPv6），其他要显式配。

- BGP 那一侧连的是 TCP socket（179）
- OSPF / Babel / RIP 连的是网络接口
- Kernel 协议连的是内核 API
- Static 什么都不连

**BIRD 自己不做转发**，路由表也不是内核 FIB——要同步靠 Kernel 协议。

### 选路算法：preference → 来源协议 → 同类型交给协议自己，以及第 4 条的坑

路由表里主键（对普通 IP 路由就是目标前缀）相同的候选路由，挑一条最好的。顺序：

1. 比 **preference**（人为设定的优先级）
2. 比**来源协议实例**的 preference
3. **同一协议类型**（如 BGP vs BGP）→ 交给该协议自己的算法（BGP 就是 LocalPref → AS_PATH 长度 → MED 那一套）
4. **不同协议类型**（BGP vs OSPF）→ **结果未定义**

**第 4 条是坑**：BIRD 不会替你决定 BGP 路由和 OSPF 路由谁更优，必须靠你在配置里用 `preference` 显式压出高下。

没被选中的路由不会丢弃，而是作为**次优路由**留着——最优的被撤回时直接顶上。

### 生态定位：和 FRRouting / OpenBGP / GoBGP 及厂商设备的对比

| | 谁 |
| --- | --- |
| 开源 | **BIRD**、FRRouting（Quagga 后继）、OpenBGP、GoBGP |
| 商业 | Cisco IOS-XR、JunOS、Arista EOS、Nokia SR OS |

特色是**轻**——单进程、内存占用小、配置语言表达力强。在「小到不值得上全套厂商设备」的场景（单 AS 的中小 ISP、实验室、云厂商边缘节点）优势明显。FRRouting 功能更全、生态更大；BIRD 更简洁。

### 什么时候会碰到它：BGP、anycast、GSLB 与 DNS 根服务镜像

- 配 BGP 时（ISP / 网络工程师）
- anycast、GSLB、DNS 根服务镜像——这些场景大量用 BIRD（DNS 侧的记录类型见 [DNS A 与 AAAA 记录详解](./2026-09-29-DNS-A与AAAA记录详解.md)）
- 读某个开源项目的部署文档，发现配置里一堆 `protocol bgp { ... }`——八成是 BIRD
- 搜索引擎优化、多活流量调度——本质都是改 BGP 宣告的路由

## 详细分析

BIRD 是 CZ.NIC 的开源路由守护进程（纯 C，GPLv2），最初为 .cz 域名注册局开发，现在全球 ISP、云厂商、大量站点拿它跑 BGP。它把选路结果同步进 Linux 内核 FIB。

下面用一张流程图概括 BIRD 从邻居收路由、经过滤器与选路、最终写入内核 FIB 或对外通告的完整链路：

```mermaid
flowchart TD
    P["外部 BGP 邻居（TCP 179）"] --> B["协议实例 protocol bgp（收）"]
    B --> IF["import 过滤器（收 / 拒 / 改）"]
    IF --> T["BIRD 路由表（master4 / master6）"]
    T --> S["选路算法（preference → 来源协议 → 同类型协议）"]
    S --> OF["export 过滤器"]
    OF --> K["协议实例 protocol kernel"]
    K --> F["内核 FIB（数据包在这里真正转发）"]
    OF --> BP["协议实例 protocol bgp（发）"]
    BP --> NB["对端 BGP 邻居"]
```

### 1. 配置语言基础：语句规则与 define / filter / function / protocol / template

语句一律 `;` 结尾，注释用 `#` 或 `/* */`，**关键字大小写不敏感**。顶层元素就是 protocol 块。

可定义的东西：`define`（常量）、`filter`、`function`、`protocol`，外加 `template`（复用协议模板）。

```bird
log syslog all;
router id 10.0.0.1;

protocol device { }

protocol kernel {
    learn on;
    scan time 5;
}

protocol direct {
    ipv4;
}

protocol static {
    ipv4;
    route 192.168.100.0/24 blackhole;
}

protocol bgp peer1 {
    local as 65000;
    neighbor 10.0.0.2 as 65001;

    ipv4 {
        import filter { if net ~ 172.16.0.0/12 then accept; reject; };
        export filter my_export_filter;
    };
}
```

`ipv4 { ... }` 这个块叫 **channel（通道）**，`import` / `export` 挂在上面。这是 BIRD **2.x 的核心结构**——2.0 相对 1.x 是破坏性大改，1.x 的 `import`/`export` 直接挂协议顶层。网上老博客的配置片段基本都是 1.x 语法。

`import` / `export` 接受五种写法：

| 写法 | 含义 |
| --- | --- |
| `all` | 全部放行 |
| `none` | 全部丢弃 |
| `filter 名字` | 套一个具名过滤器 |
| `filter { ... }` | 内联过滤器 |
| `where 布尔表达式` | 只要真值（2.0 新增，比 filter 简洁） |

### 2. 过滤器语言（重点）

#### 三条铁律

1. **过滤器必须以 `accept` 或 `reject` 结束。** 这是语法要求，漏写会直接编译失败；真正危险的是把最后的 `reject` 写成 `accept`——那才是全部放行。
2. **路由表条目是隐式参数。** 不需要声明参数，`net`、`bgp_path`、`source` 这些在过滤器里直接可用。
3. **相等是 `=`，不是 `==`。** BIRD 不是 C，这点几乎和所有语言都不一样。

```bird
filter my_filter {
    if net ~ 10.0.0.0/8 then {
        bgp_path.prepend(65000);
        accept;
    }
    reject;
}
```

#### 运算符表

| 运算符 | 含义 |
| --- | --- |
| `+` `-` `*` `/` | 整数算术 |
| `=` `!=` | 相等 / 不等（**不是 `==`**） |
| `<` `>` `<=` `>=` | 大小比较（字符串也支持） |
| `!` | 逻辑非 |
| `&&` `\|\|` | 逻辑与 / 或 |
| `~` | **重载的匹配运算符**，见下 |
| `!~` | `~` 的取反 |
| `defined(x)` | 可选属性是否存在 |
| `unset(x)` | 删除可选属性 |

**`~` 是最重要的符号**，按左右类型重载成不同含义：

| 左 ~ 右 | 含义 |
| --- | --- |
| 元素 ~ 集合 | 是否属于该集合 |
| `ip` ~ `prefix` | IP 是否落在前缀内 |
| `prefix` ~ `prefix` | 左边是否**比右边更 specific** |
| `bgppath` ~ `bgpmask` | AS 路径是否匹配掩码 |
| `number` ~ `bgppath` | 该数字是否在路径里 |
| `bgppath` ~ int 集合 | 路径里是否有任一 ASN 命中 |
| `pair` ~ `clist` | 该 community 是否在列表里 |
| `string` ~ `string` | shell 风格通配匹配 |

#### 前缀集合与区间

```bird
net ~ [ 10.0.0.0/8, 192.168.1.0/24 ]
net ~ [ 0.0.0.0/0{20,24} ]        # 掩码长度 20~24 的任意前缀
net ~ [ 10.0.0.0/8+ ]             # 10.0.0.0/8 及其所有子网
net ~ [ 10.0.0.0/8- ]             # 10.0.0.0/8 及其所有超网（等价 /0~ /8）
```

- `{low,high}` 写法：前缀匹配要求前 `min(len1,len2)` 位一致，且 `low <= len1 <= high`
- `+` = 本前缀加所有子网，`-` = 本前缀加所有超网
- 这是 Cisco `ge/le` 语法最直接的对应物（`ge 24` → `/24{24,32}`，`le 24` → `/24{0,24}`）

#### 路由属性与方法语法

| 属性 | 用途 | 方法 / 取值 |
| --- | --- | --- |
| `net` | 路由前缀 | `.ip` `.len` |
| `bgp_path` | AS 路径 | `.first` `.last` `.len` `.prepend(ASN)` `.delete(ASN)` `.filter(集合)` |
| `clist` | community 列表 | `.add()` `.delete()` `.filter()` `.len` `.empty` `.min` `.max` |
| `bgp_community` | 同上 | 同上 |
| `source` | 来源协议类型 | 比较 `RTS_STATIC` / `RTS_BGP` 等枚举 |
| `gw` / `proto` | 下一跳 / 来源协议 | **只读** |
| `dest` | 路由类型 | 只能改成 `BLACKHOLE` / `UNREACHABLE` / `PROHIBIT` |
| `ifname` / `ifindex` | 出接口 | 字符串 / 整数只读 |
| `preference` / `igp_metric` | 优先级 / IGP 度量 | 可写 |

#### AS 路径掩码 bgpmask

掩码用 `[` `]` 包起来，两端必须锚定（`=` 表示「正好停在这里」）：

```bird
if bgp_path ~ [= 65000 65001 =] then accept;   # 路径正好是 65000 65001
if bgp_path ~ [= 65000 * =] then accept;       # 65000 开头，后面任意
if bgp_path ~ [= 65000 * 65002 ? =] then accept;
```

- `*` = 任意长序列
- `?` = 恰好一个 ASN
- `+` = 前一项重复一次或多次（正则式）
- 掩码内可用整数表达式、区间、集合

#### 控制结构

```bird
if 条件 then 语句 [else 语句];                    # else 可省略
for [类型] 变量 in 表达式 do 语句;                  # 遍历 bgp_path / clist
case 表达式 { 2: ...; 3..5: ...; else: ...; }      # Pascal 风格 case
```

**只有 `bool` 能做 `if` 的条件。**

#### 数据类型

`bool`、`int`（无符号 32 位）、`pair`（16+16，community 用）、`quad`（router id）、`string`（不可变）、`bytestring`、`ip`、`prefix`（多种 nettype：`NET_IP4` / `NET_IP6` / `NET_VPN4` / `NET_ROA4` / `NET_FLOW4` 等）、`rd`、`ec` / `lc`（扩展社区 / 大社区）、`enum`、`bgppath`、`bgpmask`、`clist` / `eclist` / `lclist`。

其中只有 `clist` 系是可修改的集合类型（`.add` / `.delete` / `.filter`）。

#### 函数

```bird
function is_my_asn() -> bool {
    return bgp_path.first = 65000;
}

filter f {
    if is_my_asn() then accept;
    reject;
}
```

C 风格调用，支持直接递归，用 `return` 返回值。**函数 vs 过滤器**：函数有参数和 `return`，过滤器靠 `accept`/`reject` 隐式返回路由。

#### RPKI 校验（2.0 起）

```bird
if roa_check(roa_table) != ROA_VALID then reject;
if roa_check(roa_table, 10.0.0.0/8, 65000) != ROA_VALID then reject;
```

返回 `ROA_UNKNOWN` / `ROA_INVALID` / `ROA_VALID`。2.0.15+ 还有 ASPA：`aspa_check_downstream()` / `aspa_check_upstream()`，返回 `ASPA_UNKNOWN` / `ASPA_INVALID` / `ASPA_VALID`。

### 3. birdc：UNIX socket 通信、常用查询、重配置与协议控制

BIRD 跑起来后通过 UNIX domain socket 通信，默认 `/run/bird/bird.ctl`。

```bash
birdc -r                 # 受限模式，只允许 show（脚本/监控用这个）
birdc -v                 # 附带数字返回码
birdc -s /path/to.ctl    # 指定 socket
birdc                    # 交互式，? 看帮助，Tab 补全，有历史
birdcl                   # 轻量版，无 readline 依赖，无编辑/历史
```

配置里可以开额外 socket（**没有重复检查，配重了 BIRD 会行为异常**）：

```bird
cli "safe" { restrict; };   # 直接在配置时限制为只读，比连上来再 restrict 更可靠
```

#### 常用查询

| 命令 | 用途 |
| --- | --- |
| `show status` | 版本、运行时长、上次重配置时间 |
| `show protocols [all]` | 协议实例及状态（排 BGP 邻居第一站） |
| `show interfaces [summary]` | 接口列表 |
| `show route for 10.0.0.5` | 转发到该地址**实际用的那条**路由 |
| `show route in 10.0.0.0/8` | **覆盖该前缀的所有**路由（和 `for` 不同！） |
| `show route protocol bgp1` | 某协议相关的路由 |
| `show route export bgp1` | 该协议**对外通告**的路由 |
| `show route filtered` | 被 `import keep filtered` 保留的路由 |
| `show route count` | 只出统计数字 |
| `show symbols` | 列出所有已定义的符号 |

`show route` 的完整开关很多，组合起来容易乱，常用的还有 `table <名字>`、`filter <名字>`、`where <条件>`、`preexport`（跳过 export filter）、`noexport`（只显示被 export filter 拒绝的）。

#### 重配置

```bird
configure                      # 重读配置
configure check                # 只做语法检查，不生效
configure soft                 # 平滑重载，尽量不重启协议
configure confirm              # 确认（取消自动回滚定时器）
configure undo                 # 回滚到上一份配置
```

**`configure` 默认会启动 300 秒的自动回滚定时器**——超时没执行 `configure confirm` 就自动 `undo` 回旧配置。这是防手滑的保险丝，改大配置时务必记得 confirm。

#### 协议控制

```bird
enable|disable|restart bgp1
reload in bgp1                # 重新 import（对 BGP 触发 route refresh）
reload out bgp1               # 重新 export
reload filters in bgp1        # 2.0：只重跑过滤器，不重启协议
```

`reload in` 可能失败（比如对端不支持 route refresh），此时 re-export 也会被跳过。

#### 返回码约定

**这里有个流传很广的错误**：BIRD 用的是 **4 位码**分组，不是 3 位的 `100-` / `200-` 前缀。

| 前缀 | 含义 |
| --- | --- |
| `0xxx` | 操作成功 |
| `1xxx` | 表格数据行 |
| `2xxx` | 表格标题行 |
| `8xxx` | 运行时错误（`8001` = route not found） |
| `9xxx` | 解析时错误（命令过长、语法错误） |

输出里以 `<空格>` 开头的是续行，以 `+` 开头的是守护进程主动推送的（spontaneous printout）。

### 4. 版本坑：2.x 相对 1.6 的破坏性改动与三套文档的对应关系

- **2.x 是当前主流**。2.0 相对 1.6 是**破坏性大改**（channel 机制、配置结构全变），网上老配置片段照抄会解析失败。
- 官方文档站有 1.6 / 2.0 / 3.0 三套文档（`?get_doc&v=20&f=bird-5.html` 这样的 URL）。**3.0 未查到稳定版发布公告**，用之前先确认实际版本，别拿 3.0 文档配 2.x。

### 5. 上手顺序

BIRD 的配置**不能靠肉眼验**，语法写错的表现往往是「静默不生效」而不是报错。
改完先过一遍语法检查，确认没问题再 reload：

```bash
birdc configure check      # 只检查语法，不应用
birdc configure confirm    # 确认应用
# 或者直接检查完热加载
birdc configure            # 交互式逐条确认
```

### 6. 安装与最小可运行配置

下面用一次会话时序说明下文两台路由器（A 10.0.0.1 / AS 65000 与 B 10.0.0.2 / AS 65001）按最小配置建立 eBGP 邻居并交换路由的过程：

```mermaid
sequenceDiagram
    participant RA as 路由器 A 10.0.0.1 AS 65000
    participant RB as 路由器 B 10.0.0.2 AS 65001
    RA->>RB: TCP 179 三次握手
    RA->>RB: OPEN，本端 AS 65000，Router ID 10.0.0.1
    RB->>RA: OPEN，本端 AS 65001，Router ID 10.0.0.2
    RA->>RB: KEEPALIVE
    RB->>RA: KEEPALIVE
    Note over RA,RB: 会话进入 Established
    RA->>RB: UPDATE 宣告 192.0.2.0/24
    RB->>RA: UPDATE 宣告 198.51.100.0/24
```

#### 安装

| 系统 | 命令 | 配置文件 |
|---|---|---|
| Debian / Ubuntu | `apt install bird2` | `/etc/bird/bird.conf` |
| RHEL / CentOS | `dnf install bird` | `/etc/bird.conf` |

装完先确认版本，2.x 和 1.x 配置不兼容：

```bash
bird --version
systemctl enable --now bird      # 服务名以发行版包为准，通常是 bird
```

#### 两台路由器跑通 eBGP 的最小配置

路由器 A（10.0.0.1，AS 65000）：

```bird
router id 10.0.0.1;
log syslog all;

protocol device { }

protocol kernel {
    ipv4 { export all; };
}

protocol static {
    ipv4;
    route 192.0.2.0/24 blackhole;
}

protocol bgp peer1 {
    local as 65000;
    neighbor 10.0.0.2 as 65001;

    ipv4 {
        import all;
        export all;
    };
}
```

路由器 B（10.0.0.2，AS 65001）镜像配置，只改 `router id`、`local as`、`neighbor` 和静态路由：

```bird
router id 10.0.0.2;

protocol static {
    ipv4;
    route 198.51.100.0/24 blackhole;
}

protocol bgp peer1 {
    local as 65001;
    neighbor 10.0.0.1 as 65000;

    ipv4 {
        import all;
        export all;
    };
}
```

要点：

- `router id` 必须是唯一的 IPv4 形式地址，BGP 靠它防环；
- eBGP 默认要求邻居**直连**（TTL=1），跨设备要配 `multihop`；
- 实验里用 `import all; export all;`，生产必须换成过滤器；
- `protocol kernel` 负责把 BIRD 选出的路由写进内核 FIB，没有它 `ip route` 看不到结果。

#### 检查与加载

```bash
bird -p -c /etc/bird/bird.conf     # 只解析配置，不启动
systemctl restart bird             # 或 birdc configure
birdc show protocols
```

`-p` 是最省事的语法检查：配置写错时它直接报行号，不用先起服务再回滚。

## BGP 配置详解

### 零、先建立直觉：静态路由 vs BGP

只会静态路由，理解 BGP 最快的路径是**先看两种写法解决同一个问题**。

拓扑：

```
R1（AS 65001）                           R2（AS 65002）
192.168.1.0/24 ── 10.0.0.1 ── 10.0.0.2 ── 192.168.2.0/24
                        互联 /30
```

#### 静态路由的写法

R1 要能到 `192.168.2.0/24`：

```bash
ip route add 192.168.2.0/24 via 10.0.0.2
```

R2 反向加一条：

```bash
ip route add 192.168.1.0/24 via 10.0.0.1
```

两句话就能通，问题在于：

- 对端网段一多，逐条写不现实；
- 对端链路断了，静态路由不会自己消失，流量被黑洞；
- 多上游时，无法表达「A 优先、B 备份」这类策略；
- 上游做流量工程（prepend、community），静态路由完全感知不到。

#### BGP 的写法（BIRD）

R1：

```bird
router id 10.0.0.1;

protocol device { }

protocol kernel {
    ipv4 { export all; };
}

protocol direct {
    ipv4;                             # 把本机直连网段（192.168.1.0/24）放进 BIRD 表
}

protocol bgp r2 {
    local as 65001;
    neighbor 10.0.0.2 as 65002;

    ipv4 {
        import all;
        export filter {
            if net = 192.168.1.0/24 then accept;   # 只把本端 LAN 发出去
            reject;
        };
    };
}
```

R2 镜像配置：`local as 65002`、`neighbor 10.0.0.1 as 65001`，`direct` 协议把 `192.168.2.0/24` 放进 BIRD 表。

这里假设 R1 的 LAN 接口已经配了 `192.168.1.1/24`，`direct` 会自动把直连网段放进 BIRD 表；如果要宣告的是聚合网段或非直连网段，用 `static` 或 `aggregate` 代替 `direct`。

#### 逐行解释

| 配置 | 作用 | 关键点 |
|---|---|---|
| `router id 10.0.0.1;` | BGP 的 Router ID | 必须是唯一的 32 位值（写成 IPv4 形式）；参与 OPEN、选路和防环 |
| `protocol device { }` | 扫描本机接口 | BIRD 靠它知道有哪些接口；没有它，`direct` 和下一跳解析都会出问题 |
| `protocol kernel { ipv4 { export all; }; }` | 把 BIRD 选出的路由写进内核 FIB | `export all` 表示不过滤；生产环境应只导出 BGP 路由，避免和直连路由重复 |
| `protocol direct { ipv4; }` | 把直连网段放进 BIRD 表 | 它只「读」内核里已有的直连路由，不负责把它们再写回内核 |
| `protocol bgp r2 { ... }` | 定义一个名为 `r2` 的 BGP 实例 | 名字只是本地标识，不参与协议 |
| `local as 65001;` | 本端 AS | 会写进 OPEN 报文；eBGP 导出时自动 prepend 到 AS_PATH |
| `neighbor 10.0.0.2 as 65002;` | 对端地址和期望的 AS | AS 不匹配时 OPEN 失败，会话起不来 |
| `ipv4 { ... }` | IPv4 unicast channel | BIRD 2.x 必须用 channel 结构；1.x 的写法是直接挂在协议下 |
| `import all;` | 接受对端发来的所有路由 | 实验够用；生产要加前缀、AS_PATH、bogon 过滤 |
| `export filter { ... }` | 决定哪些路由发给对端 | 过滤器最后必须 `accept` 或 `reject` |
| `if net = 192.168.1.0/24 then accept;` | 精确匹配本端 LAN | 要包含子网用 `net ~ [ 192.168.1.0/24+ ]` |
| `reject;` | 其余全部不发 | 漏写会编译失败；把这里写成 `accept` 才是全部宣告 |

**这段配置没做的事**：

- 没有 IPv6（只有 `ipv4` channel）；
- 没有认证（`password`）；
- 没有路由数量上限（`import limit`）；
- 没有 import 过滤（`import all` 全收）；
- 没有 `multihop`，所以要求 10.0.0.1 和 10.0.0.2 直连；
- 没有 `source address`，多出口时可能选错源地址。

跑起来之后，R2 的 BGP 表里会出现 `192.168.1.0/24`，下一跳 `10.0.0.1`，AS_PATH 是 `65001`。

#### 两种思路的根本区别

| | 静态路由 | BGP |
|---|---|---|
| 路由从哪来 | 你手写 | 邻居主动告诉你 |
| 对端变化 | 不知道，需要人工改 | 通过 UPDATE 自动增删 |
| 多路径选路 | 靠 metric，表达力有限 | LocalPref / AS_PATH / MED / community |
| 防环 | 靠人 | AS_PATH 天然防环 |
| 规模 | 几条到几十条 | 几十万条（全球 BGP 表） |
| 适合 | 末端网络、默认路由 | AS 之间、多上游、多活 |

**BGP 不是「自动发现所有路由」**：你仍然要决定「宣告哪些网段」（静态路由或 `network`/`aggregate`），也要决定「收进来之后怎么过滤」。BGP 解决的是**邻居之间如何交换和选择**，不是替你发现 LAN。

#### BGP 是「路径向量」协议

三种动态路由的思路：

| 类型 | 代表 | 邻居告诉你什么 | 缺点 |
|---|---|---|---|
| 距离向量 | RIP | 到目标有多远 | 慢收敛、计数到无穷 |
| 链路状态 | OSPF | 全网拓扑，各自算最短路 | 规模大时 LSDB 爆炸 |
| **路径向量** | **BGP** | **到目标经过哪些 AS** | 策略复杂、收敛慢 |

BGP 的 UPDATE 里带的是**完整 AS 路径**，不是单纯的距离。这带来两个好处：

1. **防环**：路由里出现自己的 AS，直接丢弃；
2. **可做策略**：可以按「经过谁」「多长」「带什么 community」来决定收不收、发不发、优先谁。

#### AS、eBGP 与 iBGP

- **AS（自治系统）**：一个机构统一管理的一组网络，有唯一 ASN；
- **eBGP**：两个不同 AS 之间建邻居；
- **iBGP**：同一个 AS 内部建邻居，用来把外部路由传给边界路由器。

iBGP 有两条铁律，初学先记住：

- 从 iBGP 邻居学到的路由，**不能再发给另一个 iBGP 邻居**（所以要全互联或路由反射）；
- iBGP **不改变下一跳**，要确保下一跳在 AS 内可达。

#### BGP 会话怎么建立

BGP 跑在 **TCP 179** 上，建立过程四步：

```
TCP 三次握手
  → OPEN（交换 ASN、Router ID、能力）
    → KEEPALIVE（确认存活）
      → Established（开始交换 UPDATE）
```

下图是 BGP 有限状态机，状态名和 `birdc show protocols` 里的短名一致：

![BGP 有限状态机：Idle、Connect、Active、OpenSent、OpenConfirm、Established](../../assets/bgp-fsm.svg)

*图：BGP FSM illustration。作者 Johannes Rössel，[CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/)，来自 [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:BGP_FSM.svg)，未修改。*

四种消息：

| 消息 | 作用 |
|---|---|
| `OPEN` | 建邻居，交换 ASN、Router ID、hold time |
| `UPDATE` | 宣告/撤销路由，携带路径属性 |
| `KEEPALIVE` | 保活，通常是 hold time 的 1/3（标准默认 hold 180 / keepalive 60） |
| `NOTIFICATION` | 出错关闭会话，带错误码 |

看到邻居卡在 `Connect`/`Active`，通常是 TCP 不通；卡在 `OpenSent`/`OpenConfirm`，通常是 AS、Router ID、认证不匹配。

### 一、一个 BGP 实例的骨架

```bird
protocol bgp <名字> {
    local [地址] as <本端 AS>;
    neighbor <对端地址> as <对端 AS>;

    <传输与定时器选项>;

    ipv4 {
        import ...;    # 从邻居收进来，进入 BIRD 路由表
        export ...;    # 从 BIRD 路由表发出去
    };
}
```

两个方向必须分清：

| 方向 | 含义 | 常见错误 |
|---|---|---|
| `import` | 邻居 → BIRD 路由表 | 写反了，导致「收到的路由进不来」 |
| `export` | BIRD 路由表 → 邻居 | 写反了，导致「本端有路由但对端收不到」 |

**建议显式写 `import`/`export`**，不要依赖默认值。默认通常是 `all`，但生产环境永远应该用过滤器。

### 二、eBGP 逐行拆解

```bird
protocol bgp upstream1 {
    local as 65000;                  # 本端 AS
    neighbor 203.0.113.1 as 64500;   # 对端地址 + 对端 AS

    multihop 2;                      # 非直连时放宽 TTL（直连可去掉）
    source address 192.0.2.10;       # 指定建连源地址
    password "secret";               # TCP MD5 认证（对端也要配）
    hold time 90;                    # 保持时间
    keepalive time 30;               # 保活间隔

    ipv4 {
        import filter {
            if bgp_path.first != 64500 then reject;   # 第一条 AS 必须是上游
            if net.len > 24 then reject;              # 拒收比 /24 更细的路由
            accept;
        };

        export filter {
            if net ~ [ 192.0.2.0/24 ] then accept;    # 只宣告自己的网段
            reject;
        };

        import limit 1000 action restart;             # 路由数上限，防路由泄露
        import keep filtered;                         # 保留被拒路由，便于排查
    };
}
```

几个参数的含义：

| 参数 | 作用 |
|---|---|
| `local ... as ...` | 本端 AS；带地址时同时指定 BGP 源地址 |
| `neighbor ... as ...` | 对端地址和 AS；AS 不匹配会话起不来 |
| `multihop N` | eBGP 非直连时把 TTL 放宽到 N |
| `source address` | 多网卡/多地址时指定建连源 |
| `password` | TCP MD5，两端必须一致 |
| `hold time` / `keepalive time` | 默认 90 / 30 秒，通常不用改 |
| `import limit` | 超过上限的动作：`warn` 只告警、`block` 停止导入、`restart` 重启会话 |
| `import keep filtered` | 把被 import 拒绝的路由留在内存里，`show route filtered` 能看 |

### 三、iBGP 与路由反射

iBGP 邻居的 AS 和本端相同：

```bird
protocol bgp ibgp_rr {
    local as 65000;
    neighbor 10.0.0.3 as 65000;
    source address 10.0.0.1;

    rr client;                       # 把对端标记为路由反射客户端
    rr cluster id 10.0.0.1;          # 集群 ID，防环

    ipv4 {
        import all;
        export filter {
            bgp_next_hop = 10.0.0.1; # iBGP 不自动改下一跳，RR 要显式设
            accept;
        };
    };
}
```

三个要点：

1. **iBGP 不改变下一跳**——从 eBGP 学来的路由传给 iBGP 邻居时，下一跳仍然是外部地址，对端可能不可达，所以 RR 通常要 `bgp_next_hop = <自己>`；
2. **`rr client` + `rr cluster id`** 是路由反射器的标配，cluster id 用来防止反射环路；
3. 非 RR 的全互联 iBGP 也需要处理下一跳，否则会出现「路由有、但下一跳不可达」。

### 四、import/export 过滤器：六种最常用写法

#### 1. 只收默认路由

```bird
import filter {
    if net = 0.0.0.0/0 then accept;
    reject;
};
```

#### 2. 只收自己的/客户的网段

```bird
import filter {
    if net ~ [ 203.0.113.0/24+ ] then accept;
    reject;
};
```

`+` 表示该前缀及其所有子网。

#### 3. 拒收 bogon 和过细路由

```bird
import filter {
    if net ~ [ 0.0.0.0/8, 10.0.0.0/8, 127.0.0.0/8,
               169.254.0.0/16, 172.16.0.0/12, 192.168.0.0/16,
               224.0.0.0/3 ] then reject;
    if net.len > 24 then reject;
    accept;
};
```

#### 4. 防 AS 环

```bird
import filter {
    if bgp_path ~ [= * 65000 * =] then reject;   # 路径里出现自己的 AS
    accept;
};
```

`[= * 65000 * =]` 表示「路径中任意位置出现 65000」。

#### 5. 对某个上游做 prepend

```bird
export filter {
    if net ~ [ 192.0.2.0/24 ] then {
        bgp_path.prepend(65000);
        bgp_path.prepend(65000);
        accept;
    }
    reject;
};
```

prepend 两次会让 AS_PATH 变长，对端选路时优先级降低。

#### 6. 用社区打标签

```bird
# 收到带 (64500, 100) 的路由，抬高本地优先级
import filter {
    if (64500, 100) ~ bgp_community then bgp_local_pref = 200;
    accept;
};

# 对外宣告时打上自己的社区
export filter {
    if net ~ [ 192.0.2.0/24 ] then {
        bgp_community.add((65000, 100));
        accept;
    }
    reject;
};
```

### 五、BGP 属性怎么改

| 属性 | 在哪改 | 作用 | 注意 |
|---|---|---|---|
| `bgp_local_pref` | import | 本地优先级，越大越优 | **只在 iBGP 内传递，不发给 eBGP** |
| `bgp_med` | export | 多出口度量，越小越优 | 只在**同一个邻居 AS** 内比较 |
| `bgp_path.prepend(ASN)` | export | 加长 AS_PATH，降低优先级 | 加的是自己的 AS |
| `bgp_community.add((ASN, 值))` | export/import | 打标签，供策略匹配 | 需要上下游约定含义 |
| `bgp_next_hop` | export | 改下一跳 | iBGP/RR 常用 |
| `preference` | import | BIRD 自己的选路优先级 | **不是 BGP 属性，不会发给邻居** |

区分这两个最容易混：

- **`preference` 是 BIRD 内部的**，只在 BIRD 选路时用；
- **`bgp_local_pref` 是 BGP 属性**，在 AS 内传递（iBGP），eBGP 邻居看不到。

### 六、常用协议选项

| 选项 | 用途 |
|---|---|
| `multihop N` | eBGP 非直连 |
| `source address IP` | 指定建连源地址 |
| `password "..."` | TCP MD5 认证 |
| `passive on` | 只被动接受，不主动发起 |
| `direct` | 声明邻居直连 |
| `gateway recursive` | 在 channel 里递归解析下一跳 |
| `ttl security on` | GTSM，校验 TTL 防伪造 |
| `bfd on` | 启用 BFD 快速故障检测（需先有 `protocol bfd`） |
| `hold time` / `keepalive time` | BGP 定时器 |
| `connect delay time` | 建连重试间隔 |
| `startup hold time` | 启动后等待时间 |
| `error wait time` / `error forget time` | 错误退避 |
| `disable after error on` | 出错后禁用协议，避免反复重连 |
| `graceful restart on` | 平滑重启 |
| `rr client` / `rr cluster id` | 路由反射 |
| `rs client` | IXP 路由服务器模式 |
| `confederation N` / `confederation member` | BGP 联盟 |
| `add paths tx/rx` | ADD-PATH（BIRD 2.0.8+） |
| `extended next hop on` | 扩展下一跳编码 |

### 七、路由数量保护

```bird
ipv4 {
    import limit 1000 action restart;
    import keep filtered;
    export limit 500 action warn;
};
```

| 动作 | 行为 |
|---|---|
| `warn` | 只记日志，继续接收 |
| `block` | 超过上限后停止导入 |
| `restart` | 超过上限后重启 BGP 会话 |

`import keep filtered` 会占用额外内存，但排查「为什么这条路由被拒了」时非常有用，配合 `birdc show route filtered` 看。

### 八、选路：BIRD preference 与 BGP 自己的算法

BIRD 先比 `preference`，再比来源协议；**同一协议类型**（BGP vs BGP）才交给 BGP 自己的决策过程：

```
最高 LocalPref
  → 最短 AS_PATH
    → 最低 Origin（IGP < EGP < INCOMPLETE）
      → 最低 MED（仅同一邻居 AS 内比较）
        → eBGP 优先于 iBGP
          → 到下一跳的 IGP metric 最小
            → Router ID 最小
```

想让某条 BGP 路由压过 OSPF，不要指望 BGP 算法——用 BIRD 的 `preference` 显式设置，或者用 `bgp_local_pref` 在 BGP 内部比较。

### 九、双上游的例子

```bird
protocol bgp upstream_a {
    local as 65000;
    neighbor 203.0.113.1 as 64500;

    ipv4 {
        import filter {
            bgp_local_pref = 200;      # A 优先
            accept;
        };
        export filter {
            if net ~ [ 192.0.2.0/24 ] then accept;
            reject;
        };
    };
}

protocol bgp upstream_b {
    local as 65000;
    neighbor 198.51.100.1 as 64501;

    ipv4 {
        import filter {
            bgp_local_pref = 100;      # B 备份
            accept;
        };
        export filter {
            if net ~ [ 192.0.2.0/24 ] then accept;
            reject;
        };
    };
}
```

两条路由都进 BIRD 表，LocalPref 高的 A 成为最优，B 作为次优保留；A 断开时 B 自动顶上。

### 十、配置完怎么验证

```bash
birdc show protocols all upstream1     # 状态、AS、定时器、导入导出路由数
birdc show route                       # BIRD 表里的最优路由
birdc show route export upstream1      # 实际发给该邻居的路由
birdc show route filtered              # 被 import 拒绝的路由
ip route | grep 192.0.2.0              # Kernel 协议是否写进内核
```

## 排错：BGP 邻居起不来

**现象**：`birdc show protocols` 里邻居长时间停在 `Connect` / `Active` / `OpenSent`，或者显示 `Established` 但路由表是空的。

**排查步骤**：

1. **看协议状态和最后一列原因**

   ```bash
   birdc show protocols all peer1
   ```

   状态机：`Idle → Connect → Active → OpenSent → OpenConfirm → Established`。

2. **TCP 179 通不通**

   ```bash
   nc -vz 10.0.0.2 179
   ```

   不通 → 先查三层可达、ACL/防火墙、邻居地址是否写错。

3. **AS 号和 router id 是否匹配**

   - 两边 `local as` / `neighbor ... as` 必须互为对方；
   - 两台设备的 `router id` 不能相同；
   - eBGP 跨跳要加 `multihop`，否则 TTL=1 的包到不了。

4. **认证和定时器**

   配了 `password` 就两边都配；hold time 差异过大会导致会话反复重建。

5. **Established 但没路由**

   ```bash
   birdc show route
   birdc show route export peer1
   birdc show route filtered
   ```

   看是 import 被过滤、export 没放行，还是下一跳不可达。

**修复命令（按原因）**：

```bird
# AS 写错
protocol bgp peer1 {
    local as 65000;
    neighbor 10.0.0.2 as 65001;
}

# 跨跳 eBGP
protocol bgp peer1 {
    multihop 2;
    neighbor 10.0.0.2 as 65001;
}

# 加认证
protocol bgp peer1 {
    password "secret";
}
```

**验证方案**：

```bash
birdc show protocols all peer1     # 状态 Established，BGP state 正常
birdc show route                   # 能看到对端宣告的前缀
ip route | grep 198.51.100.0       # Kernel 协议已写进内核
```

## 参考资料

- [BIRD 2.0 User's Guide — 第 3 章 Configuration](https://bird.network.cz/?get_doc&f=bird-3.html&v=20)（全局选项、协议选项、channel 选项）
- [BIRD 2.0 User's Guide — 第 4 章 Remote control（birdc）](https://bird.network.cz/?get_doc&f=bird-4.html&v=20)
- [BIRD 2.0 User's Guide — 第 5 章 Filters](https://bird.network.cz/?get_doc&f=bird-5.html&v=20)
- [BIRD 3.0 User's Guide — 第 4 章 Remote control](https://bird.network.cz/?get_doc&f=bird-4.html&v=30)
- [reply_codes — 返回码定义（GitHub）](https://raw.githubusercontent.com/CZ-NIC/bird/master/doc/reply_codes)
- [CZ-NIC/bird 仓库](https://github.com/CZ-NIC/bird)
