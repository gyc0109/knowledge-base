---
title: ipset 命令详解：hash/bitmap/list 各集合类型怎么选、create/add/test/save/restore 常用命令、和 iptables 的 set 匹配、动态黑白名单与开机持久化
date: 2026-11-30
category: tech/network
tags: [ipset, iptables, nftables, 防火墙, 黑名单, 白名单, hash:ip, hash:net, timeout, netfilter, Linux]
status: resolved
---

## 问题

`ipset` 是干什么的？它和直接写 iptables 规则有什么区别？`hash:ip`、`hash:net`、`bitmap:ip`、`list:set` 这些类型怎么选？怎么和 iptables 配合做动态黑白名单？重启后怎么保住集合？

## 结论

**ipset 是内核里的「IP 集合」管理器**：把成千上万个 IP/网段/端口存进一张哈希表，iptables 用**一条规则**匹配整张表。

```
不用 ipset：10000 个 IP → 10000 条 iptables 规则 → 每个包线性遍历，越来越慢
用 ipset：  10000 个 IP → 1 条 iptables 规则 + 1 张哈希表 → O(1) 查找
```

三个核心价值：

1. **性能**：哈希查找是 O(1)，规则数量不随 IP 数增长；
2. **动态**：增删 IP 不用改 iptables 规则，`ipset add/del` 立即生效；
3. **可维护**：黑白名单可以独立保存、恢复、原子替换。

最常用的五条命令：

```bash
ipset create blocklist hash:ip          # 建集合
ipset add blocklist 203.0.113.10        # 加 IP
ipset test blocklist 203.0.113.10       # 查是否存在
ipset list blocklist                    # 看内容
ipset save > /etc/ipset.conf            # 保存
```

iptables 侧只写一条：

```bash
iptables -I INPUT -m set --match-set blocklist src -j DROP
```

## 详细分析

### 一、为什么需要 ipset：线性规则 vs 哈希集合

下图展示一个包经过 ipset 规则时的匹配路径：规则只有一条，查找落到哈希表上。

```mermaid
flowchart TD
    P["到达的包"] --> R["INPUT 链的一条规则：-m set --match-set blocklist src"]
    R --> Q{"在哈希表 blocklist 中查找"}
    Q -->|"命中"| D["-j DROP"]
    Q -->|"未命中"| N["继续匹配后续规则"]
```

iptables 的规则是**顺序链表**，每个包从第一条开始逐条匹配：

```
包 → 规则1 → 规则2 → 规则3 → ... → 规则10000
```

10000 条 IP 封禁规则，意味着最坏情况下每个包要做 10000 次比较。流量一大，CPU 全耗在 `netfilter` 上。

ipset 把这部分变成一次哈希查找：

```
包 → 规则：src 是否在 blocklist？ → 哈希表 O(1) → 命中/不命中
```

| | 纯 iptables 规则 | ipset |
|---|---|---|
| 1 万条 IP | 1 万条规则，线性匹配 | 1 条规则 + 1 张表 |
| 查找复杂度 | O(n) | O(1)（哈希） |
| 动态增删 | 每次改规则链 | `ipset add/del` |
| 内存 | 规则项本身 | 哈希桶 + 条目，可控 |
| 适用规模 | 几十到几百条 | 几万到几百万条 |

**结论：超过几百条 IP 的封禁/放行列表，就应该上 ipset。**

### 二、命令总览

| 目的 | 命令 |
|---|---|
| 创建集合 | `ipset create <名称> <类型> [选项]` |
| 添加条目 | `ipset add <名称> <条目> [timeout N]` |
| 删除条目 | `ipset del <名称> <条目>` |
| 测试是否存在 | `ipset test <名称> <条目>` |
| 列出集合 | `ipset list [名称]` |
| 只列名称 | `ipset list -n` |
| 简洁输出 | `ipset list -t` |
| 清空条目 | `ipset flush [名称]` |
| 删除集合 | `ipset destroy [名称]` |
| 重命名 | `ipset rename <旧名> <新名>` |
| 原子交换 | `ipset swap <集合A> <集合B>` |
| 导出 | `ipset save [名称]` |
| 导入 | `ipset restore -exist < 文件` |
| 版本 | `ipset version` |

`test` 的返回值可以直接用在脚本里：

```bash
if ipset test blocklist 203.0.113.10; then
  echo "在黑名单里"
fi
```

### 三、集合类型怎么选

| 类型 | 存什么 | 条目示例 | 典型用途 |
|---|---|---|---|
| `hash:ip` | 单个 IP | `203.0.113.10` | 黑白名单、动态封禁 |
| `hash:net` | CIDR 网段 | `203.0.113.0/24` | 国家/机房/云厂商网段 |
| `hash:ip,port` | IP + 端口 | `203.0.113.10,tcp:80` | 按源 IP + 目的端口匹配 |
| `hash:net,port` | 网段 + 端口 | `10.0.0.0/8,tcp:22` | 网段级端口控制 |
| `hash:ip,port,ip` | IP + 端口 + IP | 三元组 | 复杂的双向匹配 |
| `hash:net,iface` | 网段 + 接口 | `10.0.0.0/8,eth0` | 按入口接口区分 |
| `hash:mac` | MAC 地址 | `00:11:22:33:44:55` | 二层访问控制 |
| `hash:ip,mark` | IP + fwmark | `10.0.0.1,0x1` | 策略路由/分流 |
| `bitmap:ip` | 连续 IPv4 范围 | `10.0.0.0-10.0.255.255` | 密集网段，省内存 |
| `bitmap:port` | 端口范围 | `1024-65535` | 端口集合 |
| `list:set` | 集合的集合 | 成员是其他 ipset | 把多张表聚合成一张 |

**选择口诀**：

- 只封单个 IP → `hash:ip`；
- 封网段/国家 → `hash:net`；
- 要带端口 → `hash:ip,port` 或 `hash:net,port`；
- 地址非常密集、范围连续 → `bitmap:ip`（比哈希省内存）；
- 想把多张名单合成一张 → `list:set`。

### 四、create 的关键参数

```bash
ipset create blocklist hash:ip \
  family inet \
  hashsize 1024 \
  maxelem 1000000 \
  timeout 0 \
  counters \
  comment
```

| 参数 | 含义 | 默认 |
|---|---|---|
| `family inet` / `inet6` | IPv4 / IPv6 | `inet` |
| `hashsize N` | 哈希桶数量（提示值） | 1024 |
| `maxelem N` | 最大条目数 | 65536 |
| `timeout N` | 条目默认超时（秒），0 = 永久 | 0 |
| `counters` | 统计每个条目的包数/字节数 | 关闭 |
| `comment` | 允许给条目加注释 | 关闭 |
| `skbinfo` | 存储 skbmark/prio 等 | 关闭 |
| `range` | `bitmap:*` 必填的范围 | — |

**几个容易忽略的点**：

- `hashsize` 只是初始桶数，内核会按需扩容；不用精确计算；
- `maxelem` 到了会报 `Hash is full, cannot add more elements`，需要调大或清理；
- `timeout` 在 create 时是**默认值**，add 时可以单独指定；
- `comment` 和 `counters` 会占额外内存，不需要就别开。

### 五、和 iptables 配合

下图展示「白名单 + 默认拒绝」里三条规则的匹配顺序：先放行已建立连接，再查 allowlist，最后默认拒绝。

```mermaid
flowchart TD
    P["到达 INPUT 的包"] --> C{"conntrack 状态是 ESTABLISHED 或 RELATED"}
    C -->|"是"| A1["ACCEPT：放行已建立连接的回包"]
    C -->|"否"| W{"src 是否命中 allowlist"}
    W -->|"是"| A2["ACCEPT"]
    W -->|"否"| DR["-j DROP：默认拒绝"]
```

#### 1. 最基本的封禁

```bash
ipset create blocklist hash:ip
ipset add blocklist 203.0.113.10

# 封网段要用 hash:net
ipset create blocknets hash:net
ipset add blocknets 198.51.100.0/24

iptables -I INPUT -m set --match-set blocklist src -j DROP
iptables -I INPUT -m set --match-set blocknets src -j DROP
```

- `src` 表示匹配**源地址**；
- 匹配目的地址用 `dst`；
- 取反用 `!`：

```bash
iptables -I INPUT -m set ! --match-set allowlist src -j DROP
```

#### 2. 白名单 + 默认拒绝

```bash
ipset create allowlist hash:net
ipset add allowlist 10.0.0.0/8
ipset add allowlist 192.168.1.0/24

iptables -A INPUT -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
iptables -A INPUT -m set --match-set allowlist src -j ACCEPT
iptables -A INPUT -j DROP
```

**顺序很重要**：先放行已建立连接，再放行白名单，最后默认拒绝。否则回包也会被 DROP。

#### 3. 动态封禁（带超时）

```bash
ipset create ban hash:ip timeout 600     # 默认封 10 分钟

ipset add ban 203.0.113.10               # 10 分钟后自动移除
ipset add ban 203.0.113.11 timeout 3600  # 这一条单独封 1 小时
```

`timeout` 到期后条目自动消失，不需要定时任务清理。

#### 4. 原子替换整张名单

```bash
# 新名单先生成到临时集合
ipset create blocklist_new hash:net
while read -r cidr; do
  ipset add blocklist_new "$cidr"
done < new-list.txt

# 原子交换，再删旧集合
ipset swap blocklist_new blocklist
ipset destroy blocklist_new
```

`swap` 是原子的，交换瞬间匹配规则不会看到「空表」或「半张表」。

#### 5. 把多张表合成一张

```bash
ipset create all_bad list:set
ipset create bad1 hash:ip
ipset create bad2 hash:net

ipset add all_bad bad1
ipset add all_bad bad2

iptables -I INPUT -m set --match-set all_bad src -j DROP
```

`list:set` 的成员必须也是 ipset，适合把多个来源的名单聚合成一个匹配点。

### 六、IPv4 与 IPv6 是两套集合

`family` 在创建时固定，**不能混用**：

```bash
ipset create blocklist4 hash:ip family inet
ipset create blocklist6 hash:ip family inet6

ipset add blocklist4 203.0.113.10
ipset add blocklist6 2001:db8::1

iptables  -I INPUT -m set --match-set blocklist4 src -j DROP
ip6tables -I INPUT -m set --match-set blocklist6 src -j DROP
```

用 `iptables` 匹配 `inet6` 集合（或反过来）会报错。IPv6 场景要**同时维护两张表、两条规则**。

### 七、开机持久化

ipset 本身不写磁盘，重启即丢。三种做法：

#### 1. 手动 save/restore

```bash
ipset save > /etc/ipset.conf
ipset restore -exist < /etc/ipset.conf
```

`restore -exist` 是幂等的：集合已存在时不会报错，适合放进启动脚本。

#### 2. Debian / Ubuntu

`ipset` 包通常自带 `ipset.service`，从 `/etc/ipset.conf` 恢复：

```bash
apt install ipset
ipset save > /etc/ipset.conf
systemctl enable --now ipset
```

如果系统没有这个单元，写一个 oneshot：

```ini
[Unit]
Description=Restore ipset sets
Before=netfilter-persistent.service

[Service]
Type=oneshot
ExecStart=/sbin/ipset restore -exist -f /etc/ipset.conf

[Install]
WantedBy=multi-user.target
```

#### 3. RHEL / CentOS

```bash
ipset save > /etc/sysconfig/ipset
systemctl enable --now ipset
```

**顺序坑**：iptables 规则引用集合时，必须**先恢复 ipset，再加载 iptables 规则**。否则 iptables 会报 `Set blocklist doesn't exist`。用 systemd 时通过 `Before=` / `After=` 控制顺序。

### 八、典型场景

#### 场景 1：封禁扫描器/暴力破解来源

```bash
ipset create scanners hash:ip timeout 86400
ipset add scanners 203.0.113.10
iptables -I INPUT -m set --match-set scanners src -j DROP
```

Fail2ban 的 `ipset` action 就是这套机制：触发规则后自动 `ipset add`，到期自动解封。

#### 场景 2：只允许特定国家/网段访问

```bash
ipset create allowed hash:net
while read -r cidr; do
  ipset add allowed "$cidr"
done < allowed-cidrs.txt

iptables -A INPUT -m set --match-set allowed src -j ACCEPT
iptables -A INPUT -j DROP
```

#### 场景 3：按目的端口做集合匹配

```bash
ipset create admin_ports hash:ip,port
ipset add admin_ports 10.0.0.0/8,tcp:22

iptables -A INPUT -p tcp -m set --match-set admin_ports src,dst -j ACCEPT
```

#### 场景 4：透明代理的 IP 分流

dnsmasq/chinadns-ng 把国外域名解析结果写进 ipset，nft/iptables 再按集合把流量重定向到代理。思路见
[小内存路由器跑代理的轻量方案对比](../proxy/2026-10-24-小内存路由器跑代理的轻量方案对比-内核内存构成与GOMEMLIMIT及sing-box与Xray与ss-redir四档取舍.md)。

### 九、边界与常见坑

1. **ipset 只匹配 IP/端口/MAC/mark，不看载荷**——要做域名、HTTP 头、连接速率，得配合其他模块。
2. **不能做限速**——限速用 `hashlimit`、`limit`、`recent` 或 `tc`。
3. **`destroy` 会失败（EBUSY）**——集合还被 iptables 规则引用时不能删，先 `iptables -D` 删规则。
4. **IPv4/IPv6 分开**——`family` 创建时固定，不能混。
5. **`hash:net` 会规范化网段**——`10.0.0.5/24` 存进去会变成 `10.0.0.0/24`。
6. **`nomatch` 用来做例外**——在大网段黑名单里放行一个小网段（集合需为 `hash:net`）：

   ```bash
   ipset add blocklist 10.1.0.0/16 nomatch
   ```

   匹配时 `nomatch` 条目会让该子网不命中。iptables 侧还可用 `--return-nomatch` 控制返回行为。
7. **`maxelem` 满了会拒绝新增**——报 `Hash is full`，调大 `maxelem` 或清理。
8. **`swap` 要求两个集合类型/family 一致**——否则报错。
9. **集合是按网络命名空间隔离的**——容器里的 ipset 和宿主机不是同一份，要 `nsenter` 进对应 netns。
10. **nftables 原生集合不是 ipset**——在纯 nftables 环境优先用 `nft add set`；ipset 主要服务 iptables 的 `-m set`（需要 `xt_set` 模块）。
11. **没有内置日志**——要记录命中，在 DROP 前加一条 `-j LOG --log-prefix "ipset-drop: "`。
12. **权限**——需要 root 或 `CAP_NET_ADMIN`。

### 十、排错：加了 ipset 规则但不生效

**现象**：`ipset list` 里能看到 IP，iptables 规则也在，但流量没被拦。

**排查步骤**：

1. **确认集合和条目真的存在**

   ```bash
   ipset list -n
   ipset list blocklist
   ipset test blocklist 203.0.113.10
   ```

2. **确认 iptables 规则匹配的是正确的方向和集合**

   ```bash
   iptables -vnL INPUT --line-numbers
   ```

   看规则的包计数是否增长；一直是 0，说明包没走到这条规则（顺序/链/方向不对）。

3. **确认 family 匹配**

   IPv6 流量必须用 `ip6tables` + `family inet6` 的集合。

4. **确认内核模块**

   ```bash
   lsmod | grep ip_set
   modprobe ip_set
   ```

5. **确认没有更早的 ACCEPT 规则截胡**

   iptables 是顺序匹配，前面的 `-j ACCEPT` 会让后面的 DROP 永远不执行。

6. **确认不是 nftables 后端差异**

   ```bash
   iptables -V        # legacy 还是 nf_tables
   ```

   在 nft 后端上，`-m set` 依赖兼容层；行为异常时改用原生 nft 集合验证。

**修复命令（按原因）**：

```bash
# 集合不存在
ipset create blocklist hash:ip

# 条目加错集合
ipset add blocklist 203.0.113.10

# 规则顺序不对：插到最前面
iptables -I INPUT 1 -m set --match-set blocklist src -j DROP

# 集合被引用，删不掉
iptables -D INPUT -m set --match-set blocklist src -j DROP
ipset destroy blocklist

# 持久化顺序不对
systemctl edit ipset   # 确保在 iptables 恢复之前
```

**验证方案**：

```bash
ipset test blocklist 203.0.113.10          # 返回 0
iptables -vnL INPUT | grep blocklist       # 包计数增长
# 从外部发起一次连接，确认被丢弃
```

## 参考资料

- [ipset(8) man page](https://man7.org/linux/man-pages/man8/ipset.8.html)
- [Netfilter ipset 项目](https://ipset.netfilter.org/)
- [iptables-extensions(8) — set 模块](https://man7.org/linux/man-pages/man8/iptables-extensions.8.html)
- [nftables wiki：Sets](https://wiki.nftables.org/wiki-nftables/index.php/Sets)
- [Fail2ban 文档：ipset action](https://fail2ban.readthedocs.io/)
- [小内存路由器跑代理的轻量方案对比：Xray + ipset 分流](../proxy/2026-10-24-小内存路由器跑代理的轻量方案对比-内核内存构成与GOMEMLIMIT及sing-box与Xray与ss-redir四档取舍.md)
- [五元组是什么：源目 IP、端口与协议，以及它在 NAT 与哈希分流里的作用](./2026-10-30-五元组是什么-源目IP端口与协议的作用.md)

## 一句话总结

ipset 把「一长串 IP」变成「一张哈希表 + 一条 iptables 规则」，用 O(1) 查找换掉了线性遍历，还顺带解决了动态增删和名单持久化；选型时按「单 IP 用 hash:ip、网段用 hash:net、带端口用 hash:ip,port、密集范围用 bitmap」落座，再记住 IPv4/IPv6 分表和「先恢复集合再加载规则」这两条，基本就不会踩坑。
