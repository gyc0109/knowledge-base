# 首页

> 由 `python3 scripts/build_index.py` 自动生成，最后更新 2026-09-30，共 18 篇。**不要手工编辑本文件。**

## 待解决：10 篇

_没搞清楚的都挂在这，相当于一份自动维护的待办。_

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

- **2026-09-29** [DNS 各类记录值有什么用：A / AAAA / CNAME / NS / SOA / MX / SRV / TXT / PTR / CAA / HTTPS 各管什么，以及 DNSSEC 如何防伪造](tech/network/2026-09-29-DNS-记录类型各自有什么用.md) — `tech/network` · `DNS` `域名解析` `MX` `TXT` `NS` `SOA` `SRV` `PTR` `CAA` `DKIM` `SPF` `DMARC` `SVCB` `DNSSEC` `邮件`
- **2026-09-29** [DNS 记录类型：A 与 AAAA 是什么，为什么两个都要配](tech/network/2026-09-29-DNS-A与AAAA记录详解.md) — `tech/network` · `DNS` `域名解析` `A记录` `AAAA` `IPv6` `Happy-Eyeballs` `dig`
- **2026-09-29** [Docker 常用指令：镜像、容器、数据卷、网络、清理五条线，外加镜像导入导出与底层机制](ops/tools/2026-09-29-Docker-常用指令速查.md) — `ops/tools` · `docker` `容器` `命令速查` `运维`
- **2026-09-29** [HTTP 请求在网线上长什么样：curl 怎么把命令行变成报文](tech/network/2026-09-29-HTTP-报文结构与curl-参数映射.md) — `tech/network` · `HTTP` `curl` `报文` `请求行` `Content-Length` `HTTP2` `HPACK` `ALPN` `TCP` `排错`
- **2026-09-29** [Linux bonding 网卡绑定：七种模式逐个详解、LACP 为什么只有 802.3ad 需要、核心参数、配置与故障排查](tech/network/2026-09-29-Linux-bonding-网卡绑定详解.md) — `tech/network` · `bonding` `网卡绑定` `LACP` `802.3ad` `active-backup` `balance-rr` `balance-alb` `Linux` `高可用`
- **2026-09-29** [QoS CAR 流量监管怎么用：cir / cbs / pir / pbs 参数拆解、令牌桶与突发时间计算、双色与三色监管、CAR 与 GTS 的区别](tech/network/2026-09-29-QoS-CAR-流量监管命令详解.md) — `tech/network` · `QoS` `CAR` `流量监管` `令牌桶` `华为` `H3C`
- **2026-09-29** [curl 常用参数与替代 Postman：一条命令顶掉整个 Postman](tech/network/2026-09-29-curl-常用参数与替代Postman.md) — `tech/network` · `curl` `HTTP` `Postman` `命令行` `API调试` `排错` `脚本`
- **2026-09-29** [tc 流量控制详解：TBF / HTB / netem 三类 qdisc，以及按 IP、端口用 flower / u32 / iptables MARK 分流限速](tech/network/2026-09-29-tc-流量控制限速详解.md) — `tech/network` · `tc` `流量控制` `限速` `TBF` `HTB` `netem` `iptables` `分流` `flower` `u32` `fw` `Linux` `QoS`
- **2026-09-26** [KDE Plasma 桌面怎么设置常亮不息屏（含 Kali）：powerdevil 与 kscreenlocker 配置、改完不生效怎么排查、X11 与 Wayland 差异，以及五种免改设置的临时工具](tech/linux/2026-09-26-KDE-Plasma-设置不息屏不锁屏.md) — `tech/linux` · `kde` `plasma` `kali` `息屏` `黑屏` `屏保` `锁屏` `powerdevil` `kscreenlocker` `排错`
- **2026-09-25** [推送连续被分类器的临时故障挡住：怎么分清临时故障与内容违规，以及怎么重试](ops/tools/2026-09-25-推送被分类器临时故障挡住.md) — `ops/tools` · `内容审核` `分类器` `推送` `git` `排错`

## 分类

| 大类 | 篇数 | 子类 |
| --- | --- | --- |
| **tech** | 15 | tech/ai (1)、tech/linux (3)、tech/network (11) |
| **ops** | 2 | ops/tools (2) |
| **misc** | 1 | —（单级） |

## 标签

`排错`(6) `BGP`(2) `BIRD`(2) `DNS`(2) `HTTP`(2) `Linux`(2) `QoS`(2) `curl`(2) `命令行`(2) `域名解析`(2) `802.3ad`(1) `AAAA`(1) `AI基础设施`(1) `ALPN`(1) `API调试`(1) `A记录`(1) `CAA`(1) `CAR`(1) `Content-Length`(1) `DKIM`(1) `DMARC`(1) `DNSSEC`(1) `H3C`(1) `HPACK`(1) `HTB`(1) `HTTP2`(1) `Happy-Eyeballs`(1) `IPv6`(1) `LACP`(1) `LLM网关`(1) `LiteLLM`(1) `MX`(1) `NS`(1) `OSPF`(1) `OpenAI兼容`(1) `PTR`(1) `Postman`(1) `SOA`(1) `SPF`(1) `SRV`(1) `SVCB`(1) `TBF`(1) `TCP`(1) `TLS`(1) `TXT`(1) `active-backup`(1) `balance-alb`(1) `balance-rr`(1) `birdc`(1) `bonding`(1) `dig`(1) `docker`(1) `flower`(1) `fw`(1) `git`(1) `iperf3`(1) `iptables`(1) `kali`(1) `kde`(1) `kscreenlocker`(1) `linux`(1) `netem`(1) `openvpn`(1) `plasma`(1) `powerdevil`(1) `rc-local`(1) `rm`(1) `shell`(1) `systemd`(1) `tc`(1) `tcp`(1) `u32`(1) `udp`(1) `令牌桶`(1) `使用说明`(1) `元`(1) `内容审核`(1) `分流`(1) `分类器`(1) `初始化`(1) `华为`(1) `压测`(1) `命令速查`(1) `学习路径`(1) `容器`(1) `屏保`(1) `带宽测试`(1) `开机自启`(1) `性能`(1) `息屏`(1) `报文`(1) `推送`(1) `文件名`(1) `模型路由`(1) `流量控制`(1) `流量监管`(1) `网卡绑定`(1) `网络`(1) `网络排错`(1) `脚本`(1) `认证`(1) `请求行`(1) `路由协议`(1) `路由守护进程`(1) `路由过滤`(1) `过滤器`(1) `运维`(1) `邮件`(1) `锁屏`(1) `限速`(1) `陷阱`(1) `高可用`(1) `黑屏`(1)
