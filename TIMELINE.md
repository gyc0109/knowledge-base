# 时间线

> 由 `python3 scripts/build_index.py` 自动生成，最后更新 2026-12-18，共 111 篇。**不要手工编辑本文件。**

## 2026-12 (5)

- **17日** [DeepSeek Harness 的指令文件是什么——兼容 CLAUDE.md 与 AGENTS.md、项目根到 cwd 的加载顺序、.local.md 覆盖层、用户全局目录、去重与字节预算](tech/ai/2026-12-17-DeepSeek-Harness-指令文件-AGENTS.md与CLAUDE.md-加载顺序覆盖层与预算.md) — `tech/ai` · resolved
- **16日** [华为交换机 RoCE 功能是什么：无损以太网里的 PFC、ECN、ETS、Buffer、PFC 死锁与风暴防护，DCQCN 如何配合，RoCEv1 与 RoCEv2 的区别及配置排错](tech/network/2026-12-16-华为交换机RoCE功能是什么-无损以太网PFC与ECN-DCQCN-ETS-PFC死锁与风暴防护-RoCEv1与v2及配置排错.md) — `tech/network` · resolved
- **15日** [Shell 单词分割（Word Splitting）是什么：IFS 规则、引号与展开顺序、$@ 与数组的写法、常见坑，以及 bash/dash/zsh 的差异](tech/linux/2026-12-15-shell-单词分割Word-Splitting-IFS与引号展开顺序及bash-dash-zsh差异.md) — `tech/linux` · resolved
- **15日** [服务器新增第二个公网 IP 是否可行：云主机 EIP、IDC 同网段与跨网段、路由器 1:1 NAT 三种路径，以及 Linux 多 IP 配置、源地址选择与常见坑](tech/network/2026-12-15-服务器新增第二个公网IP是否可行-云主机EIP与IDC多IP-同网段与跨网段-多默认路由与源地址选择.md) — `tech/network` · resolved
- **03日** [pam_tally2 与 pam_faillock/faillock 是什么：登录失败计数、账号锁定、查看与解锁的两代 PAM 模块](tech/linux/2026-12-03-pam_tally2与pam_faillock-faillock登录失败锁定与解锁.md) — `tech/linux` · resolved

## 2026-11 (17)

- **30日** [VPC 网络是什么：云上虚拟私有云的 CIDR、子网、路由表、IGW/NAT 网关、对等连接与安全组，AWS 与阿里云逐项对照，以及它和 Cisco vPC（Virtual PortChannel）的区别](tech/network/2026-11-30-VPC网络是什么-云上虚拟私有云的CIDR子网路由网关对等连接与安全组-以及和Cisco-vPC的区别.md) — `tech/network` · resolved
- **30日** [ipset 命令详解：hash/bitmap/list 各集合类型怎么选、create/add/test/save/restore 常用命令、和 iptables 的 set 匹配、动态黑白名单与开机持久化](tech/network/2026-11-30-ipset命令详解-集合类型与iptables匹配-动态黑白名单与持久化.md) — `tech/network` · resolved
- **23日** [7040 家庭软路由运维手册：设备与地址清单、服务端口与日常入口、文件布局、命令速查、故障对照表、维护计划与安全边界](ops/deploy/2026-11-23-7040-家庭软路由运维手册-设备清单-服务端口-日常入口-排错速查-维护计划.md) — `ops/deploy` · open
- **23日** [GitHub 国内下载慢：跨境链路、CDN 分流、git 协议开销与可落地的加速办法](tech/network/2026-11-23-GitHub国内下载慢-跨境链路CDN分流与加速办法.md) — `tech/network` · open
- **23日** [关掉 Clash 后所有网站都打不开：系统代理与 TUN 路由残留的排查](tech/network/2026-11-23-关闭Clash后全部断网-系统代理与TUN路由残留.md) — `tech/network` · resolved
- **19日** [在多层目录里按文件名或内容找脚本：find 通配匹配、fzf 模糊筛选、grep 与 ripgrep 全文搜索及 Windows 对应命令](tech/linux/2026-11-19-在多层目录里按文件名或内容找脚本-find模糊匹配与grep与rg全文搜索.md) — `tech/linux` · resolved
- **19日** [驾驭工程（Harness Engineering）是什么——模型外面那层的定义、与提示词工程和上下文工程的区别、八层组成、同一模型下 harness 强弱的差异](tech/ai/2026-11-19-驾驭工程是什么-Harness-Engineering模型外面那层环境与反馈回路.md) — `tech/ai` · resolved
- **18日** [sFlow 是什么：交换机的报文采样与计数器采样、UDP 6343 报文结构、采样率与误差估算，以及和 NetFlow/NetStream/SNMP/端口镜像的区别和华为 H3C 配置](tech/network/2026-11-18-sFlow-是什么-交换机报文采样与计数器采样-与NetFlow-NetStream-SNMP的区别及华为H3C配置.md) — `tech/network` · resolved
- **17日** [BIOS 设置每次断电就丢、NVMe 盘认不到：CMOS 电池与 Legacy/UEFI 启动链的关系](tech/linux/2026-11-17-BIOS设置断电就丢与NVMe认不到-CMOS电池和Legacy与UEFI启动链.md) — `tech/linux` · resolved
- **17日** [KDE 登录界面允许 root 直接登录：SDDM 的 MinimumUid 配置与隐患](tech/linux/2026-11-17-KDE-登录界面允许root直接登录-SDDM的MinimumUid配置与风险.md) — `tech/linux` · resolved
- **14日** [家庭软路由与 NAS 完整实施方案（现行版）：光猫桥接 VLAN 41 与 PPPoE 拨号、交换机 VLAN 10 与 trunk 上联、nftables 的 NAT 与 MSS 钳制、dnsmasq 只发 DHCP、mihomo TUN 与 fake-ip 分流、IPv6 方案 A、带闸门的切换 Runbook 与回退顺序](ops/deploy/2026-11-14-家庭软路由与NAS完整实施方案-光猫桥接VLAN41与PPPoE-交换机VLAN10与trunk-nftables的NAT与MSS钳制-dnsmasq只发DHCP-mihomo的TUN与fake-ip分流-IPv6方案A-带闸门的切换Runbook与回退顺序.md) — `ops/deploy` · open
- **14日** [软路由系统选型：OpenWrt 与 Debian 各自适合什么、同一台机器兼顾 NAS 时为什么不该裸装 OpenWrt、真要 OpenWrt 就跑在虚拟机里](tech/network/2026-11-14-软路由系统选型-OpenWrt与Debian各自适合什么-为什么NAS一体机不该裸装OpenWrt-要OpenWrt就跑在虚拟机里.md) — `tech/network` · resolved
- **13日** [LibreNMS 是什么：SNMP 自动发现、RRD 存储与告警的网络监控系统](ops/deploy/2026-11-13-LibreNMS-是什么-SNMP自动发现与RRD存储的网络监控.md) — `ops/deploy` · open
- **09日** [cp 命令能不能显示进度：-v 只打印文件名，用 rsync、pv、advcpmv 拿到进度条的四种办法](tech/linux/2026-11-09-cp-命令显示复制进度.md) — `tech/linux` · resolved
- **09日** [华为交换机端口检查命令：从 display interface brief 判断 up/down，到错包 CRC、光模块收发光、VLAN 与 MAC/STP/LLDP，以及 interface range 批量开关端口与 virtual-cable-test 线缆测试](ops/deploy/2026-11-09-华为交换机端口检查命令-状态协商错包光模块与VLAN-MAC-STP-LLDP-逐项对照.md) — `ops/deploy` · resolved
- **03日** [/var/spool/exim4 是什么：cron 输出堆成邮件队列、exim 停着文件照样涨、inode 被小文件占满怎么查和清](tech/linux/2026-11-03-var-spool-exim4-邮件队列占满inode.md) — `tech/linux` · resolved
- **03日** [Django CRUD 是怎么实现的：Model/ORM、通用类视图与 DRF ModelViewSet 的三层分工](tech/python/2026-11-03-Django-CRUD-是怎么实现的-Model-ORM-通用视图与DRF-ModelViewSet.md) — `tech/python` · resolved

## 2026-10 (71)

- **31日** [7040 上的服务层配置：磁盘挂载与目录规划、Samba 与 NFS 共享各自给谁用、Jellyfin 用 VAAPI 硬解的驱动与用户组、TMM 刮削与 NFO 落盘、投影仪走 DLNA 还是客户端、mihomo 的策略组与分流规则顺序及订阅自动更新、systemd 自启与依赖](ops/deploy/2026-10-31-7040-上的服务层配置-Samba与NFS共享-Jellyfin用VAAPI硬解并让投影仪直连-mihomo策略组与分流规则及订阅自动更新-开机自启.md) — `ops/deploy` · open
- **31日** [7040 家庭主路由与 NAS 落地清单：i7-6700 的四槽内存与 M.2 协议限制、S5130S-28P-EI 的端口与地址规划、加 I210 网卡后直接做主路由的阶段划分与回退、投影仪与智能音响走无线的带宽账](ops/deploy/2026-10-31-7040-家庭主路由与NAS落地清单-硬件升级-交换机端口地址规划-加I210网卡直接做主路由的阶段划分与回退.md) — `ops/deploy` · open
- **31日** [7040 家庭服务器保姆级搭建手册：现状盘点与采购清单、加了网卡后直接做主路由的接线、从装系统到交换机开局再到 SMB/NFS/Jellyfin/mihomo 跑通的逐步操作与每步的预期输出、一次性切桥接的顺序与回退、以及 i7-6700 这套配置在各场景下的性能边界](ops/deploy/2026-10-31-7040-家庭服务器保姆级搭建手册-现状盘点与采购清单-两种拓扑接线-从装系统到SMB与Jellyfin与mihomo跑通的逐步操作-性能边界评估.md) — `ops/deploy` · open
- **31日** [Debian 13 做家用主路由的逐条配置：每个文件解决什么问题、产生什么效果、怎么验证，含网卡固定命名、PPPoE 与 MTU 1492、MSS 钳制在 nftables 的正确位置、rp_filter 必须关、dnsmasq 只发 DHCP、mihomo TUN 与 fake-ip、TPROXY 补硬编码 IP（Telegram）的盲区、IPv6 的三种开法与 accept_ra=2 这个坑，以及光猫改不了桥接时的退路配置](ops/deploy/2026-10-31-Debian-13-做主路由的完整配置-PPPoE与MTU1492-MSS钳制-nftables-NAT与rp_filter-dnsmasq只发DHCP-mihomo-TUN的fake-ip分流.md) — `ops/deploy` · open
- **31日** [Vim 复制下面几行：y 与动作的行数计算、可视模式、寄存器与粘贴](ops/tools/2026-10-31-Vim复制下面几行-y与动作的行数计算.md) — `ops/tools` · open
- **31日** [python3 -m 是什么：按模块运行脚本、与直接跑文件的区别及常用 -m 工具](tech/python/2026-10-31-python3-m-是什么-以模块方式运行与常用-m工具.md) — `tech/python` · resolved
- **30日** [Celery 是什么：broker/worker/beat 的任务队列原理、最小示例与 Django/Flask 集成](tech/python/2026-10-30-Celery-是什么-任务队列原理与Django-Flask集成.md) — `tech/python` · resolved
- **30日** [Python 接口怎么构建：原生 WSGI、Flask 路由与 Django 视图/DRF 的对照](tech/python/2026-10-30-Python接口怎么构建-原生WSGI-Flask路由与Django视图.md) — `tech/python` · resolved
- **30日** [Python 接口怎么被调用：curl/requests/fetch 三种客户端与框架内部的路由分派](tech/python/2026-10-30-Python接口怎么被调用-curl-requests-fetch与框架路由分派.md) — `tech/python` · resolved
- **30日** [五元组是什么：源 IP、源端口、目的 IP、目的端口、传输层协议，以及它在 NAT、conntrack、ACL 与哈希分流里的作用](tech/network/2026-10-30-五元组是什么-源目IP端口与协议的作用.md) — `tech/network` · resolved
- **30日** [家用二手企业级交换机怎么选：二层与三层的分界、无风扇只能看官方名单、候选型号对比与 H3C S5130S-28P-EI 的参数和 Comware 开局配置](ops/deploy/2026-10-30-家用二手企业级交换机怎么选-二层与三层分界-无风扇判定与H3C-S5130S-28P-EI配置.md) — `ops/deploy` · resolved
- **30日** [改 /etc/hosts 模拟域名劫持：本地生效范围、不生效场景与在用业务的影响测试](tech/network/2026-10-30-改hosts模拟域名劫持-生效范围与不生效场景.md) — `tech/network` · open
- **30日** [旁路由与软路由的区别：两个词不在同一维度、单臂路由的数据流与带宽代价、网关指向与 DNS 劫持两种实现](tech/network/2026-10-30-旁路由与软路由的区别-单臂路由数据流与网关指向和DNS劫持两种实现.md) — `tech/network` · open
- **28日** [VXLAN over WireGuard 的 CPE 二层链路：六层分工、wg1432/VXLAN1400/实测1382 的 MTU 逐字节账、nolearning+禁泛洪下的 EVPN 转发与 Type-2/Type-3 精确语义](tech/network/2026-10-28-CPE六层链路与VXLAN-over-WireGuard-MTU账与无泛洪EVPN转发.md) — `tech/network` · resolved
- **26日** [Mermaid 语法：流程图、时序图、类图、状态图、ER 图的写法与常见报错](ops/tools/2026-10-26-Mermaid-语法-常用图表写法与常见报错.md) — `ops/tools` · open
- **25日** [小米路由器 ShellCrash 长期落地——ramfs 下的自启持久化、开机 crontab 被清空、全量节点固定到可用中继、国内站时快时慢的 DNS 分流修复、断电重启后的出站自环、一次失败就锁死自启的 .start_error 与本地 Web 面板](tech/proxy/clash/2026-10-25-小米路由器ShellCrash长期落地-ramfs下自启持久化与开机crontab被清空及全量节点固定与本地Web面板.md) — `tech/proxy/clash` · done
- **25日** [开了透明代理后 ping 谷歌不通但网页能开——ICMP 为什么进不了代理隧道、怎么判断是不是真故障](tech/network/2026-10-25-开透明代理后ping不通但网页能开-ICMP为什么不会被代理.md) — `tech/network` · done
- **24日** [ShellCrash 用 user.yaml 接管订阅自带 DNS 的实操——机场防阻断调整后的修复步骤与必补的 listen 行](tech/proxy/clash/2026-10-24-ShellCrash保留机场订阅自带DNS的方法-防阻断调整后节点全超时的修复.md) — `tech/proxy/clash` · done
- **24日** [一套 SD-WAN 控制器的技术栈逐项介绍：管理面 Django/Celery/MySQL/Redis/Vue/uWSGI、控制面 Go/gRPC/TLS、数据面 FRR/GoBGP/WireGuard/VXLAN/iptables 各自解决什么问题](tech/network/2026-10-24-SD-WAN控制器技术栈-管理面控制面数据面各组件职责与最小示例.md) — `tech/network` · resolved
- **24日** [小内存路由器跑代理的轻量方案对比——内存花在内核的哪一层，以及 GOMEMLIMIT / sing-box / Xray+ipset / ss-redir 四档取舍](tech/proxy/2026-10-24-小内存路由器跑代理的轻量方案对比-内核内存构成与GOMEMLIMIT及sing-box与Xray与ss-redir四档取舍.md) — `tech/proxy` · done
- **23日** [gRPC 是什么：HTTP/2 上跑 Protobuf 的 RPC 框架，四种流式调用与 REST 对比](tech/network/2026-10-23-gRPC-是什么-HTTP2上的Protobuf-RPC与四种流式调用.md) — `tech/network` · open
- **23日** [sing-box 阶段 0 环境：浅克隆 v1.14.3、ldflags 版本注入、编译标签体系与最小配置跑通](tech/proxy/sing-box/2026-10-23-sing-box阶段0-环境与跑起来-浅克隆v1.14.3编译标签与最小配置.md) — `tech/proxy/sing-box` · resolved
- **23日** [sing-box 阶段 1 启动与配置加载：JSON 两段式解码、box.New 装配顺序、四阶段 Start 与 SIGHUP 热重载](tech/proxy/sing-box/2026-10-23-sing-box阶段1-启动与配置加载-JSON两段式解码与box.New装配顺序-四阶段Start与SIGHUP热重载.md) — `tech/proxy/sing-box` · resolved
- **23日** [sing-box 阶段 10：TUN 与透明代理——system/gvisor/mixed 三栈、auto_route 装的 table 2022 与 9000 段规则、auto_redirect 的 nftables 前提、UoT 的 magic 地址与帧格式、redirect 与 tproxy 各自怎么取回原目标](tech/proxy/sing-box/2026-10-23-sing-box阶段10-TUN与透明代理-三栈对照与auto-route-UoT帧格式-redirect与tproxy的取原目标方式.md) — `tech/proxy/sing-box` · resolved
- **23日** [sing-box 阶段 2 一条连接的生命周期：从 Accept 到双向 relay 的八步链路、连接 ID 日志与规则命中实测](tech/proxy/sing-box/2026-10-23-sing-box阶段2-一条连接的生命周期-从Accept到relay的八步链路与连接ID日志.md) — `tech/proxy/sing-box` · resolved
- **23日** [sing-box 阶段 3 核心抽象：Inbound/Outbound/Router/Rule 四组接口、InboundContext 字段全景与 mihomo Metadata 逐项对照](tech/proxy/sing-box/2026-10-23-sing-box阶段3-核心抽象-Inbound与Outbound与Router与Rule四组接口-InboundContext字段全景与mihomo对照.md) — `tech/proxy/sing-box` · resolved
- **23日** [sing-box 阶段 4 入站：mixed 首字节分派、socks4/socks5 与 HTTP 代理裸报文实测、CONNECT 应答时机差异、sniff 嗅探与入站协议的两层区分](tech/proxy/sing-box/2026-10-23-sing-box阶段4-入站-mixed首字节分派socks4与socks5与HTTP代理裸报文实测-嗅探动作与入站协议的两层区分.md) — `tech/proxy/sing-box` · resolved
- **23日** [sing-box 阶段 5 路由：规则字段分组的与或语义、type logical 的嵌套与 invert、inline/local/remote 三种 rule_set、动作终结性与 final 兜底](tech/proxy/sing-box/2026-10-23-sing-box阶段5-路由-规则字段分组的与或语义-逻辑规则与三种rule_set-动作终结性与final兜底.md) — `tech/proxy/sing-box` · resolved
- **23日** [sing-box 阶段 6 出站与协议：direct 与 block 出站、trojan 全链路——56 字节 key 的握手、UDP 帧格式与 fallback 抗探测](tech/proxy/sing-box/2026-10-23-sing-box阶段6-出站-direct与block与trojan全链路-56字节key握手-UDP帧格式与fallback抗探测.md) — `tech/proxy/sing-box` · resolved
- **23日** [sing-box 阶段 7 DNS：type 化的 servers 与两套规则引擎、缓存键的三要素、fake-ip 的分配与反查还原](tech/proxy/sing-box/2026-10-23-sing-box阶段7-DNS-type化servers与两套规则引擎-缓存键三要素与fake-ip分配反查还原.md) — `tech/proxy/sing-box` · resolved
- **23日** [sing-box 阶段 8 组与订阅：selector 与 urltest 的挑选算法、懒启动测速与 tolerance 滞回、内核里没有「订阅」这件事](tech/proxy/sing-box/2026-10-23-sing-box阶段8-组与订阅-selector与urltest的挑选算法-懒测速与tolerance滞回-内核没有订阅.md) — `tech/proxy/sing-box` · resolved
- **23日** [sing-box 阶段 9 控制面：clashapi 的 REST 与 v2rayapi 的 gRPC 统计、两种鉴权与「clash_mode 只是普通规则」、三条流式通道与 typed-nil 崩溃](tech/proxy/sing-box/2026-10-23-sing-box阶段9-控制面-clashapi的REST与v2rayapi的gRPC统计-鉴权与clash-mode规则化-流式三通道与typed-nil崩溃.md) — `tech/proxy/sing-box` · resolved
- **22日** [Clash 学习实验区：目录约定、100 行教学代理与源码对照路线](tech/proxy/clash/2026-10-22-Clash学习实验区-目录约定与最小教学代理.md) — `tech/proxy/clash` · open
- **22日** [DNS 模块与 fake-ip：四路 resolver 全局注入、中间件链新解、双上游并发实测、fake-ip 池递增回收与反查还原](tech/proxy/clash/2026-10-22-DNS模块与fake-ip-中间件链与双上游并发和fake-ip池反查还原.md) — `tech/proxy/clash` · resolved
- **22日** [H3C 交换机 port link-aggregation group 1 是干什么的：成员口入组、二层与三层聚合的完整配置、静态与 LACP 动态聚合对比](ops/deploy/2026-10-22-H3C-链路聚合-port-link-aggregation-group命令.md) — `ops/deploy` · open
- **22日** [SSH 两级跳板：macOS 上免 sshpass 传密码，以及老设备只提供 ssh-rsa 主机密钥时的连接参数](ops/tools/2026-10-22-SSH两级跳板-macOS-askpass与老设备ssh-rsa.md) — `ops/tools` · resolved
- **22日** [ShellCrash DNS覆写把订阅DNS换成公共DNS，导致节点全部超时——从 dns 段生成机制到修复与验证](tech/proxy/clash/2026-10-22-ShellCrash-DNS覆写覆盖订阅DNS-节点全部超时的排查与修复.md) — `tech/proxy/clash` · resolved
- **22日** [TUN 与 sing_tun：/dev/net/tun 的 IP 包如何变成 Metadata、mips/gvisor/system/mixed 四栈对照、DNS 劫持与 auto-route 和 TPROXY 的关系](tech/proxy/clash/2026-10-22-TUN与sing_tun-IP包到Metadata的三栈对照-gvisor与system实测-auto-route与TPROXY关系.md) — `tech/proxy/clash` · resolved
- **22日** [UDP 全链路：哈希分片队列与目的 NAT 映射、SOCKS5 UDP ASSOCIATE 分帧实测、透明代理 TPROXY 对照](tech/proxy/clash/2026-10-22-UDP全链路-哈希分片队列与NAT映射-SOCKS5-UDP-ASSOCIATE实测与透明代理对照.md) — `tech/proxy/clash` · resolved
- **22日** [mihomo 三个核心接口验证：Metadata 全字段、RuleMatchHelper 的惰性 DNS、ProxyAdapter 的 Unwrap 组解包](tech/proxy/clash/2026-10-22-mihomo三个核心接口读懂-Metadata与Rule和ProxyAdapter及RuleMatchHelper惰性设计.md) — `tech/proxy/clash` · resolved
- **22日** [mihomo 源码环境搭建与第一次跑通：浅克隆固定版本、ldflags 版本注入、最小配置启动](tech/proxy/clash/2026-10-22-mihomo源码环境-浅克隆v1.19.33编译与最小配置启动.md) — `tech/proxy/clash` · resolved
- **22日** [mihomo（Clash.Meta）内核源码导读：从启动、规则匹配到一条连接走完的完整路径](tech/proxy/clash/2026-10-22-mihomo内核源码导读-从启动到一条连接走完.md) — `tech/proxy/clash` · open
- **22日** [一条 TCP 连接在 tunnel 里的生命周期：handleTCPConn 插桩实测，fake-ip 反查与规则匹配的落地顺序](tech/proxy/clash/2026-10-22-一条TCP连接在tunnel里的生命周期-插桩验证handleTCPConn九步.md) — `tech/proxy/clash` · resolved
- **22日** [入站 listener 如何把连接变成 Metadata：mixed 首字节协议探测实测、HTTP/SOCKS 两条入站路径对照](tech/proxy/clash/2026-10-22-入站listener-如何把TCP连接变成Metadata-mixed协议探测与HTTP-SOCKS入站对照.md) — `tech/proxy/clash` · resolved
- **22日** [出站与协议精读：Direct→Trojan→AnyTLS 逐层对照，本机双实例打通 trojan 全链路（服务端/客户端/协议报文结构）](tech/proxy/clash/2026-10-22-出站与协议精读-本机双实例打通trojan全链路-direct与trojan与anytls逐层对照.md) — `tech/proxy/clash` · resolved
- **22日** [控制面 REST API：hub/route 路由全景与认证、PATCH 热改 vs PUT 重载的 force 语义、流式 logs/traffic 实测](tech/proxy/clash/2026-10-22-控制面REST-API-hub-route路由认证-PATCH热改与PUT重载的force语义-流式logs与traffic.md) — `tech/proxy/clash` · resolved
- **22日** [策略组与订阅 provider：版本号缓存 GetProxies、四类组挑选算法逐个实测、provider 热更新与 store-selected 持久化](tech/proxy/clash/2026-10-22-策略组与订阅provider-四类组挑选算法实测与provider热更新-store-selected持久化.md) — `tech/proxy/clash` · resolved
- **22日** [规则引擎从 YAML 字符串到 Rule 对象：ParseRulePayload 拆包、Match 命中实测、no-resolve 拼错静默失效的坑](tech/proxy/clash/2026-10-22-规则引擎从YAML字符串到Rule对象-parse拆包Match命中与no-resolve静默失效的坑.md) — `tech/proxy/clash` · resolved
- **22日** [配置如何变成内核状态：main.go → executor.Parse → ApplyConfig 分发链与 -t 校验定位](tech/proxy/clash/2026-10-22-配置如何变成内核状态-main.go到executor.ApplyConfig的启动链.md) — `tech/proxy/clash` · resolved
- **21日** [Python 起本地 HTTP 服务：http.server 的命令参数、默认行为与限制](ops/tools/2026-10-21-Python-起本地HTTP服务-http.server命令与限制.md) — `ops/tools` · open
- **21日** [用 netns + WireGuard + BIRD 在一台机器上最小化模拟 SD-WAN：netns 拓扑、BGP 过滤器与可复现的收敛现象](tech/network/2026-10-21-netns-WireGuard-BIRD-最小化模拟SD-WAN组网.md) — `tech/network` · resolved
- **20日** [SD-WAN 多站点组网是怎么搭起来的：节点 ASN、物理线路、VNI 隧道、BGP 对等与路由表如何逐层对上（transit 与 branch 节点对照）](tech/network/2026-10-20-SD-WAN-多站点组网-线路-VNI隧道与BGP对等的关系.md) — `tech/network` · resolved
- **20日** [SDN 的 VXLAN Overlay 怎么读：VNI 与 VTEP、远端 ARP 抑制、BGP 下一跳递归、面板字段逐项对照，以及 L2 Overlay 与 L3 Overlay 的区别](tech/network/2026-10-20-SDN-VXLAN-Overlay-面板字段解读.md) — `tech/network` · resolved
- **16日** [mpstat 介绍：逐核心的 CPU 时间去向、十个百分比列怎么读，以及与 top/vmstat/sar/pidstat/iostat 的横向对比](tech/linux/2026-10-16-mpstat-逐核心看CPU时间去向.md) — `tech/linux` · resolved
- **12日** [Linux 新建用户并切换：adduser 与 useradd 的差异、su 与 su - 的区别、加 sudo 权限](tech/linux/2026-10-12-新建用户并切换-su-与-sudo-加权限.md) — `tech/linux` · resolved
- **12日** [Linux 用户怎么看：当前身份、账号列表、谁在线、哪些账号真能登录](tech/linux/2026-10-12-查看-Linux-有哪些用户.md) — `tech/linux` · resolved
- **10日** [华为交换机查看端口流量：实时速率、历史峰值 Peak rate、利用率与采样窗口](ops/deploy/2026-10-10-华为交换机查看端口流量与峰值.md) — `ops/deploy` · open
- **09日** [DDoS 会导致服务器连接数突增吗：按攻击层分三类、syncookies 的抑制作用，以及连接数高企时怎么区分网络攻击与应用侧问题](tech/network/2026-10-09-DDoS-与服务器连接数-哪些攻击会让连接突增.md) — `tech/network` · open
- **08日** [JSON 不能加注释：标准不支持，但有多种变通方案](ops/tools/2026-10-08-JSON-不能加注释-标准不支持与变通方案.md) — `ops/tools` · open
- **08日** [Linux 路由表怎么看：逐字段解读、最长前缀匹配，以及为什么分多个表与策略路由](tech/network/2026-10-08-Linux-路由表-为什么分多个表与策略路由.md) — `tech/network` · open
- **08日** [WireGuard VPN 介绍与配置：内核态实现、Noise 协议与多 peer 组网](tech/network/2026-10-08-WireGuard-VPN-介绍与配置.md) — `tech/network` · open
- **08日** [arp 命令：查看与操作 ARP 缓存，静态绑定与 ip neigh 现代替代](tech/network/2026-10-08-arp-命令-查看与操作ARP缓存.md) — `tech/network` · open
- **08日** [arping 命令介绍：L2 层主机探测、IP 冲突检测与主动 ARP](tech/network/2026-10-08-arping-命令介绍.md) — `tech/network` · open
- **08日** [telnet 命令介绍：远程登录、端口连通性测试与协议调试](tech/network/2026-10-08-telnet-命令介绍.md) — `tech/network` · open
- **08日** [华为接入交换机配置归纳：IRF 堆叠、VPN 实例、BFD MAD 与两种接入场景对比](ops/deploy/2026-10-08-华为接入交换机配置归纳.md) — `ops/deploy` · open
- **07日** [CMAKE_BUILD_TYPE=Release 做什么用：优化等级、NDEBUG 陷阱与三种传参方式](ops/tools/2026-10-07-CMAKE_BUILD_TYPE-Release-做什么用.md) — `ops/tools` · resolved
- **05日** [lsof 怎么用：输出解读、筛选规则、常用场景和实测示例](tech/linux/2026-10-05-lsof-怎么用-常用场景.md) — `tech/linux` · resolved
- **05日** [ss 与 netstat 查看网络连接的区别与选择](tech/network/2026-10-05-ss-与-netstat-查看网络连接的区别与选择.md) — `tech/network` · open
- **01日** [dd 命令做什么用：复制、转换、测试磁盘性能](tech/linux/2026-10-01-dd-命令做什么用.md) — `tech/linux` · resolved
- **01日** [gh auth login 与 GitHub 私库认证：credential helper 让 git clone 不再手贴 token](ops/tools/2026-10-01-gh-auth-与GitHub私库认证.md) — `ops/tools` · open
- **01日** [查看磁盘使用量和可用空间：df、du、inode，以及 ls 数不清的大目录怎么数](tech/linux/2026-10-01-查看磁盘使用量和可用空间.md) — `tech/linux` · resolved

## 2026-09 (18)

- **29日** [DNS 各类记录值有什么用：A / AAAA / CNAME / NS / SOA / MX / SRV / TXT / PTR / CAA / HTTPS 各管什么，以及 DNSSEC 如何防伪造](tech/network/2026-09-29-DNS-记录类型各自有什么用.md) — `tech/network` · open
- **29日** [DNS 记录类型：A 与 AAAA 是什么，为什么两个都要配](tech/network/2026-09-29-DNS-A与AAAA记录详解.md) — `tech/network` · open
- **29日** [Docker 常用指令：镜像、容器、数据卷、网络、清理五条线，外加底层机制、网络全链路与实验测试](ops/tools/2026-09-29-Docker-常用指令速查.md) — `ops/tools` · resolved
- **29日** [HTTP 请求在网线上长什么样：curl 怎么把命令行变成报文](tech/network/2026-09-29-HTTP-报文结构与curl-参数映射.md) — `tech/network` · open
- **29日** [Linux bonding 网卡绑定：七种模式逐个详解、LACP 为什么只有 802.3ad 需要、核心参数、配置与故障排查](tech/network/2026-09-29-Linux-bonding-网卡绑定详解.md) — `tech/network` · open
- **29日** [QoS CAR 流量监管怎么用：cir / cbs / pir / pbs 参数拆解、令牌桶与突发时间计算、双色与三色监管、CAR 与 GTS 的区别](tech/network/2026-09-29-QoS-CAR-流量监管命令详解.md) — `tech/network` · open
- **29日** [curl 常用参数与替代 Postman：一条命令顶掉整个 Postman](tech/network/2026-09-29-curl-常用参数与替代Postman.md) — `tech/network` · open
- **29日** [tc 流量控制详解：TBF / HTB / netem 三类 qdisc，以及按 IP、端口用 flower / u32 / iptables MARK 分流限速](tech/network/2026-09-29-tc-流量控制限速详解.md) — `tech/network` · open
- **26日** [KDE Plasma 桌面怎么设置常亮不息屏（含 Kali）：powerdevil 与 kscreenlocker 配置、改完不生效怎么排查、X11 与 Wayland 差异，以及五种免改设置的临时工具](tech/linux/2026-09-26-KDE-Plasma-设置不息屏不锁屏.md) — `tech/linux` · resolved
- **25日** [推送连续被分类器的临时故障挡住：怎么分清临时故障与内容违规，以及怎么重试](ops/tools/2026-09-25-推送被分类器临时故障挡住.md) — `ops/tools` · resolved
- **25日** [文件名以横杠开头导致 rm 报错：五种写法实测哪些能用、怎么找出全部这类文件、三个真实成因，以及其他命令的同类坑](tech/linux/2026-09-25-文件名以横杠开头导致-rm-报错.md) — `tech/linux` · resolved
- **24日** [BIRD 是什么：控制平面路由守护进程、配置语言与过滤器、birdc、选路算法，以及从静态路由到 BGP 的入门与逐项配置（eBGP/iBGP/路由反射/过滤/社区/上限）和邻居排错](tech/network/2026-09-24-BIRD-是什么-配置语法与-birdc.md) — `tech/network` · open
- **24日** [LiteLLM 是什么：LLM 网关的定位与两种使用形态、Python SDK / OpenAI SDK / curl 三种调用方式、统一请求结构与集中管密钥，以及和相近工具的区别](tech/ai/2026-09-24-LiteLLM-是什么.md) — `tech/ai` · resolved
- **24日** [OpenVPN 报 User authentication failed 是什么意思：怎么区分认证失败与其它 TLS 错误、客户端与服务端日志怎么读、配置与证书怎么核对](tech/network/2026-09-24-openvpn-user-authentication-failed.md) — `tech/network` · open
- **24日** [rc.local 是什么、现在还有没有必要用，以及 After=network.target 为什么仍不等于网络可用](tech/linux/2026-09-24-rc-local-是什么还有没有必要用.md) — `tech/linux` · resolved
- **24日** [学 BIRD 需要哪些前置知识：从 IP 转发到 BGP 的四层自测、学习路径与实验环境搭建](tech/network/2026-09-24-学-BIRD-需要哪些前置知识.md) — `tech/network` · open
- **23日** [iperf3 是什么与怎么用：连接模型、输出每一列怎么读、TCP 与 UDP 怎么选、常用参数、压测踩坑与排错](tech/network/2026-09-23-iperf3-带宽测试工具.md) — `tech/network` · resolved
- **23日** [怎么往这个知识库里记一条问题：先翻旧笔记、同一主题归一篇、标题要写全](misc/2026-09-23-怎么往知识库里记一条问题.md) — `misc` · resolved
