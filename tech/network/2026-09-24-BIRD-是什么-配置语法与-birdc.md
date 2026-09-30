---
title: BIRD 是什么：只做控制平面的路由守护进程，配置语言、过滤器语法、birdc 与选路算法
date: 2026-09-24
category: tech/network
tags: [BIRD, BGP, birdc, 路由过滤, 过滤器, 路由守护进程]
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

想系统学 BIRD 的前置知识路径，见 [学 BIRD 需要哪些前置知识](./2026-09-24-学-BIRD-需要哪些前置知识.md)。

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

1. **过滤器必须以 `accept` 或 `reject` 结束。** 最后一条语句决定结果——**忘写结尾的 `reject` = 放行全部**，这是最常见的翻车点。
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

## 参考资料

- [BIRD 2.0 User's Guide — 第 3 章 Configuration](https://bird.network.cz/?get_doc&f=bird-3.html&v=20)（全局选项、协议选项、channel 选项）
- [BIRD 2.0 User's Guide — 第 4 章 Remote control（birdc）](https://bird.network.cz/?get_doc&f=bird-4.html&v=20)
- [BIRD 2.0 User's Guide — 第 5 章 Filters](https://bird.network.cz/?get_doc&f=bird-5.html&v=20)
- [BIRD 3.0 User's Guide — 第 4 章 Remote control](https://bird.network.cz/?get_doc&f=bird-4.html&v=30)
- [reply_codes — 返回码定义（GitHub）](https://raw.githubusercontent.com/CZ-NIC/bird/master/doc/reply_codes)
- [CZ-NIC/bird 仓库](https://github.com/CZ-NIC/bird)
