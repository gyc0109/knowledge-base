# 分类

> 由 `python3 scripts/build_index.py` 自动生成，最后更新 2026-09-30，共 18 篇。**不要手工编辑本文件。**

## tech (15)

### tech/network (11)

| 日期 | 标题 | 状态 | 标签 |
| --- | --- | --- | --- |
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

### tech/linux (3)

| 日期 | 标题 | 状态 | 标签 |
| --- | --- | --- | --- |
| 2026-09-26 | [KDE Plasma 桌面怎么设置常亮不息屏（含 Kali）：powerdevil 与 kscreenlocker 配置、改完不生效怎么排查、X11 与 Wayland 差异，以及五种免改设置的临时工具](tech/linux/2026-09-26-KDE-Plasma-设置不息屏不锁屏.md) | resolved | kde plasma kali 息屏 黑屏 屏保 锁屏 powerdevil kscreenlocker 排错 |
| 2026-09-25 | [文件名以横杠开头导致 rm 报错：五种写法实测哪些能用、怎么找出全部这类文件、三个真实成因，以及其他命令的同类坑](tech/linux/2026-09-25-文件名以横杠开头导致-rm-报错.md) | resolved | shell rm 命令行 排错 文件名 陷阱 |
| 2026-09-24 | [rc.local 是什么、现在还有没有必要用，以及 After=network.target 为什么仍不等于网络可用](tech/linux/2026-09-24-rc-local-是什么还有没有必要用.md) | resolved | rc-local systemd 开机自启 初始化 linux 排错 |

### tech/ai (1)

| 日期 | 标题 | 状态 | 标签 |
| --- | --- | --- | --- |
| 2026-09-24 | [LiteLLM 是什么：LLM 网关的定位与两种使用形态、Python SDK / OpenAI SDK / curl 三种调用方式、统一请求结构与集中管密钥，以及和相近工具的区别](tech/ai/2026-09-24-LiteLLM-是什么.md) | resolved | LiteLLM LLM网关 模型路由 OpenAI兼容 AI基础设施 |

## ops (2)

### ops/tools (2)

| 日期 | 标题 | 状态 | 标签 |
| --- | --- | --- | --- |
| 2026-09-29 | [Docker 常用指令：镜像、容器、数据卷、网络、清理五条线，外加镜像导入导出与底层机制](ops/tools/2026-09-29-Docker-常用指令速查.md) | resolved | docker 容器 命令速查 运维 |
| 2026-09-25 | [推送连续被分类器的临时故障挡住：怎么分清临时故障与内容违规，以及怎么重试](ops/tools/2026-09-25-推送被分类器临时故障挡住.md) | resolved | 内容审核 分类器 推送 git 排错 |

## misc (1)

| 日期 | 标题 | 状态 | 标签 |
| --- | --- | --- | --- |
| 2026-09-23 | [怎么往这个知识库里记一条问题：先翻旧笔记、同一主题归一篇、标题要写全](misc/2026-09-23-怎么往知识库里记一条问题.md) | resolved | 元 使用说明 |
