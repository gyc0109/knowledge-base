# sing-box 专项学习区

这个目录放 sing-box 相关的**学习文档、实验配置和示例代码**，和同级的 [`clash/`](../clash/README.md) 一样是能放心折腾的工作区，而不是一次性的排错记录。

## 目录约定

```
tech/proxy/sing-box/
├── README.md                本说明（索引会跳过 README.md）
├── YYYY-MM-DD-标题.md        学习笔记（带 frontmatter，会被索引）
├── examples/                可运行的最小示例
├── lab/                     学习用的最小配置（可提交，不含任何订阅信息）
│   └── config.json          sing-box 的配置是一份 JSON
└── sing-box/                内核源码（浅克隆固定 tag，.gitignore 已忽略）
```

- **笔记**照知识库通用格式写，`category` 固定为 `tech/proxy/sing-box`，目录和分类必须一致，否则索引会标 ⚠️。
- **代码**不受索引影响（`build_index.py` 只扫 `.md`）。
- **`sing-box/` 源码副本不进 git**：`.gitignore` 里按目录名忽略，克隆、编译、抓包产物都不会出现在 `git status` 里。
- 目录结构是给「要开始读源码」准备的；`examples/`、`lab/` 等到有内容再加，空的分类目录不会出现在索引里。

## 它和 Clash 的关系：同一件事的两种描述

两者都是**代理内核**，骨架一致——入站收连接、构造元数据、按规则选出口、出站拨号、双向转发。差别主要在配置语言和模型组织：

| | Clash / mihomo | sing-box |
| --- | --- | --- |
| 配置格式 | YAML（`proxies` / `proxy-groups` / `rules`） | JSON（`inbounds` / `outbounds` / `route` / `dns`） |
| 入站 | `listeners`（mixed / socks / http / tproxy / tun） | `inbounds` 数组，每个带 `type`、`tag` |
| 分流 | `rules` 从上到下第一条命中 | `route.rules` + `route.final`，规则可嵌套逻辑 |
| 出站 | `proxies` + `proxy-groups` 两层 | `outbounds`，组也是一类 outbound（`selector` / `urltest`） |
| DNS | 独立 `dns` 段，fake-ip 池 | 独立 `dns` 段，`dns.servers` + `dns.rules` |

两边的概念能一一对上，读懂其中一个，另一个只是换个字段名——这也是把两者放在 `tech/proxy/` 下并列、而不是混在一个目录里的原因：配置格式和排错入口不同，放在一起标签会打架。

上层仍然分三层，排错前先定位：**内核**（sing-box 本体）、**壳 / 面板**（下载内核、生成配置、管订阅）、**订阅**（服务商下发的节点或整份配置）。壳生成的配置错了，换内核没用。

## 学习路线

和 [`clash/README.md`](../clash/README.md) 的阶段划分对齐，方便同一套问题在两边对照：

**准备**

- [x] 固定版本、浅克隆源码、编译，用最小配置跑起来 —— [阶段 0 环境](2026-10-23-sing-box阶段0-环境与跑起来-浅克隆v1.14.3编译标签与最小配置.md)
- [x] 读懂一份最小配置的每个字段（`inbounds` 一条 + `outbounds` 一条 + `route.final`）—— 同上，第六节

**分阶段精读**

- [x] 启动与配置加载：[JSON 两段式解码、box.New 装配顺序、四阶段 Start 与 SIGHUP 热重载](2026-10-23-sing-box阶段1-启动与配置加载-JSON两段式解码与box.New装配顺序-四阶段Start与SIGHUP热重载.md)
- [x] 一条连接的生命周期：[从 Accept 到 relay 的八步链路、连接 ID 日志与规则命中实测](2026-10-23-sing-box阶段2-一条连接的生命周期-从Accept到relay的八步链路与连接ID日志.md)
- [x] 核心抽象：[Inbound/Outbound/Router/Rule 四组接口、InboundContext 字段全景与 mihomo 对照](2026-10-23-sing-box阶段3-核心抽象-Inbound与Outbound与Router与Rule四组接口-InboundContext字段全景与mihomo对照.md)
- [x] 入站：[mixed 的首字节分派、socks4/4a/5 与 HTTP 代理四种形态、CONNECT 应答时机、sniff 与入站协议的两层区分](2026-10-23-sing-box阶段4-入站-mixed首字节分派socks4与socks5与HTTP代理裸报文实测-嗅探动作与入站协议的两层区分.md)
- [x] 路由：[组内或/组间与的字段语义、type logical 与 invert、inline/local/remote 三种 rule_set、动作终结性与 final 兜底](2026-10-23-sing-box阶段5-路由-规则字段分组的与或语义-逻辑规则与三种rule_set-动作终结性与final兜底.md)
- [x] 出站与协议：[direct 的并行拨号与回环拦截、block 出站与 reject 动作的分工、trojan 的 56 字节 key 与 UDP 帧格式、fallback 回放与 mux 双端开关](2026-10-23-sing-box阶段6-出站-direct与block与trojan全链路-56字节key握手-UDP帧格式与fallback抗探测.md)
- [x] DNS：[type 化的 servers 与 TransportManager 三条硬校验、hijack-dns 这个连接层与 DNS 层的接缝、legacy 与 walk 两套规则引擎、缓存键四要素、fake-ip 顺序分配与 prepareMatchMetadata 反查还原](2026-10-23-sing-box阶段7-DNS-type化servers与两套规则引擎-缓存键三要素与fake-ip分配反查还原.md)
- [x] 组与订阅：[组就是出站、selector 的缓存优先与切换三副作用、urltest 有连接才起 ticker 的懒测速、tolerance 滞回、RealTag 扁平化、内核里没有 provider 订阅](2026-10-23-sing-box阶段8-组与订阅-selector与urltest的挑选算法-懒测速与tolerance滞回-内核没有订阅.md)
- [x] 控制面：[clashapi 的 REST 与 v2rayapi 的 gRPC 统计、Bearer 与 WebSocket token 两种鉴权、`/configs` 只改 mode 且 PUT 是空操作、clash_mode 只是普通规则而非内置模式、connections 的 chains 反向、三条 1 秒流式通道、v2ray 计数器懒创建与 reset、服务名改写、typed-nil 崩溃、services/api 的 daemon 通道](2026-10-23-sing-box阶段9-控制面-clashapi的REST与v2rayapi的gRPC统计-鉴权与clash-mode规则化-流式三通道与typed-nil崩溃.md)
- [x] TUN 与透明代理：[tun inbound 的字段与三段启动、system/gvisor/mixed 三栈分工、auto_route 的 table 2022 与 9000 段规则、auto_detect_interface 与 default_mark 的回环边界、auto_redirect 的 nftables 前提、redirect 与 tproxy 取原目标的两条路、UoT 的 magic 地址与帧格式](2026-10-23-sing-box阶段10-TUN与透明代理-三栈对照与auto-route-UoT帧格式-redirect与tproxy的取原目标方式.md)

每阶段一篇笔记进本目录，写完在 `## 自测题` 里留 5 道题，路线这里打勾。

## 和 Clash 笔记的对照

读 sing-box 时遇到「这个字段在 mihomo 里对应什么」，先翻 Clash 那边的对应阶段笔记——`clash/README.md` 的学习路线就是索引。两边的结论都成立的部分写进各自笔记，只在一侧成立的差异单独列出来，别混写。
