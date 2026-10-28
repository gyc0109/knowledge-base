# 首页

> 由 `python3 scripts/build_index.py` 自动生成，最后更新 2026-10-29，共 76 篇。**不要手工编辑本文件。**

## 待解决：31 篇

_没搞清楚的都挂在这，相当于一份自动维护的待办。_

- [Mermaid 语法：流程图、时序图、类图、状态图、ER 图的写法与常见报错](ops/tools/2026-10-26-Mermaid-语法-常用图表写法与常见报错.md) — `ops/tools`
- [小米路由器 ShellCrash 长期落地——ramfs 下的自启持久化、开机 crontab 被清空、全量节点固定到可用中继、国内站时快时慢的 DNS 分流修复、断电重启后的出站自环、一次失败就锁死自启的 .start_error 与本地 Web 面板](tech/proxy/clash/2026-10-25-小米路由器ShellCrash长期落地-ramfs下自启持久化与开机crontab被清空及全量节点固定与本地Web面板.md) — `tech/proxy/clash`
- [开了透明代理后 ping 谷歌不通但网页能开——ICMP 为什么进不了代理隧道、怎么判断是不是真故障](tech/network/2026-10-25-开透明代理后ping不通但网页能开-ICMP为什么不会被代理.md) — `tech/network`
- [ShellCrash 用 user.yaml 接管订阅自带 DNS 的实操——机场防阻断调整后的修复步骤与必补的 listen 行](tech/proxy/clash/2026-10-24-ShellCrash保留机场订阅自带DNS的方法-防阻断调整后节点全超时的修复.md) — `tech/proxy/clash`
- [小内存路由器跑代理的轻量方案对比——内存花在内核的哪一层，以及 GOMEMLIMIT / sing-box / Xray+ipset / ss-redir 四档取舍](tech/proxy/2026-10-24-小内存路由器跑代理的轻量方案对比-内核内存构成与GOMEMLIMIT及sing-box与Xray与ss-redir四档取舍.md) — `tech/proxy`
- [gRPC 是什么：HTTP/2 上跑 Protobuf 的 RPC 框架，四种流式调用与 REST 对比](tech/network/2026-10-23-gRPC-是什么-HTTP2上的Protobuf-RPC与四种流式调用.md) — `tech/network`
- [Clash 学习实验区：目录约定、100 行教学代理与源码对照路线](tech/proxy/clash/2026-10-22-Clash学习实验区-目录约定与最小教学代理.md) — `tech/proxy/clash`
- [H3C 交换机 port link-aggregation group 1 是干什么的：成员口入组、二层与三层聚合的完整配置、静态与 LACP 动态聚合对比](ops/deploy/2026-10-22-H3C-链路聚合-port-link-aggregation-group命令.md) — `ops/deploy`
- [mihomo（Clash.Meta）内核源码导读：从启动、规则匹配到一条连接走完的完整路径](tech/proxy/clash/2026-10-22-mihomo内核源码导读-从启动到一条连接走完.md) — `tech/proxy/clash`
- [Python 起本地 HTTP 服务：http.server 的命令参数、默认行为与限制](ops/tools/2026-10-21-Python-起本地HTTP服务-http.server命令与限制.md) — `ops/tools`
- [华为交换机查看端口流量：实时速率、历史峰值 Peak rate、利用率与采样窗口](ops/deploy/2026-10-10-华为交换机查看端口流量与峰值.md) — `ops/deploy`
- [DDoS 会导致服务器连接数突增吗：按攻击层分三类、syncookies 的抑制作用，以及连接数高企时怎么区分网络攻击与应用侧问题](tech/network/2026-10-09-DDoS-与服务器连接数-哪些攻击会让连接突增.md) — `tech/network`
- [JSON 不能加注释：标准不支持，但有多种变通方案](ops/tools/2026-10-08-JSON-不能加注释-标准不支持与变通方案.md) — `ops/tools`
- [Linux 路由表怎么看：逐字段解读、最长前缀匹配，以及为什么分多个表与策略路由](tech/network/2026-10-08-Linux-路由表-为什么分多个表与策略路由.md) — `tech/network`
- [WireGuard VPN 介绍与配置：内核态实现、Noise 协议与多 peer 组网](tech/network/2026-10-08-WireGuard-VPN-介绍与配置.md) — `tech/network`
- [arp 命令：查看与操作 ARP 缓存，静态绑定与 ip neigh 现代替代](tech/network/2026-10-08-arp-命令-查看与操作ARP缓存.md) — `tech/network`
- [arping 命令介绍：L2 层主机探测、IP 冲突检测与主动 ARP](tech/network/2026-10-08-arping-命令介绍.md) — `tech/network`
- [telnet 命令介绍：远程登录、端口连通性测试与协议调试](tech/network/2026-10-08-telnet-命令介绍.md) — `tech/network`
- [华为接入交换机配置归纳：IRF 堆叠、VPN 实例、BFD MAD 与两种接入场景对比](ops/deploy/2026-10-08-华为接入交换机配置归纳.md) — `ops/deploy`
- [ss 与 netstat 查看网络连接的区别与选择](tech/network/2026-10-05-ss-与-netstat-查看网络连接的区别与选择.md) — `tech/network`
- [gh auth login 与 GitHub 私库认证：credential helper 让 git clone 不再手贴 token](ops/tools/2026-10-01-gh-auth-与GitHub私库认证.md) — `ops/tools`
- [DNS 各类记录值有什么用：A / AAAA / CNAME / NS / SOA / MX / SRV / TXT / PTR / CAA / HTTPS 各管什么，以及 DNSSEC 如何防伪造](tech/network/2026-09-29-DNS-记录类型各自有什么用.md) — `tech/network`
- [DNS 记录类型：A 与 AAAA 是什么，为什么两个都要配](tech/network/2026-09-29-DNS-A与AAAA记录详解.md) — `tech/network`
- [HTTP 请求在网线上长什么样：curl 怎么把命令行变成报文](tech/network/2026-09-29-HTTP-报文结构与curl-参数映射.md) — `tech/network`
- [Linux bonding 网卡绑定：七种模式逐个详解、LACP 为什么只有 802.3ad 需要、核心参数、配置与故障排查](tech/network/2026-09-29-Linux-bonding-网卡绑定详解.md) — `tech/network`
- [QoS CAR 流量监管怎么用：cir / cbs / pir / pbs 参数拆解、令牌桶与突发时间计算、双色与三色监管、CAR 与 GTS 的区别](tech/network/2026-09-29-QoS-CAR-流量监管命令详解.md) — `tech/network`
- [curl 常用参数与替代 Postman：一条命令顶掉整个 Postman](tech/network/2026-09-29-curl-常用参数与替代Postman.md) — `tech/network`
- [tc 流量控制详解：TBF / HTB / netem 三类 qdisc，以及按 IP、端口用 flower / u32 / iptables MARK 分流限速](tech/network/2026-09-29-tc-流量控制限速详解.md) — `tech/network`
- [BIRD 是什么：只做控制平面的路由守护进程，配置语言、过滤器语法、birdc 与选路算法](tech/network/2026-09-24-BIRD-是什么-配置语法与-birdc.md) — `tech/network`
- [OpenVPN 报 User authentication failed 是什么意思：怎么区分认证失败与其它 TLS 错误、客户端与服务端日志怎么读、配置与证书怎么核对](tech/network/2026-09-24-openvpn-user-authentication-failed.md) — `tech/network`
- [学 BIRD 需要哪些前置知识：从 IP 转发到 BGP 的四层自测、学习路径与实验环境搭建](tech/network/2026-09-24-学-BIRD-需要哪些前置知识.md) — `tech/network`

## 最新

- **2026-10-28** [VXLAN over WireGuard 的 CPE 二层链路：六层分工、wg1432/VXLAN1400/实测1382 的 MTU 逐字节账、nolearning+禁泛洪下的 EVPN 转发与 Type-2/Type-3 精确语义](tech/network/2026-10-28-CPE六层链路与VXLAN-over-WireGuard-MTU账与无泛洪EVPN转发.md) — `tech/network` · `SDN` `SD-WAN` `CPE` `VXLAN` `WireGuard` `EVPN` `BGP` `FRR` `Type-2` `Type-3` `FDB` `BUM` `MTU` `MSS` `iptables` `nolearning` `网桥`
- **2026-10-26** [Mermaid 语法：流程图、时序图、类图、状态图、ER 图的写法与常见报错](ops/tools/2026-10-26-Mermaid-语法-常用图表写法与常见报错.md) — `ops/tools` · `Mermaid` `图表` `Markdown` `流程图` `时序图` `类图` `状态图` `ER图` `语法`
- **2026-10-25** [小米路由器 ShellCrash 长期落地——ramfs 下的自启持久化、开机 crontab 被清空、全量节点固定到可用中继、国内站时快时慢的 DNS 分流修复、断电重启后的出站自环、一次失败就锁死自启的 .start_error 与本地 Web 面板](tech/proxy/clash/2026-10-25-小米路由器ShellCrash长期落地-ramfs下自启持久化与开机crontab被清空及全量节点固定与本地Web面板.md) — `tech/proxy/clash` · `ShellCrash` `sing-box` `OpenWrt` `小米路由器` `透明代理` `自启` `crontab` `ramfs` `DNS劫持` `trojan` `GOMEMLIMIT` `yacd` `小内存` `rule_set` `geosite-cn` `DNS分流` `出站自环` `gid` `procd` `start_error` `配置损坏` `自愈`
- **2026-10-25** [开了透明代理后 ping 谷歌不通但网页能开——ICMP 为什么进不了代理隧道、怎么判断是不是真故障](tech/network/2026-10-25-开透明代理后ping不通但网页能开-ICMP为什么不会被代理.md) — `tech/network` · `ICMP` `ping` `透明代理` `iptables` `NAT` `REDIRECT` `trojan` `TUN` `排错`
- **2026-10-24** [ShellCrash 用 user.yaml 接管订阅自带 DNS 的实操——机场防阻断调整后的修复步骤与必补的 listen 行](tech/proxy/clash/2026-10-24-ShellCrash保留机场订阅自带DNS的方法-防阻断调整后节点全超时的修复.md) — `tech/proxy/clash` · `ShellCrash` `DNS` `user.yaml` `proxy-server-nameserver` `DoH` `排错` `nftables`
- **2026-10-24** [一套 SD-WAN 控制器的技术栈逐项介绍：管理面 Django/Celery/MySQL/Redis/Vue/uWSGI、控制面 Go/gRPC/TLS、数据面 FRR/GoBGP/WireGuard/VXLAN/iptables 各自解决什么问题](tech/network/2026-10-24-SD-WAN控制器技术栈-管理面控制面数据面各组件职责与最小示例.md) — `tech/network` · `SDN` `SD-WAN` `控制器` `Django` `DRF` `Celery` `MySQL` `Redis` `Vue` `uWSGI` `Go` `goroutine` `gRPC` `Protobuf` `TLS` `mTLS` `zap` `YAML` `FRRouting` `GoBGP` `BGP` `EVPN` `WireGuard` `VXLAN` `iptables` `conntrack` `SQLite` `GORM` `UDP`
- **2026-10-24** [小内存路由器跑代理的轻量方案对比——内存花在内核的哪一层，以及 GOMEMLIMIT / sing-box / Xray+ipset / ss-redir 四档取舍](tech/proxy/2026-10-24-小内存路由器跑代理的轻量方案对比-内核内存构成与GOMEMLIMIT及sing-box与Xray与ss-redir四档取舍.md) — `tech/proxy` · `ShellCrash` `mihomo` `sing-box` `Xray` `shadowsocks` `ipset` `GOMEMLIMIT` `透明代理` `选型` `内存`
- **2026-10-23** [gRPC 是什么：HTTP/2 上跑 Protobuf 的 RPC 框架，四种流式调用与 REST 对比](tech/network/2026-10-23-gRPC-是什么-HTTP2上的Protobuf-RPC与四种流式调用.md) — `tech/network` · `gRPC` `Protobuf` `HTTP/2` `RPC` `微服务` `流式调用` `REST`
- **2026-10-23** [sing-box 阶段 0 环境：浅克隆 v1.14.3、ldflags 版本注入、编译标签体系与最小配置跑通](tech/proxy/sing-box/2026-10-23-sing-box阶段0-环境与跑起来-浅克隆v1.14.3编译标签与最小配置.md) — `tech/proxy/sing-box` · `sing-box` `Go` `源码阅读` `编译` `编译标签` `配置`
- **2026-10-23** [sing-box 阶段 1 启动与配置加载：JSON 两段式解码、box.New 装配顺序、四阶段 Start 与 SIGHUP 热重载](tech/proxy/sing-box/2026-10-23-sing-box阶段1-启动与配置加载-JSON两段式解码与box.New装配顺序-四阶段Start与SIGHUP热重载.md) — `tech/proxy/sing-box` · `sing-box` `源码阅读` `配置` `启动流程` `生命周期` `Go`

## 分类

| 大类 | 篇数 | 子类 |
| --- | --- | --- |
| **tech** | 64 | ai (1)、linux (9)、network (25)、proxy (1)、proxy/clash (17)、proxy/sing-box (11) |
| **ops** | 11 | deploy (3)、tools (8) |
| **misc** | 1 | —（单级） |

## 标签

`源码阅读`(25) `mihomo`(16) `sing-box`(13) `排错`(12) `Go`(11) `BGP`(7) `DNS`(7) `透明代理`(6) `SDN`(5) `WireGuard`(5) `配置`(5) `SD-WAN`(4) `ShellCrash`(4) `TLS`(4) `UDP`(4) `fake-ip`(4) `iptables`(4) `trojan`(4) `交换机`(4) `BIRD`(3) `Clash`(3) `DoH`(3) `ECMP`(3) `EVPN`(3) `HTTP`(3) `MTU`(3) `SOCKS5`(3) `SSH`(3) `TUN`(3) `VNI`(3) `VXLAN`(3) `gRPC`(3) `华为`(3) `命令行`(3) `磁盘`(3) `编译`(3) `路由表`(3) `Comware`(2) `GOMEMLIMIT`(2) `H3C`(2) `HTTP代理`(2) `LACP`(2) `Linux`(2) `OpenWrt`(2) `Overlay`(2) `Protobuf`(2) `Python`(2) `QoS`(2) `REST-API`(2) `TCP`(2) `YAML`(2) `conntrack`(2) `curl`(2) `git`(2) `iproute2`(2) `net-tools`(2) `proxy-server-nameserver`(2) `rule_set`(2) `代理`(2) `启动流程`(2) `域名解析`(2) `性能`(2) `排查`(2) `接口设计`(2) `用户`(2) `策略组`(2) `网络排查`(2) `认证`(2) `账号`(2) `路由`(2) `隧道`(2) `高可用`(2) `802.3ad`(1) `AAAA`(1) `ACL`(1) `AI基础设施`(1) `ALPN`(1) `API调试`(1) `ARP`(1) `ARP抑制`(1) `ARP缓存`(1) `ASN`(1) `A记录`(1) `BFD`(1) `BUM`(1) `Bridge-Aggregation`(1) `CAA`(1) `CAR`(1) `CC攻击`(1) `CI`(1) `CLOSE_WAIT`(1) `CMake`(1) `CPE`(1) `CPU`(1) `CPU-si`(1) `Celery`(1) `Clash API`(1) `Content-Length`(1) `DDoS`(1) `DKIM`(1) `DMARC`(1) `DNSSEC`(1) `DNS分流`(1) `DNS劫持`(1) `DRF`(1) `Django`(1) `ER图`(1) `FDB`(1) `FIB`(1) `FRR`(1) `FRRouting`(1) `GORM`(1) `GitHub`(1) `GoBGP`(1) `HPACK`(1) `HTB`(1) `HTTP/2`(1) `HTTP2`(1) `Happy-Eyeballs`(1) `ICMP`(1) `IPv6`(1) `IP冲突`(1) `IRF`(1) `InboundContext`(1) `JSON`(1) `JSON5`(1) `JSONC`(1) `LLM网关`(1) `LiteLLM`(1) `MAC地址`(1) `MAC地址表`(1) `MAD`(1) `MSS`(1) `MX`(1) `Markdown`(1) `Mermaid`(1) `MySQL`(1) `NAT`(1) `NS`(1) `NetStream`(1) `Noise协议`(1) `OSPF`(1) `OpenAI兼容`(1) `PTR`(1) `Peak rate`(1) `Postman`(1) `REDIRECT`(1) `REST`(1) `RPC`(1) `Redis`(1) `Route-Aggregation`(1) `SNAT`(1) `SNMP`(1) `SOA`(1) `SPF`(1) `SQLite`(1) `SRV`(1) `SVCB`(1) `SVI`(1) `SYN flood`(1) `SYN_RECV`(1) `TBF`(1) `TIME_WAIT`(1) `TOML`(1) `TPROXY`(1) `TXT`(1) `Type-2`(1) `Type-3`(1) `UID`(1) `UoT`(1) `VLAN`(1) `VPN`(1) `VPN实例`(1) `VTEP`(1) `Vue`(1) `Xray`(1) `active-backup`(1) `anytls`(1) `arp`(1) `arping`(1) `auto-route`(1) `balance-alb`(1) `balance-rr`(1) `birdc`(1) `bonding`(1) `branch`(1) `credential-helper`(1) `crontab`(1) `dd`(1) `df`(1) `dig`(1) `docker`(1) `dropbear`(1) `du`(1) `external-controller`(1) `fallback`(1) `fd`(1) `final`(1) `flow-interval`(1) `flower`(1) `fw`(1) `geosite-cn`(1) `gh`(1) `gid`(1) `goroutine`(1) `gvisor`(1) `http.server`(1) `inode`(1) `ip neigh`(1) `ip route`(1) `ip route get`(1) `ip rule`(1) `iperf3`(1) `ipset`(1) `iputils`(1) `kali`(1) `kde`(1) `kscreenlocker`(1) `link-aggregation`(1) `linux`(1) `listener`(1) `lsof`(1) `mTLS`(1) `macOS`(1) `metric`(1) `mpstat`(1) `ncdu`(1) `netem`(1) `netns`(1) `netstat`(1) `nftables`(1) `no-resolve`(1) `nolearning`(1) `openvpn`(1) `passwd`(1) `ping`(1) `plasma`(1) `powerdevil`(1) `procd`(1) `provider`(1) `ramfs`(1) `rc-local`(1) `redirect`(1) `rm`(1) `shadowsocks`(1) `shell`(1) `sing-tun`(1) `sniff`(1) `ss`(1) `ssh-rsa`(1) `start_error`(1) `stelnet`(1) `su`(1) `sudo`(1) `syncookies`(1) `sysstat`(1) `systemd`(1) `tc`(1) `tcp`(1) `telnet`(1) `token`(1) `tproxy`(1) `transit`(1) `tunnel`(1) `u32`(1) `uRPF`(1) `uWSGI`(1) `udp`(1) `urltest`(1) `user.yaml`(1) `useradd`(1) `v2ray`(1) `veth`(1) `whoami`(1) `yacd`(1) `zap`(1) `三层交换机`(1) `主机探测`(1) `代理协议`(1) `令牌桶`(1) `优化`(1) `使用说明`(1) `元`(1) `内存`(1) `内容审核`(1) `内核态`(1) `出站`(1) `出站自环`(1) `分流`(1) `分类器`(1) `初始化`(1) `利用率`(1) `加密`(1) `半连接`(1) `协议调试`(1) `压测`(1) `可观测性`(1) `命令速查`(1) `图表`(1) `备份`(1) `多宿主`(1) `多路复用`(1) `学习路径`(1) `实验`(1) `容器`(1) `小内存`(1) `小米路由器`(1) `局域网`(1) `屏保`(1) `带宽测试`(1) `开机自启`(1) `微服务`(1) `性能测试`(1) `息屏`(1) `报文`(1) `排障`(1) `接入层`(1) `控制器`(1) `控制面`(1) `推送`(1) `文件句柄`(1) `文件名`(1) `日志`(1) `时序图`(1) `明文传输`(1) `最长前缀匹配`(1) `本地服务`(1) `构建`(1) `模型路由`(1) `模拟实验`(1) `注释`(1) `流式调用`(1) `流程图`(1) `流量型攻击`(1) `流量控制`(1) `流量监管`(1) `状态图`(1) `生命周期`(1) `硬盘`(1) `私有仓库`(1) `空间`(1) `端口`(1) `端口占用`(1) `端口流量`(1) `端口测试`(1) `策略路由`(1) `类图`(1) `缓存`(1) `编译标签`(1) `网卡绑定`(1) `网桥`(1) `网络`(1) `网络命名空间`(1) `网络排错`(1) `网络规划`(1) `脚本`(1) `自动化`(1) `自启`(1) `自愈`(1) `虚拟机`(1) `规则`(1) `规则引擎`(1) `订阅`(1) `语法`(1) `请求行`(1) `负载分担`(1) `负载均衡`(1) `路由协议`(1) `路由守护进程`(1) `路由收敛`(1) `路由过滤`(1) `跳板`(1) `过滤器`(1) `运维`(1) `进程`(1) `远程登录`(1) `连接数`(1) `连接生命周期`(1) `选型`(1) `邮件`(1) `配置损坏`(1) `链路聚合`(1) `锁屏`(1) `镜像`(1) `限速`(1) `陷阱`(1) `静态文件`(1) `静态绑定`(1) `黑屏`(1) `默认路由`(1)
