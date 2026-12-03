---
title: 小内存路由器跑代理的轻量方案对比——内存花在内核的哪一层，以及 GOMEMLIMIT / sing-box / Xray+ipset / ss-redir 四档取舍
date: 2026-10-24
category: tech/proxy
tags: [ShellCrash, mihomo, sing-box, Xray, shadowsocks, ipset, GOMEMLIMIT, 透明代理, 选型, 内存]
status: done
---

# 小内存路由器跑代理的轻量方案对比——内存花在内核的哪一层，以及 GOMEMLIMIT / sing-box / Xray+ipset / ss-redir 四档取舍

## 问题

路由器内存小（128MB 级），跑 ShellCrash + mihomo 时常驻内存在几十到上百 MB，加压后 OOM、整机卡死。想换「更轻量的项目」，但换成 OpenClash、PassWall 之类的另一个壳之后并没有明显改善。要回答的是：

1. 内存到底被谁吃了——壳、内核，还是规则和连接？
2. 有哪些真的更轻的方案，各自能保住哪些能力、放弃什么？
3. 在「机场要求节点域名走机场自己的 DoH」这个约束下，哪些轻量方案还能用？

## 结论

**换壳没用，内存烧在内核。** 壳（ShellCrash / PassWall / OpenClash）本质是启动器 + 配置生成器，平时不常驻；mihomo 这类内核才是常驻大头。省内存必须换到内核或架构层。按代价从低到高有四个档次：

| 档 | 做法 | 何时选 |
| --- | --- | --- |
| ① 压 mihomo | `GOMEMLIMIT` + 砍规则集 + 关 TUN | 内存 ≥256MB 或只是偶尔 OOM；零迁移成本 |
| ② 切 sing-box 内核 | ShellCrash 1.9.4+ 菜单切换，或用 homeproxy/独立进程跑 sing-box；单进程、按出站指定 DoH | 内存 128MB 级、节点协议多样 |
| ③ Xray + ipset | 丢掉规则引擎，按 IP 分流 | 能接受只有 IP 级分流 |
| ④ ss-redir + chinadns-ng + ipset | C 小工具，总量 10MB 级 | 只有 shadowsocks 节点，能接受手工维护 |
| ⑤ 代理外置 | 路由器只跑 WireGuard/转发 | 有常在线的小主机或 VPS |

## 详细分析

### 1、内存花在哪：壳不是常驻进程

`ShellCrash` 是 shell 脚本集合：启动时解析订阅、拼配置、拉防火墙规则，跑完就退出；LuCI 系的面板也是 CGI，按请求加载。常驻的是内核进程。所以「把 ShellCrash 换成 OpenClash/PassWall」只是换了个启动器，mihomo 该占多少还是多少——OpenClash 功能更多，通常更重。

内核的内存构成：

| 组成 | 量级（经验值） | 可控性 |
| --- | --- | --- |
| Go 运行时 + 二进制代码/数据段 | 20–30MB | 换实现才能降 |
| rule-providers / 内联规则解析后的规则树 | 10–80MB | **最大的可控项** |
| fake-ip 池 + DNS 缓存 | 几 MB–十几 MB | 可关（换 DNS 模式） |
| 每条连接的 goroutine + 读写缓冲 | 几十 KB × 并发 | 由流量决定 |
| TUN 栈（gvisor/system） | 10–30MB | **可避免**，用 REDIRECT/TPROXY |
| 控制面 API / 面板 | 几 MB | 可关 |

两个推论：砍规则集、不用 TUN，往往比换内核省得还多；如果只是偶发 OOM，先把这两刀砍了再看。

### 2、档 ①：GOMEMLIMIT——Go 内核的软内存上限

mihomo、sing-box、Xray 都是 Go 写；Go 1.19+ 支持 `GOMEMLIMIT`，运行时接近上限就提前 GC：

```sh
export GOMEMLIMIT=48MiB
export GOGC=50
```

写进启动内核的脚本（ShellCrash 下调用 CrashCore 的那支）、procd 服务定义或 systemd unit（`Environment=`）。要点：

- 它是**软上限**：活跃堆超过限制时会持续 GC，表现为 CPU 打满而非 OOM——阈值要设在「常驻 + 合理余量」，先量 `VmRSS` 再定；
- 对 C 实现（ss-libev）无效；
- 配合砍规则才有效，单靠它治不了规则集本身的内存。

同时能砍的：

- rule-providers 只留真正用到的少数几份，关掉定时自动更新；
- 不需要 fake-ip 就把 DNS 模式切到不生成 fake-ip 的（ShellCrash 的 `redir_host`，或直接自管 DNS）；
- 透明代理优先 REDIRECT/TPROXY，避免 TUN；
- 不用面板时关 external-controller。

### 3、档 ②：sing-box 最小配置——轻量里最平衡

单进程、支持 trojan/vless/hysteria2/anytls，内置 DNS 和规则。最大优势是**出站可单独指定解析器**：机场要求「节点域名必须走机场 DoH」时，不需要全局接管 DNS、不需要 fake-ip，只在出站上挂一个 DoH 解析器即可。

**它可以换，但不是「同一份配置换个程序跑」。** ShellCrash 1.9.4 起支持双内核（菜单「切换/更新内核」，mihomo 的 `meta` ↔ sing-box 的 `singboxr`），切换时脚本自己会提示「二者 Geo 数据库及 yaml/json 配置文件不通用」。切换后实际变化：

| 项目 | mihomo 模式 | sing-box 模式 |
| --- | --- | --- |
| 配置文件 | `yamls/config.yaml`（Clash YAML） | `jsons/config.json`（sing-box JSON） |
| 生成脚本 | `starts/clash_modify.sh` | `starts/singbox_modify.sh` |
| 订阅获取 | target=clash / format=yaml | target=singbox / format=json（`libs/check_target.sh`），默认经 subconverter 转换或直接给 sing-box 格式链接 |
| 规则集 | Clash rule-provider（yaml / mrs） | sing-box `rule_set`（srs / json），ShellCrash 自带 `rules/singbox_providers/` 模板 |
| DNS | `dns:` 段，`proxy-server-nameserver` 解析节点域名 | `dns.servers` + 出站/provider 的 `domain_resolver` 指向 `dns_proxy_server` |
| 已有定制 | —— | `yamls/user.yaml` 里的 mihomo dns 段**不通用**，要按 sing-box 写法重做 |

不想用 ShellCrash 管 sing-box 时，也可以走与它无关的路线：OpenWrt 的 `homeproxy`、`PassWall2` 选 sing-box 核，或手写 init 脚本 + 自己维护 nft REDIRECT/TPROXY 规则。

也**别指望「换牌子」本身省内存**：sing-box 同样是 Go 实现，空载基线（运行时 + 二进制）和 mihomo 是同一量级。省下来的是**配置形态差**——不全局接管 DNS、不建 fake-ip 池、只留少量规则；若照搬同等规模的规则集和 fake-ip，内存会回到 mihomo 的水平。

不走 ShellCrash 的手工方案，成本在这些配套上：订阅要自己转成 sing-box JSON、Clash 的 rule-provider（yaml/mrs）要转成 srs/json、透明代理的 nft REDIRECT/TPROXY 规则要自己写、控制面是 `experimental.clashapi`（部分兼容）+ `v2rayapi`。用 ShellCrash 1.9.4+ 切换则多数由脚本代劳，但要重做 mihomo 侧的定制。

v1.14.3 源码确认字段为 `domain_resolver`（`option/outbound.go`，可写 server tag 或 `{server, strategy}` 对象），入站有 `redirect` / `tproxy`（`option/redir.go`）：

```json
{
  "dns": {
    "servers": [
      { "tag": "airport-doh", "address": "https://<机场DoH域名>/dns-query", "detour": "direct" },
      { "tag": "local", "address": "223.5.5.5" }
    ]
  },
  "inbounds": [
    { "type": "redirect", "tag": "redir", "listen": "::", "listen_port": 7892 },
    { "type": "tproxy",   "tag": "tproxy", "listen": "::", "listen_port": 7893 }
  ],
  "outbounds": [
    { "type": "trojan", "tag": "node", "server": "node.example.com", "server_port": 443,
      "password": "<密码>", "tls": { "enabled": true },
      "domain_resolver": "airport-doh" },
    { "type": "direct", "tag": "direct" }
  ],
  "route": { "rules": [], "final": "node" }
}
```

分流两条路：`route.rules` 写少量域名/IP 规则（比 mihomo 规则集体系轻），或把分流交给 ipset（见档 ③），sing-box 只做转发。**不要照搬 mihomo 的大规则集**，否则内存回到原点。想要 UI 可用 OpenWrt 的 `homeproxy`（跑的就是 sing-box）。

### 4、档 ③：Xray + ipset——丢掉规则引擎

Xray 没有 mihomo 式规则引擎，只有简单路由，常驻 20–40MB 量级。分流交给系统：

```text
dnsmasq ──► chinadns-ng ──► 国内域名：国内 DNS，直连
                        └──► 国外域名：国外 DNS，结果写进 nftset/ipset
nft 规则：目的 IP 命中集合的流量 ──REDIRECT──► Xray 本地入站
```

优点：无 fake-ip、无规则集、内存稳定。缺点：只有 IP 级分流，按域名的精细规则（`geosite:netflix` 之类）没有了；DNS 抗污染靠双上游比对，弱于 DoH。Xray 的 `dns` 段可给节点域名指定 DoH，机场约束仍可满足。

### 5、档 ④：ss-redir + chinadns-ng + ipset——最轻，三个硬伤

| 组件 | 作用 | 常驻量级 |
| --- | --- | --- |
| `ss-redir`（shadowsocks-libev，C） | TCP/UDP 透明转发 | 3–8MB |
| `chinadns-ng`（C） | 国内外域名分流 + 写 ipset | 1–3MB |
| `dnsmasq-full` + `ipset`/`nftset` | 本地 DNS + 集合 | 2–5MB |

总量 10MB 级，64/128MB 设备都能跑稳。硬伤：

1. **只支持 shadowsocks**，trojan/vless/hysteria 用不了；
2. **没有订阅管理**，节点手工解析维护；
3. **与「机场 DoH 解析节点域名」的要求冲突**：ss-redir 解析节点域名走系统 DNS，除非节点直接给 IP（机场 IP 轮换，不现实）或另挂 DoH 客户端（就不轻了）。

### 6、档 ⑤：代理外置——路由器零负担

路由器只拨号 + 转发；代理与分流在 Kali/VPS/小主机上：

- **WireGuard**（内核态，几乎不占内存）：路由器建 WG 到 VPS，VPS 上跑 mihomo 做分流和代理；
- 或局域网内静态路由/默认网关指向代理机。

效果等价、路由器几乎零成本。代价：国内流量若也走隧道会绕路（需在路由器或 VPS 侧做国内直连分流）、依赖另一台设备常在线、单点风险。

### 7、「效果一样」要放弃什么

| 能力 | ① 压 mihomo | ② sing-box | ③ Xray+ipset | ④ ss-redir | ⑤ 外置 |
| --- | --- | --- | --- | --- | --- |
| 订阅自动更新 | ✅ | ✅ ShellCrash 切换时仍可用；独立部署则 ❌ | ❌ | ❌ | 外置机负责 |
| 规则/域名级分流 | ✅（砍规则集） | ✅ 简化 | ⚠️ 仅 IP | ⚠️ 仅 IP | ✅ |
| fake-ip 全接管 DNS | ✅ | ⚠️ 可选 | ❌ | ❌ | ✅ |
| 面板/UI | ✅ | 可选 homeproxy | 可选 PassWall2 | ❌ | 外置机 |
| 常驻内存 | 40–100MB | 25–50MB | 20–40MB | ~10MB | ≈0 |

### 8、选型判据

1. **总内存与长期可用量**：≥256MB、偶发 OOM → 先做档 ①；64–128MB → 直接上 ② 或 ⑤；
2. **节点协议**：只有 ss → ④ 可行；有 trojan/vless/hysteria → 至少 ②/③；
3. **能否接受手工维护订阅**：不能 → 留在 Clash 系（①）或外置（⑤）；
4. **有没有常在线的小主机**：有 → ⑤ 稳定性最好。

### 9、验证：用同一套指标比较

```sh
free -m                                                          # 总内存 / 可用
awk '/VmRSS/{print $2" kB"}' /proc/$(pidof CrashCore)/status      # 内核实际常驻
top -b -n1 | head -15                                            # 排序看大头
```

切换前后各采样 24 小时（`free` 每 10 分钟记一次落盘），看峰值和趋势，不看启动后的单点数值。

## 参考资料

- mihomo 配置（规则、DNS、TUN）：https://wiki.metacubex.one/
- sing-box 配置文档（`domain_resolver`、`redirect`/`tproxy` inbound）：https://sing-box.sagernet.org/configuration/
- Go `GOMEMLIMIT`（运行时环境变量）：https://pkg.go.dev/runtime#hdr-Environment_Variables
- Shadowsocks-libev（`ss-redir`）：https://github.com/shadowsocks/shadowsocks-libev
- chinadns-ng：https://github.com/zfl9/chinadns-ng
- 相关笔记：[ipset 命令详解：集合类型、iptables 匹配与动态黑白名单](../../tech/network/2026-11-30-ipset命令详解-集合类型与iptables匹配-动态黑白名单与持久化.md)
- 相关笔记：[ShellCrash DNS 覆写导致节点全部超时](./clash/2026-10-22-ShellCrash-DNS覆写覆盖订阅DNS-节点全部超时的排查与修复.md)、[ShellCrash 用 user.yaml 接管订阅自带 DNS](./clash/2026-10-24-ShellCrash保留机场订阅自带DNS的方法-防阻断调整后节点全超时的修复.md)、[TUN 与 sing_tun 三栈对照](./clash/2026-10-22-TUN与sing_tun-IP包到Metadata的三栈对照-gvisor与system实测-auto-route与TPROXY关系.md)、[sing-box 阶段 10 TUN 与透明代理](./sing-box/2026-10-23-sing-box阶段10-TUN与透明代理-三栈对照与auto-route-UoT帧格式-redirect与tproxy的取原目标方式.md)
