# 首页

> 由 `python3 scripts/build_index.py` 自动生成，最后更新 2026-10-23，共 69 篇。**不要手工编辑本文件。**

## 待解决：26 篇

_没搞清楚的都挂在这，相当于一份自动维护的待办。_

- [gRPC 是什么：HTTP/2 上跑 Protobuf 的 RPC 框架，四种流式调用与 REST 对比](tech/network/2026-10-23-gRPC-是什么-HTTP2上的Protobuf-RPC与四种流式调用.md) — `tech/network`
- [Clash 学习实验区：目录约定、100 行教学代理与源码对照路线](tech/proxy/clash/2026-10-22-Clash学习实验区-目录约定与最小教学代理.md) — `tech/proxy/clash`
- [H3C 交换机 port link-aggregation group 1 是干什么的：成员口入组、二层与三层聚合的完整配置、静态与 LACP 动态聚合对比](ops/deploy/2026-10-22-H3C-链路聚合-port-link-aggregation-group命令.md) — `ops/deploy`
- [mihomo（Clash.Meta）内核源码导读：从启动、规则匹配到一条连接走完的完整路径](tech/proxy/clash/2026-10-22-mihomo内核源码导读-从启动到一条连接走完.md) — `tech/proxy/clash`
- [Python 起本地 HTTP 服务：http.server 的命令参数、默认行为与限制](ops/tools/2026-10-21-Python-起本地HTTP服务-http.server命令与限制.md) — `ops/tools`
- [华为交换机查看端口流量：实时速率、历史峰值 Peak rate、利用率与采样窗口](ops/deploy/2026-10-10-华为交换机查看端口流量与峰值.md) — `ops/deploy`
- [DDoS 会导致服务器连接数突增吗：按攻击层分三类、syncookies 的抑制作用，以及连接数高企时怎么区分网络攻击与应用侧问题](tech/network/2026-10-09-DDoS-与服务器连接数-哪些攻击会让连接突增.md) — `tech/network`
- [JSON 不能加注释：标准不支持，但有多种变通方案](ops/tools/2026-10-08-JSON-不能加注释-标准不支持与变通方案.md) — `ops/tools`
- [Linux 路由表为什么分多个表：local/main/default 与策略路由（ip rule）详解](tech/network/2026-10-08-Linux-路由表-为什么分多个表与策略路由.md) — `tech/network`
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

- **2026-10-23** [gRPC 是什么：HTTP/2 上跑 Protobuf 的 RPC 框架，四种流式调用与 REST 对比](tech/network/2026-10-23-gRPC-是什么-HTTP2上的Protobuf-RPC与四种流式调用.md) — `tech/network` · `gRPC` `Protobuf` `HTTP/2` `RPC` `微服务` `流式调用` `REST`
- **2026-10-23** [sing-box 阶段 0 环境：浅克隆 v1.14.3、ldflags 版本注入、编译标签体系与最小配置跑通](tech/proxy/sing-box/2026-10-23-sing-box阶段0-环境与跑起来-浅克隆v1.14.3编译标签与最小配置.md) — `tech/proxy/sing-box` · `sing-box` `Go` `源码阅读` `编译` `编译标签` `配置`
- **2026-10-23** [sing-box 阶段 1 启动与配置加载：JSON 两段式解码、box.New 装配顺序、四阶段 Start 与 SIGHUP 热重载](tech/proxy/sing-box/2026-10-23-sing-box阶段1-启动与配置加载-JSON两段式解码与box.New装配顺序-四阶段Start与SIGHUP热重载.md) — `tech/proxy/sing-box` · `sing-box` `源码阅读` `配置` `启动流程` `生命周期` `Go`
- **2026-10-23** [sing-box 阶段 10：TUN 与透明代理——system/gvisor/mixed 三栈、auto_route 装的 table 2022 与 9000 段规则、auto_redirect 的 nftables 前提、UoT 的 magic 地址与帧格式、redirect 与 tproxy 各自怎么取回原目标](tech/proxy/sing-box/2026-10-23-sing-box阶段10-TUN与透明代理-三栈对照与auto-route-UoT帧格式-redirect与tproxy的取原目标方式.md) — `tech/proxy/sing-box` · `sing-box` `源码阅读` `TUN` `透明代理` `gvisor` `auto-route` `UoT` `redirect` `tproxy` `Go`
- **2026-10-23** [sing-box 阶段 2 一条连接的生命周期：从 Accept 到双向 relay 的八步链路、连接 ID 日志与规则命中实测](tech/proxy/sing-box/2026-10-23-sing-box阶段2-一条连接的生命周期-从Accept到relay的八步链路与连接ID日志.md) — `tech/proxy/sing-box` · `sing-box` `源码阅读` `连接生命周期` `日志` `路由` `Go`
- **2026-10-23** [sing-box 阶段 3 核心抽象：Inbound/Outbound/Router/Rule 四组接口、InboundContext 字段全景与 mihomo Metadata 逐项对照](tech/proxy/sing-box/2026-10-23-sing-box阶段3-核心抽象-Inbound与Outbound与Router与Rule四组接口-InboundContext字段全景与mihomo对照.md) — `tech/proxy/sing-box` · `sing-box` `源码阅读` `接口设计` `InboundContext` `Go`
- **2026-10-23** [sing-box 阶段 4 入站：mixed 首字节分派、socks4/socks5 与 HTTP 代理裸报文实测、CONNECT 应答时机差异、sniff 嗅探与入站协议的两层区分](tech/proxy/sing-box/2026-10-23-sing-box阶段4-入站-mixed首字节分派socks4与socks5与HTTP代理裸报文实测-嗅探动作与入站协议的两层区分.md) — `tech/proxy/sing-box` · `sing-box` `源码阅读` `代理协议` `SOCKS5` `HTTP代理` `sniff`
- **2026-10-23** [sing-box 阶段 5 路由：规则字段分组的与或语义、type logical 的嵌套与 invert、inline/local/remote 三种 rule_set、动作终结性与 final 兜底](tech/proxy/sing-box/2026-10-23-sing-box阶段5-路由-规则字段分组的与或语义-逻辑规则与三种rule_set-动作终结性与final兜底.md) — `tech/proxy/sing-box` · `sing-box` `源码阅读` `路由` `规则引擎` `rule_set` `final`
- **2026-10-23** [sing-box 阶段 6 出站与协议：direct 与 block 出站、trojan 全链路——56 字节 key 的握手、UDP 帧格式与 fallback 抗探测](tech/proxy/sing-box/2026-10-23-sing-box阶段6-出站-direct与block与trojan全链路-56字节key握手-UDP帧格式与fallback抗探测.md) — `tech/proxy/sing-box` · `sing-box` `源码阅读` `出站` `trojan` `TLS` `fallback` `多路复用`
- **2026-10-23** [sing-box 阶段 7 DNS：type 化的 servers 与两套规则引擎、缓存键的三要素、fake-ip 的分配与反查还原](tech/proxy/sing-box/2026-10-23-sing-box阶段7-DNS-type化servers与两套规则引擎-缓存键三要素与fake-ip分配反查还原.md) — `tech/proxy/sing-box` · `sing-box` `源码阅读` `DNS` `fake-ip` `缓存`

## 分类

| 大类 | 篇数 | 子类 |
| --- | --- | --- |
| **tech** | 58 | ai (1)、linux (9)、network (22)、proxy/clash (15)、proxy/sing-box (11) |
| **ops** | 10 | deploy (3)、tools (7) |
| **misc** | 1 | —（单级） |

## 标签

`源码阅读`(25) `mihomo`(15) `sing-box`(11) `Go`(10) `排错`(10) `DNS`(6) `BGP`(5) `配置`(5) `fake-ip`(4) `交换机`(4) `BIRD`(3) `Clash`(3) `ECMP`(3) `HTTP`(3) `SDN`(3) `SOCKS5`(3) `SSH`(3) `TLS`(3) `UDP`(3) `VNI`(3) `WireGuard`(3) `华为`(3) `命令行`(3) `磁盘`(3) `编译`(3) `路由表`(3) `透明代理`(3) `Comware`(2) `DoH`(2) `H3C`(2) `HTTP代理`(2) `LACP`(2) `Linux`(2) `MTU`(2) `Overlay`(2) `Python`(2) `QoS`(2) `REST-API`(2) `SD-WAN`(2) `TCP`(2) `TUN`(2) `curl`(2) `gRPC`(2) `git`(2) `iproute2`(2) `net-tools`(2) `trojan`(2) `代理`(2) `启动流程`(2) `域名解析`(2) `性能`(2) `排查`(2) `接口设计`(2) `用户`(2) `策略组`(2) `网络排查`(2) `认证`(2) `账号`(2) `路由`(2) `隧道`(2) `高可用`(2) `802.3ad`(1) `AAAA`(1) `ACL`(1) `AI基础设施`(1) `ALPN`(1) `API调试`(1) `ARP`(1) `ARP抑制`(1) `ARP缓存`(1) `ASN`(1) `A记录`(1) `BFD`(1) `Bridge-Aggregation`(1) `CAA`(1) `CAR`(1) `CC攻击`(1) `CI`(1) `CLOSE_WAIT`(1) `CMake`(1) `CPU`(1) `CPU-si`(1) `Clash API`(1) `Content-Length`(1) `DDoS`(1) `DKIM`(1) `DMARC`(1) `DNSSEC`(1) `EVPN`(1) `FIB`(1) `GitHub`(1) `HPACK`(1) `HTB`(1) `HTTP/2`(1) `HTTP2`(1) `Happy-Eyeballs`(1) `IPv6`(1) `IP冲突`(1) `IRF`(1) `InboundContext`(1) `JSON`(1) `JSON5`(1) `JSONC`(1) `LLM网关`(1) `LiteLLM`(1) `MAC地址`(1) `MAC地址表`(1) `MAD`(1) `MX`(1) `NS`(1) `NetStream`(1) `Noise协议`(1) `OSPF`(1) `OpenAI兼容`(1) `OpenWrt`(1) `PTR`(1) `Peak rate`(1) `Postman`(1) `Protobuf`(1) `REST`(1) `RPC`(1) `Route-Aggregation`(1) `SNAT`(1) `SNMP`(1) `SOA`(1) `SPF`(1) `SRV`(1) `SVCB`(1) `SVI`(1) `SYN flood`(1) `SYN_RECV`(1) `ShellCrash`(1) `TBF`(1) `TIME_WAIT`(1) `TOML`(1) `TPROXY`(1) `TXT`(1) `UID`(1) `UoT`(1) `VLAN`(1) `VPN`(1) `VPN实例`(1) `VTEP`(1) `VXLAN`(1) `YAML`(1) `active-backup`(1) `anytls`(1) `arp`(1) `arping`(1) `auto-route`(1) `balance-alb`(1) `balance-rr`(1) `birdc`(1) `bonding`(1) `branch`(1) `conntrack`(1) `credential-helper`(1) `dd`(1) `df`(1) `dig`(1) `docker`(1) `dropbear`(1) `du`(1) `external-controller`(1) `fallback`(1) `fd`(1) `final`(1) `flow-interval`(1) `flower`(1) `fw`(1) `gh`(1) `gvisor`(1) `http.server`(1) `inode`(1) `ip neigh`(1) `ip rule`(1) `iperf3`(1) `iptables`(1) `iputils`(1) `kali`(1) `kde`(1) `kscreenlocker`(1) `link-aggregation`(1) `linux`(1) `listener`(1) `lsof`(1) `macOS`(1) `mpstat`(1) `ncdu`(1) `netem`(1) `netns`(1) `netstat`(1) `no-resolve`(1) `openvpn`(1) `passwd`(1) `plasma`(1) `powerdevil`(1) `provider`(1) `proxy-server-nameserver`(1) `rc-local`(1) `redirect`(1) `rm`(1) `rule_set`(1) `shell`(1) `sing-tun`(1) `sniff`(1) `ss`(1) `ssh-rsa`(1) `stelnet`(1) `su`(1) `sudo`(1) `syncookies`(1) `sysstat`(1) `systemd`(1) `tc`(1) `tcp`(1) `telnet`(1) `token`(1) `tproxy`(1) `transit`(1) `tunnel`(1) `u32`(1) `uRPF`(1) `udp`(1) `urltest`(1) `useradd`(1) `v2ray`(1) `veth`(1) `whoami`(1) `三层交换机`(1) `主机探测`(1) `代理协议`(1) `令牌桶`(1) `优化`(1) `使用说明`(1) `元`(1) `内容审核`(1) `内核态`(1) `出站`(1) `分流`(1) `分类器`(1) `初始化`(1) `利用率`(1) `加密`(1) `半连接`(1) `协议调试`(1) `压测`(1) `可观测性`(1) `命令速查`(1) `备份`(1) `多宿主`(1) `多路复用`(1) `学习路径`(1) `实验`(1) `容器`(1) `局域网`(1) `屏保`(1) `带宽测试`(1) `开机自启`(1) `微服务`(1) `性能测试`(1) `息屏`(1) `报文`(1) `排障`(1) `接入层`(1) `控制面`(1) `推送`(1) `文件句柄`(1) `文件名`(1) `日志`(1) `明文传输`(1) `本地服务`(1) `构建`(1) `模型路由`(1) `模拟实验`(1) `注释`(1) `流式调用`(1) `流量型攻击`(1) `流量控制`(1) `流量监管`(1) `生命周期`(1) `硬盘`(1) `私有仓库`(1) `空间`(1) `端口`(1) `端口占用`(1) `端口流量`(1) `端口测试`(1) `策略路由`(1) `缓存`(1) `编译标签`(1) `网卡绑定`(1) `网络`(1) `网络命名空间`(1) `网络排错`(1) `网络规划`(1) `脚本`(1) `自动化`(1) `虚拟机`(1) `规则`(1) `规则引擎`(1) `订阅`(1) `请求行`(1) `负载分担`(1) `负载均衡`(1) `路由协议`(1) `路由守护进程`(1) `路由收敛`(1) `路由过滤`(1) `跳板`(1) `过滤器`(1) `运维`(1) `进程`(1) `远程登录`(1) `连接数`(1) `连接生命周期`(1) `邮件`(1) `链路聚合`(1) `锁屏`(1) `镜像`(1) `限速`(1) `陷阱`(1) `静态文件`(1) `静态绑定`(1) `黑屏`(1)
