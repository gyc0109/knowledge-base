---
title: LibreNMS 是什么：SNMP 自动发现、RRD 存储与告警的网络监控系统
date: 2026-11-13
category: ops/deploy
tags: [LibreNMS, SNMP, 网络监控, 运维, RRD, 告警, Observium, Zabbix, Prometheus]
status: open
---

## 问题

LibreNMS 是什么？它能监控什么、怎么采集数据、和 Zabbix / Prometheus 有什么区别？什么场景适合用它？

## 结论

**LibreNMS 是一套开源的网络监控系统**：以 SNMP 为主要采集方式，自动发现网络设备，把接口流量、设备健康、传感器等指标存进 RRD 文件，并提供 Web 面板、告警和 API。2013 年从 Observium 分叉而来，GPLv3 许可。

技术栈一句话：**PHP + MariaDB + SNMP + RRDtool + Nginx/Apache**。

| 维度 | 说明 |
|---|---|
| 定位 | 网络设备监控（交换机、路由器、防火墙、AP、UPS、打印机、服务器） |
| 采集 | SNMP v1/v2c/v3 为主，可选 Unix agent 补充主机指标 |
| 时序存储 | RRDtool 文件（默认在 `/opt/librenms/rrd`） |
| 元数据/配置 | MariaDB / MySQL |
| 自动发现 | CDP、FDP、LLDP、OSPF、BGP、SNMP、ARP |
| 默认节奏 | 轮询 5 分钟一次，发现 6 小时一次 |
| 扩展能力 | 告警、API、端口流量计费、分布式轮询、配置备份集成（Oxidized/RANCID） |
| 许可 | GPLv3（含第三方组件例外） |

**强项是「多厂商网络设备统一看板」**：装上就能自动发现邻居、拉接口流量和错包、按阈值告警。**弱项是应用指标和云原生环境**——那类需求 Prometheus 更合适。

## 详细分析

### 一、它解决什么问题

一排交换机、路由器、防火墙来自不同厂商，各自有 Web 界面和 CLI。想知道「哪个端口快满了、哪台设备风扇坏了、哪个电源模块掉线了」，逐个登录不现实。

LibreNMS 把这些统一成一套模型：

- **设备**：主机名、型号、OS、可用性（ICMP/SNMP）；
- **端口**：up/down、速率、入/出流量、错包、丢弃、光功率（支持的设备）；
- **传感器**：温度、风扇、电源、电压、电流；
- **系统资源**：CPU、内存、磁盘（SNMP 或 agent）；
- **邻居关系**：通过 LLDP/CDP/OSPF/BGP 自动画出拓扑；
- **告警**：阈值规则命中后，经邮件、Slack、Webhook 等发出。

适合的场景：企业/IDC 网络、多台交换机与 AP 的家庭实验室、需要长期看接口利用率而不是临时抓一次流量。

### 二、架构与数据流

```text
             SNMP GET / WALK（5 分钟）
┌─────────┐  ───────────────────────▶  ┌──────────────┐
│ Poller  │                              │ 网络设备      │
│ (PHP)   │  ◀───────────────────────  │ 交换机/路由/… │
└────┬────┘       指标、状态              └──────────────┘
     │
     ├──▶ RRD 文件（/opt/librenms/rrd/<设备>/…）   时序指标
     ├──▶ MariaDB / MySQL                        设备、端口、告警、用户等元数据
     └──▶ 告警规则评估 ──▶ Transport（邮件/Slack/Webhook）

Discovery（6 小时）──▶ 发现端口、传感器、邻居、模块
Web UI（PHP-FPM + Nginx）──▶ 图表、拓扑、告警面板、API
```

几个关键组件：

- **Poller**：按周期对每台设备执行 SNMP 查询，把结果写入 RRD 和数据库。设备多时用 `poller-wrapper.py` 并发，或交给 Dispatcher 服务统一调度。
- **Discovery**：扫描设备的能力集，发现新端口、新传感器、邻居和硬件模块；新设备加入后也会先跑一次。
- **RRDtool**：每个指标一个 `.rrd` 文件，固定步长（默认 300 秒），天然适合「长期、低分辨率」的网络流量曲线。设备多、IO 高时建议加 RRDCached。
- **MariaDB**：存设备清单、端口索引、告警规则与历史、用户与权限；**不存高频指标**。
- **Dispatcher**（可选）：`librenms-service.py`，用 systemd 服务替代 cron，内部调度 discovery、polling、告警、计费等任务。
- **分布式轮询**：多台 poller + Redis 分担采集，适合设备数量大或被监控网络分散的场景。

### 三、安装形态与最低要求

官方文档的当前要求（版本会变，装前以文档为准）：

| 组件 | 要求 |
|---|---|
| 操作系统 | Debian 12/13、Ubuntu 24.04/26.04、RHEL 系 8/9/10 |
| PHP | 最低 8.4，推荐 8.5，PHP-FPM |
| 数据库 | MariaDB（MySQL 兼容） |
| Web 服务器 | 推荐 Nginx，也支持 Apache |
| 采集依赖 | SNMP 工具、`snmpd`、`rrdtool`、`fping` |
| 目录 | 程序默认 `/opt/librenms`，RRD 在 `/opt/librenms/rrd` |

两种常见安装方式：

1. **手动安装**：拉取 release 包到 `/opt/librenms`，配置数据库和 Web 服务器，安装 `dist/librenms.cron` 或 `librenms-scheduler.timer`，然后用 `./validate.php` 自检。
2. **Docker**：官方镜像 `librenms/librenms`（Alpine + Nginx），文档提供 compose 示例，Web 端口映射到宿主的 8000。数据库用 MariaDB/MySQL 容器，按示例设置 `MARIADB_PASSWORD` 等变量。

**不要同时启用 cron 和 Dispatcher**——两套调度会重复轮询同一批设备，指标和负载都会翻倍。

### 四、默认轮询与发现节奏

Dispatcher 的默认值：

| 任务 | 默认频率 |
|---|---|
| Poller（采集指标） | 300 秒（5 分钟） |
| Discovery（发现模块/端口/邻居） | 21,600 秒（6 小时） |
| 告警评估 | 跟随轮询周期 |

这意味着：

- 端口流量图的最小粒度是 5 分钟；想做 1 分钟轮询可以调，但 SNMP 请求量和 RRD 写入量会成倍上升。
- 设备宕机到告警触发，通常有几分钟延迟；对秒级故障不敏感。
- 新加设备后别急着看图表，至少等一个轮询周期。

### 五、告警模型：规则、操作、传输、模板

LibreNMS 的告警由四部分组成：

| 部分 | 作用 |
|---|---|
| **Rule** | 触发条件，如「端口流量 > 80% 持续 10 分钟」 |
| **Operation** | 谁接收、什么时间发、重复间隔 |
| **Transport** | 投递方式：邮件、Slack、Telegram、Webhook、PagerDuty 等 |
| **Template** | 消息模板（可选，但建议配） |

流程是：规则命中 → 产生告警 → 操作决定接收人和时机 → 传输发送 → 模板渲染内容。

注意：**只有规则、没有绑定操作时，告警仍会产生，但不会通知任何人**。这是新装环境里「面板上有告警、但没人收到消息」的常见原因。

### 六、和 Zabbix、Prometheus、Observium 的对比

| 维度 | LibreNMS | Zabbix | Prometheus |
|---|---|---|---|
| 定位 | 网络设备监控 | 通用 IT 监控 | 云原生/应用指标 |
| 采集方式 | SNMP 为主 + 可选 agent | agent + SNMP + IPMI 等 | exporter 拉取（pull） |
| 时序存储 | RRD 文件 | 关系库/TSDB | 本地 TSDB |
| 自动发现 | 网络邻接协议（LLDP/CDP/OSPF/BGP）强 | 网络发现 + 低级别自动发现 | 服务发现（K8s 等） |
| 上手成本 | 装好即有网络面板 | 配置项多，需要规划模板 | 需自建 exporter、Alertmanager |
| 适合 | 交换机/路由器/防火墙 | 服务器与网络混合、需要复杂触发器 | 容器、微服务、动态环境 |
| 告警 | 内置规则 + 多 Transport | 触发器 + 动作 | Prometheus 规则 + Alertmanager |

和 **Observium** 的关系：LibreNMS 是 2013 年从 Observium 分叉出来的社区版本，两者界面和思路相近；Observium 另有商业订阅版。选型时不必把两者当完全不同的东西，看社区活跃度和功能覆盖即可。

### 七、适合与不适合

**适合：**

- 多厂商交换机、路由器、防火墙的统一监控；
- 长期看接口流量、错包、光功率、设备温度/电源；
- 需要自动发现网络邻居、生成拓扑；
- 家庭实验室里有多台企业级交换机、AP、UPS；
- 需要 API 把设备状态接进自己的面板或自动化。

**不适合：**

- 纯应用性能监控（APM）、链路追踪——用 Prometheus + Grafana / OpenTelemetry；
- 指标要求秒级、超高基数（每请求维度）——RRD + 5 分钟粒度不匹配；
- 完全动态的容器环境——服务发现和生命周期管理不是它的强项；
- 只想临时看一次端口流量——直接登交换机或用 `snmpwalk` 更快。

### 八、最小上手路径

```text
1. 按官方文档装好（手动或 Docker compose），跑 ./validate.php 确认全绿
2. 设备开启 SNMP（v2c 社区串或 v3 用户），放行 poller 的访问
3. Web 面板 Add Device 填 IP + SNMP 版本/凭据
4. 等一个轮询周期（5 分钟），看 Ports / Health / Graphs
5. 配告警：先建 Operation，再建 Rule 并绑定，最后配 Transport 和 Template
6. 需要规模时再加 Dispatcher、RRDCached、分布式 poller
```

如果只是想临时看交换机端口流量和峰值，见 [华为交换机查看端口流量与峰值](2026-10-10-华为交换机查看端口流量与峰值.md)；LibreNMS 的价值是把这类检查变成长期、集中、可告警的。

## 参考资料

- [LibreNMS 官网（功能与设备支持）](https://www.librenms.org/)
- [安装文档（系统、PHP、数据库、RRDtool 要求）](https://docs.librenms.org/Installation/Install-LibreNMS/)
- [Docker 安装与 compose 示例](https://docs.librenms.org/Installation/Docker/)
- [Dispatcher 服务（默认轮询 300 秒、发现 21600 秒）](https://docs.librenms.org/Extensions/Dispatcher-Service/)
- [告警模型：Rule / Operation / Transport / Template](https://docs.librenms.org/Alerting/)
- [性能调优（RRDCached、poller 线程、数据库）](https://docs.librenms.org/Support/Performance/)
- [GitHub 仓库（GPLv3）](https://github.com/librenms/librenms)

## 一句话总结

LibreNMS 是「SNMP 优先、RRD 存储、自动发现网络设备」的开源监控系统：管交换机、路由器、UPS 这类设备很顺手，管应用指标和云原生环境就该换 Prometheus。
