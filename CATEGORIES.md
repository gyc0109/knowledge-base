# 分类

> 由 `python3 scripts/build_index.py` 自动生成，最后更新 2026-10-29，共 76 篇。**不要手工编辑本文件。**

## tech (64)

### network (25)

| 日期 | 标题 | 状态 | 标签 |
| --- | --- | --- | --- |
| 2026-10-28 | [VXLAN over WireGuard 的 CPE 二层链路：六层分工、wg1432/VXLAN1400/实测1382 的 MTU 逐字节账、nolearning+禁泛洪下的 EVPN 转发与 Type-2/Type-3 精确语义](tech/network/2026-10-28-CPE六层链路与VXLAN-over-WireGuard-MTU账与无泛洪EVPN转发.md) | resolved | SDN SD-WAN CPE VXLAN WireGuard EVPN BGP FRR Type-2 Type-3 FDB BUM MTU MSS iptables nolearning 网桥 |
| 2026-10-25 | [开了透明代理后 ping 谷歌不通但网页能开——ICMP 为什么进不了代理隧道、怎么判断是不是真故障](tech/network/2026-10-25-开透明代理后ping不通但网页能开-ICMP为什么不会被代理.md) | done | ICMP ping 透明代理 iptables NAT REDIRECT trojan TUN 排错 |
| 2026-10-24 | [一套 SD-WAN 控制器的技术栈逐项介绍：管理面 Django/Celery/MySQL/Redis/Vue/uWSGI、控制面 Go/gRPC/TLS、数据面 FRR/GoBGP/WireGuard/VXLAN/iptables 各自解决什么问题](tech/network/2026-10-24-SD-WAN控制器技术栈-管理面控制面数据面各组件职责与最小示例.md) | resolved | SDN SD-WAN 控制器 Django DRF Celery MySQL Redis Vue uWSGI Go goroutine gRPC Protobuf TLS mTLS zap YAML FRRouting GoBGP BGP EVPN WireGuard VXLAN iptables conntrack SQLite GORM UDP |
| 2026-10-23 | [gRPC 是什么：HTTP/2 上跑 Protobuf 的 RPC 框架，四种流式调用与 REST 对比](tech/network/2026-10-23-gRPC-是什么-HTTP2上的Protobuf-RPC与四种流式调用.md) | open | gRPC Protobuf HTTP/2 RPC 微服务 流式调用 REST |
| 2026-10-21 | [用 netns + WireGuard + BIRD 在一台机器上最小化模拟 SD-WAN：netns 拓扑、BGP 过滤器与可复现的收敛现象](tech/network/2026-10-21-netns-WireGuard-BIRD-最小化模拟SD-WAN组网.md) | resolved | SDN SD-WAN WireGuard BIRD BGP netns veth VNI MTU ECMP 模拟实验 路由收敛 SNAT |
| 2026-10-20 | [SD-WAN 多站点组网是怎么搭起来的：节点 ASN、物理线路、VNI 隧道、BGP 对等与路由表如何逐层对上（transit 与 branch 节点对照）](tech/network/2026-10-20-SD-WAN-多站点组网-线路-VNI隧道与BGP对等的关系.md) | resolved | SDN SD-WAN WireGuard VNI BGP ASN transit branch ECMP 路由表 Overlay 隧道 网络规划 |
| 2026-10-20 | [SDN 的 VXLAN Overlay 怎么读：VNI 与 VTEP、远端 ARP 抑制、BGP 下一跳递归，以及面板字段逐项对照](tech/network/2026-10-20-SDN-VXLAN-Overlay-面板字段解读.md) | resolved | SDN VXLAN VNI VTEP SVI EVPN Overlay BGP ECMP ARP抑制 MTU 路由表 |
| 2026-10-09 | [DDoS 会导致服务器连接数突增吗：按攻击层分三类、syncookies 的抑制作用，以及连接数高企时怎么区分网络攻击与应用侧问题](tech/network/2026-10-09-DDoS-与服务器连接数-哪些攻击会让连接突增.md) | open | DDoS SYN flood 连接数 SYN_RECV syncookies 半连接 CC攻击 流量型攻击 conntrack CLOSE_WAIT CPU-si 排障 |
| 2026-10-08 | [Linux 路由表怎么看：逐字段解读、最长前缀匹配，以及为什么分多个表与策略路由](tech/network/2026-10-08-Linux-路由表-为什么分多个表与策略路由.md) | open | 路由表 ip route ip route get 最长前缀匹配 默认路由 metric 策略路由 ip rule 多宿主 负载均衡 网络命名空间 FIB 交换机 MAC地址表 VLAN 三层交换机 |
| 2026-10-08 | [WireGuard VPN 介绍与配置：内核态实现、Noise 协议与多 peer 组网](tech/network/2026-10-08-WireGuard-VPN-介绍与配置.md) | open | WireGuard VPN UDP 加密 隧道 内核态 Noise协议 |
| 2026-10-08 | [arp 命令：查看与操作 ARP 缓存，静态绑定与 ip neigh 现代替代](tech/network/2026-10-08-arp-命令-查看与操作ARP缓存.md) | open | arp ARP缓存 MAC地址 net-tools iproute2 ip neigh 静态绑定 |
| 2026-10-08 | [arping 命令介绍：L2 层主机探测、IP 冲突检测与主动 ARP](tech/network/2026-10-08-arping-命令介绍.md) | open | arping ARP 网络排查 IP冲突 主机探测 iputils |
| 2026-10-08 | [telnet 命令介绍：远程登录、端口连通性测试与协议调试](tech/network/2026-10-08-telnet-命令介绍.md) | open | telnet 端口测试 协议调试 远程登录 TCP 明文传输 |
| 2026-10-05 | [ss 与 netstat 查看网络连接的区别与选择](tech/network/2026-10-05-ss-与-netstat-查看网络连接的区别与选择.md) | open | ss netstat 网络排查 端口占用 iproute2 net-tools TIME_WAIT |
| 2026-09-29 | [DNS 各类记录值有什么用：A / AAAA / CNAME / NS / SOA / MX / SRV / TXT / PTR / CAA / HTTPS 各管什么，以及 DNSSEC 如何防伪造](tech/network/2026-09-29-DNS-记录类型各自有什么用.md) | open | DNS 域名解析 MX TXT NS SOA SRV PTR CAA DKIM SPF DMARC SVCB DNSSEC 邮件 |
| 2026-09-29 | [DNS 记录类型：A 与 AAAA 是什么，为什么两个都要配](tech/network/2026-09-29-DNS-A与AAAA记录详解.md) | open | DNS 域名解析 A记录 AAAA IPv6 Happy-Eyeballs dig |
| 2026-09-29 | [HTTP 请求在网线上长什么样：curl 怎么把命令行变成报文](tech/network/2026-09-29-HTTP-报文结构与curl-参数映射.md) | open | HTTP curl 报文 请求行 Content-Length HTTP2 HPACK ALPN TCP 排错 |
| 2026-09-29 | [Linux bonding 网卡绑定：七种模式逐个详解、LACP 为什么只有 802.3ad 需要、核心参数、配置与故障排查](tech/network/2026-09-29-Linux-bonding-网卡绑定详解.md) | open | bonding 网卡绑定 LACP 802.3ad active-backup balance-rr balance-alb Linux 高可用 |
| 2026-09-29 | [QoS CAR 流量监管怎么用：cir / cbs / pir / pbs 参数拆解、令牌桶与突发时间计算、双色与三色监管、CAR 与 GTS 的区别](tech/network/2026-09-29-QoS-CAR-流量监管命令详解.md) | open | QoS CAR 流量监管 令牌桶 华为 H3C |
| 2026-09-29 | [curl 常用参数与替代 Postman：一条命令顶掉整个 Postman](tech/network/2026-09-29-curl-常用参数与替代Postman.md) | open | curl HTTP Postman 命令行 API调试 排错 脚本 |
| 2026-09-29 | [tc 流量控制详解：TBF / HTB / netem 三类 qdisc，以及按 IP、端口用 flower / u32 / iptables MARK 分流限速](tech/network/2026-09-29-tc-流量控制限速详解.md) | open | tc 流量控制 限速 TBF HTB netem iptables 分流 flower u32 fw Linux QoS |
| 2026-09-24 | [BIRD 是什么：只做控制平面的路由守护进程，配置语言、过滤器语法、birdc 与选路算法](tech/network/2026-09-24-BIRD-是什么-配置语法与-birdc.md) | open | BIRD BGP birdc 路由过滤 过滤器 路由守护进程 |
| 2026-09-24 | [OpenVPN 报 User authentication failed 是什么意思：怎么区分认证失败与其它 TLS 错误、客户端与服务端日志怎么读、配置与证书怎么核对](tech/network/2026-09-24-openvpn-user-authentication-failed.md) | open | openvpn 认证 TLS 网络排错 |
| 2026-09-24 | [学 BIRD 需要哪些前置知识：从 IP 转发到 BGP 的四层自测、学习路径与实验环境搭建](tech/network/2026-09-24-学-BIRD-需要哪些前置知识.md) | open | BIRD BGP 路由协议 学习路径 OSPF |
| 2026-09-23 | [iperf3 是什么与怎么用：连接模型、输出每一列怎么读、TCP 与 UDP 怎么选、常用参数、压测踩坑与排错](tech/network/2026-09-23-iperf3-带宽测试工具.md) | resolved | iperf3 网络 带宽测试 性能 tcp udp 压测 |

### proxy/clash (17)

| 日期 | 标题 | 状态 | 标签 |
| --- | --- | --- | --- |
| 2026-10-25 | [小米路由器 ShellCrash 长期落地——ramfs 下的自启持久化、开机 crontab 被清空、全量节点固定到可用中继、国内站时快时慢的 DNS 分流修复、断电重启后的出站自环、一次失败就锁死自启的 .start_error 与本地 Web 面板](tech/proxy/clash/2026-10-25-小米路由器ShellCrash长期落地-ramfs下自启持久化与开机crontab被清空及全量节点固定与本地Web面板.md) | done | ShellCrash sing-box OpenWrt 小米路由器 透明代理 自启 crontab ramfs DNS劫持 trojan GOMEMLIMIT yacd 小内存 rule_set geosite-cn DNS分流 出站自环 gid procd start_error 配置损坏 自愈 |
| 2026-10-24 | [ShellCrash 用 user.yaml 接管订阅自带 DNS 的实操——机场防阻断调整后的修复步骤与必补的 listen 行](tech/proxy/clash/2026-10-24-ShellCrash保留机场订阅自带DNS的方法-防阻断调整后节点全超时的修复.md) | done | ShellCrash DNS user.yaml proxy-server-nameserver DoH 排错 nftables |
| 2026-10-22 | [Clash 学习实验区：目录约定、100 行教学代理与源码对照路线](tech/proxy/clash/2026-10-22-Clash学习实验区-目录约定与最小教学代理.md) | open | Clash mihomo 源码阅读 实验 Python 代理 |
| 2026-10-22 | [DNS 模块与 fake-ip：四路 resolver 全局注入、中间件链新解、双上游并发实测、fake-ip 池递增回收与反查还原](tech/proxy/clash/2026-10-22-DNS模块与fake-ip-中间件链与双上游并发和fake-ip池反查还原.md) | resolved | mihomo 源码阅读 DNS fake-ip DoH |
| 2026-10-22 | [ShellCrash DNS覆写把订阅DNS换成公共DNS，导致节点全部超时——从 dns 段生成机制到修复与验证](tech/proxy/clash/2026-10-22-ShellCrash-DNS覆写覆盖订阅DNS-节点全部超时的排查与修复.md) | resolved | ShellCrash Clash mihomo DNS OpenWrt 排错 proxy-server-nameserver DoH |
| 2026-10-22 | [TUN 与 sing_tun：/dev/net/tun 的 IP 包如何变成 Metadata、mips/gvisor/system/mixed 四栈对照、DNS 劫持与 auto-route 和 TPROXY 的关系](tech/proxy/clash/2026-10-22-TUN与sing_tun-IP包到Metadata的三栈对照-gvisor与system实测-auto-route与TPROXY关系.md) | resolved | mihomo 源码阅读 TUN sing-tun 透明代理 |
| 2026-10-22 | [UDP 全链路：哈希分片队列与目的 NAT 映射、SOCKS5 UDP ASSOCIATE 分帧实测、透明代理 TPROXY 对照](tech/proxy/clash/2026-10-22-UDP全链路-哈希分片队列与NAT映射-SOCKS5-UDP-ASSOCIATE实测与透明代理对照.md) | resolved | mihomo 源码阅读 UDP SOCKS5 TPROXY |
| 2026-10-22 | [mihomo 三个核心接口验证：Metadata 全字段、RuleMatchHelper 的惰性 DNS、ProxyAdapter 的 Unwrap 组解包](tech/proxy/clash/2026-10-22-mihomo三个核心接口读懂-Metadata与Rule和ProxyAdapter及RuleMatchHelper惰性设计.md) | resolved | mihomo 源码阅读 接口设计 fake-ip Go |
| 2026-10-22 | [mihomo 源码环境搭建与第一次跑通：浅克隆固定版本、ldflags 版本注入、最小配置启动](tech/proxy/clash/2026-10-22-mihomo源码环境-浅克隆v1.19.33编译与最小配置启动.md) | resolved | mihomo Go 源码阅读 编译 配置 |
| 2026-10-22 | [mihomo（Clash.Meta）内核源码导读：从启动、规则匹配到一条连接走完的完整路径](tech/proxy/clash/2026-10-22-mihomo内核源码导读-从启动到一条连接走完.md) | open | mihomo Clash 源码阅读 Go 代理 透明代理 DNS |
| 2026-10-22 | [一条 TCP 连接在 tunnel 里的生命周期：handleTCPConn 插桩实测，fake-ip 反查与规则匹配的落地顺序](tech/proxy/clash/2026-10-22-一条TCP连接在tunnel里的生命周期-插桩验证handleTCPConn九步.md) | resolved | mihomo 源码阅读 tunnel fake-ip UDP |
| 2026-10-22 | [入站 listener 如何把连接变成 Metadata：mixed 首字节协议探测实测、HTTP/SOCKS 两条入站路径对照](tech/proxy/clash/2026-10-22-入站listener-如何把TCP连接变成Metadata-mixed协议探测与HTTP-SOCKS入站对照.md) | resolved | mihomo 源码阅读 listener HTTP代理 SOCKS5 |
| 2026-10-22 | [出站与协议精读：Direct→Trojan→AnyTLS 逐层对照，本机双实例打通 trojan 全链路（服务端/客户端/协议报文结构）](tech/proxy/clash/2026-10-22-出站与协议精读-本机双实例打通trojan全链路-direct与trojan与anytls逐层对照.md) | resolved | mihomo 源码阅读 trojan anytls TLS |
| 2026-10-22 | [控制面 REST API：hub/route 路由全景与认证、PATCH 热改 vs PUT 重载的 force 语义、流式 logs/traffic 实测](tech/proxy/clash/2026-10-22-控制面REST-API-hub-route路由认证-PATCH热改与PUT重载的force语义-流式logs与traffic.md) | resolved | mihomo 源码阅读 REST-API external-controller |
| 2026-10-22 | [策略组与订阅 provider：版本号缓存 GetProxies、四类组挑选算法逐个实测、provider 热更新与 store-selected 持久化](tech/proxy/clash/2026-10-22-策略组与订阅provider-四类组挑选算法实测与provider热更新-store-selected持久化.md) | resolved | mihomo 源码阅读 策略组 provider REST-API |
| 2026-10-22 | [规则引擎从 YAML 字符串到 Rule 对象：ParseRulePayload 拆包、Match 命中实测、no-resolve 拼错静默失效的坑](tech/proxy/clash/2026-10-22-规则引擎从YAML字符串到Rule对象-parse拆包Match命中与no-resolve静默失效的坑.md) | resolved | mihomo 源码阅读 规则 no-resolve Go |
| 2026-10-22 | [配置如何变成内核状态：main.go → executor.Parse → ApplyConfig 分发链与 -t 校验定位](tech/proxy/clash/2026-10-22-配置如何变成内核状态-main.go到executor.ApplyConfig的启动链.md) | resolved | mihomo 源码阅读 配置 启动流程 Go |

### proxy/sing-box (11)

| 日期 | 标题 | 状态 | 标签 |
| --- | --- | --- | --- |
| 2026-10-23 | [sing-box 阶段 0 环境：浅克隆 v1.14.3、ldflags 版本注入、编译标签体系与最小配置跑通](tech/proxy/sing-box/2026-10-23-sing-box阶段0-环境与跑起来-浅克隆v1.14.3编译标签与最小配置.md) | resolved | sing-box Go 源码阅读 编译 编译标签 配置 |
| 2026-10-23 | [sing-box 阶段 1 启动与配置加载：JSON 两段式解码、box.New 装配顺序、四阶段 Start 与 SIGHUP 热重载](tech/proxy/sing-box/2026-10-23-sing-box阶段1-启动与配置加载-JSON两段式解码与box.New装配顺序-四阶段Start与SIGHUP热重载.md) | resolved | sing-box 源码阅读 配置 启动流程 生命周期 Go |
| 2026-10-23 | [sing-box 阶段 10：TUN 与透明代理——system/gvisor/mixed 三栈、auto_route 装的 table 2022 与 9000 段规则、auto_redirect 的 nftables 前提、UoT 的 magic 地址与帧格式、redirect 与 tproxy 各自怎么取回原目标](tech/proxy/sing-box/2026-10-23-sing-box阶段10-TUN与透明代理-三栈对照与auto-route-UoT帧格式-redirect与tproxy的取原目标方式.md) | resolved | sing-box 源码阅读 TUN 透明代理 gvisor auto-route UoT redirect tproxy Go |
| 2026-10-23 | [sing-box 阶段 2 一条连接的生命周期：从 Accept 到双向 relay 的八步链路、连接 ID 日志与规则命中实测](tech/proxy/sing-box/2026-10-23-sing-box阶段2-一条连接的生命周期-从Accept到relay的八步链路与连接ID日志.md) | resolved | sing-box 源码阅读 连接生命周期 日志 路由 Go |
| 2026-10-23 | [sing-box 阶段 3 核心抽象：Inbound/Outbound/Router/Rule 四组接口、InboundContext 字段全景与 mihomo Metadata 逐项对照](tech/proxy/sing-box/2026-10-23-sing-box阶段3-核心抽象-Inbound与Outbound与Router与Rule四组接口-InboundContext字段全景与mihomo对照.md) | resolved | sing-box 源码阅读 接口设计 InboundContext Go |
| 2026-10-23 | [sing-box 阶段 4 入站：mixed 首字节分派、socks4/socks5 与 HTTP 代理裸报文实测、CONNECT 应答时机差异、sniff 嗅探与入站协议的两层区分](tech/proxy/sing-box/2026-10-23-sing-box阶段4-入站-mixed首字节分派socks4与socks5与HTTP代理裸报文实测-嗅探动作与入站协议的两层区分.md) | resolved | sing-box 源码阅读 代理协议 SOCKS5 HTTP代理 sniff |
| 2026-10-23 | [sing-box 阶段 5 路由：规则字段分组的与或语义、type logical 的嵌套与 invert、inline/local/remote 三种 rule_set、动作终结性与 final 兜底](tech/proxy/sing-box/2026-10-23-sing-box阶段5-路由-规则字段分组的与或语义-逻辑规则与三种rule_set-动作终结性与final兜底.md) | resolved | sing-box 源码阅读 路由 规则引擎 rule_set final |
| 2026-10-23 | [sing-box 阶段 6 出站与协议：direct 与 block 出站、trojan 全链路——56 字节 key 的握手、UDP 帧格式与 fallback 抗探测](tech/proxy/sing-box/2026-10-23-sing-box阶段6-出站-direct与block与trojan全链路-56字节key握手-UDP帧格式与fallback抗探测.md) | resolved | sing-box 源码阅读 出站 trojan TLS fallback 多路复用 |
| 2026-10-23 | [sing-box 阶段 7 DNS：type 化的 servers 与两套规则引擎、缓存键的三要素、fake-ip 的分配与反查还原](tech/proxy/sing-box/2026-10-23-sing-box阶段7-DNS-type化servers与两套规则引擎-缓存键三要素与fake-ip分配反查还原.md) | resolved | sing-box 源码阅读 DNS fake-ip 缓存 |
| 2026-10-23 | [sing-box 阶段 8 组与订阅：selector 与 urltest 的挑选算法、懒启动测速与 tolerance 滞回、内核里没有「订阅」这件事](tech/proxy/sing-box/2026-10-23-sing-box阶段8-组与订阅-selector与urltest的挑选算法-懒测速与tolerance滞回-内核没有订阅.md) | resolved | sing-box 源码阅读 策略组 urltest 订阅 |
| 2026-10-23 | [sing-box 阶段 9 控制面：clashapi 的 REST 与 v2rayapi 的 gRPC 统计、两种鉴权与「clash_mode 只是普通规则」、三条流式通道与 typed-nil 崩溃](tech/proxy/sing-box/2026-10-23-sing-box阶段9-控制面-clashapi的REST与v2rayapi的gRPC统计-鉴权与clash-mode规则化-流式三通道与typed-nil崩溃.md) | resolved | sing-box 源码阅读 控制面 Clash API gRPC v2ray 可观测性 |

### linux (9)

| 日期 | 标题 | 状态 | 标签 |
| --- | --- | --- | --- |
| 2026-10-16 | [mpstat 介绍：逐核心的 CPU 时间去向、十个百分比列怎么读，以及与 top/vmstat/sar/pidstat/iostat 的横向对比](tech/linux/2026-10-16-mpstat-逐核心看CPU时间去向.md) | resolved | mpstat sysstat CPU 性能 排查 虚拟机 |
| 2026-10-12 | [Linux 新建用户并切换：adduser 与 useradd 的差异、su 与 su - 的区别、加 sudo 权限](tech/linux/2026-10-12-新建用户并切换-su-与-sudo-加权限.md) | resolved | 用户 账号 useradd sudo su |
| 2026-10-12 | [Linux 用户怎么看：当前身份、账号列表、谁在线、哪些账号真能登录](tech/linux/2026-10-12-查看-Linux-有哪些用户.md) | resolved | 用户 账号 passwd UID whoami 排查 |
| 2026-10-05 | [lsof 怎么用：输出解读、筛选规则、常用场景和实测示例](tech/linux/2026-10-05-lsof-怎么用-常用场景.md) | resolved | lsof 进程 端口 排错 文件句柄 磁盘 fd |
| 2026-10-01 | [dd 命令做什么用：复制、转换、测试磁盘性能](tech/linux/2026-10-01-dd-命令做什么用.md) | resolved | dd 磁盘 性能测试 备份 镜像 命令行 |
| 2026-10-01 | [查看磁盘使用量和可用空间：df、du 和那几个坑](tech/linux/2026-10-01-查看磁盘使用量和可用空间.md) | resolved | 磁盘 硬盘 空间 df du inode ncdu 排错 |
| 2026-09-26 | [KDE Plasma 桌面怎么设置常亮不息屏（含 Kali）：powerdevil 与 kscreenlocker 配置、改完不生效怎么排查、X11 与 Wayland 差异，以及五种免改设置的临时工具](tech/linux/2026-09-26-KDE-Plasma-设置不息屏不锁屏.md) | resolved | kde plasma kali 息屏 黑屏 屏保 锁屏 powerdevil kscreenlocker 排错 |
| 2026-09-25 | [文件名以横杠开头导致 rm 报错：五种写法实测哪些能用、怎么找出全部这类文件、三个真实成因，以及其他命令的同类坑](tech/linux/2026-09-25-文件名以横杠开头导致-rm-报错.md) | resolved | shell rm 命令行 排错 文件名 陷阱 |
| 2026-09-24 | [rc.local 是什么、现在还有没有必要用，以及 After=network.target 为什么仍不等于网络可用](tech/linux/2026-09-24-rc-local-是什么还有没有必要用.md) | resolved | rc-local systemd 开机自启 初始化 linux 排错 |

### ai (1)

| 日期 | 标题 | 状态 | 标签 |
| --- | --- | --- | --- |
| 2026-09-24 | [LiteLLM 是什么：LLM 网关的定位与两种使用形态、Python SDK / OpenAI SDK / curl 三种调用方式、统一请求结构与集中管密钥，以及和相近工具的区别](tech/ai/2026-09-24-LiteLLM-是什么.md) | resolved | LiteLLM LLM网关 模型路由 OpenAI兼容 AI基础设施 |

### proxy (1)

| 日期 | 标题 | 状态 | 标签 |
| --- | --- | --- | --- |
| 2026-10-24 | [小内存路由器跑代理的轻量方案对比——内存花在内核的哪一层，以及 GOMEMLIMIT / sing-box / Xray+ipset / ss-redir 四档取舍](tech/proxy/2026-10-24-小内存路由器跑代理的轻量方案对比-内核内存构成与GOMEMLIMIT及sing-box与Xray与ss-redir四档取舍.md) | done | ShellCrash mihomo sing-box Xray shadowsocks ipset GOMEMLIMIT 透明代理 选型 内存 |

## ops (11)

### tools (8)

| 日期 | 标题 | 状态 | 标签 |
| --- | --- | --- | --- |
| 2026-10-26 | [Mermaid 语法：流程图、时序图、类图、状态图、ER 图的写法与常见报错](ops/tools/2026-10-26-Mermaid-语法-常用图表写法与常见报错.md) | open | Mermaid 图表 Markdown 流程图 时序图 类图 状态图 ER图 语法 |
| 2026-10-22 | [SSH 两级跳板：macOS 上免 sshpass 传密码，以及老设备只提供 ssh-rsa 主机密钥时的连接参数](ops/tools/2026-10-22-SSH两级跳板-macOS-askpass与老设备ssh-rsa.md) | resolved | SSH 跳板 macOS ssh-rsa 自动化 dropbear |
| 2026-10-21 | [Python 起本地 HTTP 服务：http.server 的命令参数、默认行为与限制](ops/tools/2026-10-21-Python-起本地HTTP服务-http.server命令与限制.md) | open | Python http.server HTTP 静态文件 本地服务 局域网 |
| 2026-10-08 | [JSON 不能加注释：标准不支持，但有多种变通方案](ops/tools/2026-10-08-JSON-不能加注释-标准不支持与变通方案.md) | open | JSON JSONC JSON5 配置 注释 YAML TOML |
| 2026-10-07 | [CMAKE_BUILD_TYPE=Release 做什么用：优化等级、NDEBUG 陷阱与三种传参方式](ops/tools/2026-10-07-CMAKE_BUILD_TYPE-Release-做什么用.md) | resolved | CMake 编译 构建 优化 |
| 2026-10-01 | [gh auth login 与 GitHub 私库认证：credential helper 让 git clone 不再手贴 token](ops/tools/2026-10-01-gh-auth-与GitHub私库认证.md) | open | gh GitHub 认证 credential-helper git SSH token 私有仓库 排错 CI |
| 2026-09-29 | [Docker 常用指令：镜像、容器、数据卷、网络、清理五条线，外加底层机制、网络全链路与实验测试](ops/tools/2026-09-29-Docker-常用指令速查.md) | resolved | docker 容器 命令速查 运维 |
| 2026-09-25 | [推送连续被分类器的临时故障挡住：怎么分清临时故障与内容违规，以及怎么重试](ops/tools/2026-09-25-推送被分类器临时故障挡住.md) | resolved | 内容审核 分类器 推送 git 排错 |

### deploy (3)

| 日期 | 标题 | 状态 | 标签 |
| --- | --- | --- | --- |
| 2026-10-22 | [H3C 交换机 port link-aggregation group 1 是干什么的：成员口入组、二层与三层聚合的完整配置、静态与 LACP 动态聚合对比](ops/deploy/2026-10-22-H3C-链路聚合-port-link-aggregation-group命令.md) | open | H3C 链路聚合 link-aggregation Bridge-Aggregation Route-Aggregation LACP 交换机 高可用 负载分担 |
| 2026-10-10 | [华为交换机查看端口流量：实时速率、历史峰值 Peak rate、利用率与采样窗口](ops/deploy/2026-10-10-华为交换机查看端口流量与峰值.md) | open | 华为 交换机 Comware 端口流量 Peak rate flow-interval 利用率 SNMP NetStream |
| 2026-10-08 | [华为接入交换机配置归纳：IRF 堆叠、VPN 实例、BFD MAD 与两种接入场景对比](ops/deploy/2026-10-08-华为接入交换机配置归纳.md) | open | 华为 交换机 IRF VPN实例 BFD MAD uRPF 接入层 Comware SSH stelnet ACL |

## misc (1)

| 日期 | 标题 | 状态 | 标签 |
| --- | --- | --- | --- |
| 2026-09-23 | [怎么往这个知识库里记一条问题：先翻旧笔记、同一主题归一篇、标题要写全](misc/2026-09-23-怎么往知识库里记一条问题.md) | resolved | 元 使用说明 |
