# Clash 专项学习区

这个目录放 Clash / mihomo 内核相关的**学习文档、实验代码和测试脚本**，是一个可以放心折腾的工作区，不是一次性的排错记录。

## 目录约定

```
tech/network/proxy/clash/
├── README.md                本说明（索引会跳过 README.md）
├── YYYY-MM-DD-标题.md        学习笔记（带 frontmatter，会被索引）
├── examples/                可运行的最小示例
│   ├── toy_proxy.py         100 行的教学代理：Listener → Metadata → Rules → Relay
│   └── fakeip_map.py        fake-ip 分配与反查的独立演示
├── lab/                     学习用的最小配置（可提交，不含任何订阅信息）
│   └── config.yaml          mixed 入站 + DIRECT 出站 + fake-ip DNS
└── mihomo/                  内核源码（浅克隆 v1.19.33，.gitignore 已忽略）
```

- **笔记**照知识库通用格式写，`category` 固定为 `tech/network/proxy/clash`，目录和分类必须一致，否则索引会标 ⚠️。
- **代码**不受索引影响（`build_index.py` 只扫 `.md`），随便放 `.py` / `.go` / 抓包文件。
- **README.md 按文件名全局跳过**，所以这里可以写目录说明而不污染索引；更深层目录同理，任何名为 `README.md` 的文件都不会进索引。
- **`mihomo/` 不进 git**：`.gitignore` 里按目录名忽略，克隆、编译、抓包产物都不会出现在 `git status` 里。

## 跑一遍示例

两个示例都只用 Python 标准库，任何有 `python3` 的机器直接能跑：

```bash
# 1. fake-ip 映射演示：不联网，打印分配与反查过程
python3 examples/fakeip_map.py

# 2. 最小代理：本地监听 18080，按规则直连或拒绝
python3 examples/toy_proxy.py
# 另开终端验证（走代理访问 example.com）
curl -x http://127.0.0.1:18080 -I https://example.com
```

`toy_proxy.py` 只实现 HTTP CONNECT 这一条路径，故意砍掉了 TLS、UDP、fake-ip，目的是把「入站 → 规则 → 拨号 → 双向转发」压到一百行以内，对照 mihomo 源码看更容易对上号。

## 源码工作区

源码浅克隆在本目录的 `mihomo/`，固定在 tag `v1.19.33`（与路由器上的 v1.19.17 同代），编译产物放 `/tmp`，不污染仓库：

```bash
cd tech/network/proxy/clash
git clone --depth 1 --branch v1.19.33 https://github.com/MetaCubeX/mihomo mihomo
cd mihomo && go build -o /tmp/mihomo-lab .
/tmp/mihomo-lab -v

# 用最小配置跑起来（另开终端验证）
/tmp/mihomo-lab -d ../lab -f ../lab/config.yaml
curl -x http://127.0.0.1:7890 -I https://example.com
```

为什么浅克隆 + 固定 tag：完整仓库历史体积大，而学习只需要一个版本的完整源码；tag 固定后，笔记里的文件路径和行号不会因为上游改动而失效。需要跟进新版本时另开目录对比，不要直接 `git pull` 覆盖旧版本。

## 学习路线

**准备**

1. [Clash 学习实验区：目录约定与最小教学代理](2026-10-22-Clash学习实验区-目录约定与最小教学代理.md) —— 先看这一篇，知道每个文件干什么
2. [mihomo 内核源码导读：从启动、规则匹配到一条连接走完](2026-10-22-mihomo内核源码导读-从启动到一条连接走完.md) —— 建立整体模型
3. `examples/toy_proxy.py` —— 用 100 行对照模型跑一遍，再回去看源码

**分阶段精读**（每阶段一篇笔记，讲完打勾）

- [x] 阶段 0 环境：[克隆、编译、最小配置跑通](2026-10-22-mihomo源码环境-浅克隆v1.19.33编译与最小配置启动.md)
- [x] 阶段 1 启动与配置加载：[配置如何变成内核状态](2026-10-22-配置如何变成内核状态-main.go到executor.ApplyConfig的启动链.md)——`main.go` → `config` → `hub/executor`
- [x] 阶段 2 tunnel 主循环：[一条 TCP 连接在 tunnel 里的生命周期](2026-10-22-一条TCP连接在tunnel里的生命周期-插桩验证handleTCPConn九步.md)（插桩实测九步）
- [x] 阶段 3 核心抽象：[mihomo 三个核心接口验证](2026-10-22-mihomo三个核心接口读懂-Metadata与Rule和ProxyAdapter及RuleMatchHelper惰性设计.md)（Metadata 全字段 + helper 惰性 DNS + Unwrap 组解包）
- [x] 阶段 4 入站：[入站 listener 如何把连接变成 Metadata](2026-10-22-入站listener-如何把TCP连接变成Metadata-mixed协议探测与HTTP-SOCKS入站对照.md)（mixed 首字节探测 + HTTP/SOCKS 对照）
- [x] 阶段 5 规则引擎：[规则引擎从 YAML 字符串到 Rule 对象](2026-10-22-规则引擎从YAML字符串到Rule对象-parse拆包Match命中与no-resolve静默失效的坑.md)（拆包 + 匹配 + no-resolve 静默失效的坑）
- [x] 阶段 6 出站与协议：[出站与协议精读](2026-10-22-出站与协议精读-本机双实例打通trojan全链路-direct与trojan与anytls逐层对照.md)（Direct→Trojan→AnyTLS 对照 + 本机双实例全链路实验）
- [x] 阶段 7 DNS 与 fake-ip：[DNS 模块与 fake-ip](2026-10-22-DNS模块与fake-ip-中间件链与双上游并发和fake-ip池反查还原.md)（四路 resolver 注入 + 中间件链 + 双上游并发与 fake-ip 池反查实测）
- [x] 阶段 8 策略组与订阅：[策略组与订阅 provider](2026-10-22-策略组与订阅provider-四类组挑选算法实测与provider热更新-store-selected持久化.md)（四类组挑选算法实测 + fallback 切换延迟根因 + provider 热更新/store-selected）
- [x] 阶段 9 控制面：[控制面 REST API](2026-10-22-控制面REST-API-hub-route路由认证-PATCH热改与PUT重载的force语义-流式logs与traffic.md)（路由认证全景 + PATCH/PUT force 语义实测 + 流式 logs/traffic）
- [x] 阶段 10（可选）UDP 与透明代理：[UDP 全链路](2026-10-22-UDP全链路-哈希分片队列与NAT映射-SOCKS5-UDP-ASSOCIATE实测与透明代理对照.md)（哈希分片队列 + 目的 NAT + SOCKS5 UDP ASSOCIATE 实测 + TPROXY 读码对照）→ [TUN 与 sing_tun](2026-10-22-TUN与sing_tun-IP包到Metadata的三栈对照-gvisor与system实测-auto-route与TPROXY关系.md)（gvisor/system 双栈实测 + DNS 劫持 + auto-route/auto-redirect）

**真实案例**

[ShellCrash DNS 覆写导致节点全部超时](2026-10-22-ShellCrash-DNS覆写覆盖订阅DNS-节点全部超时的排查与修复.md) —— 看一个字段错位如何让整条链路失效

后续计划（想到就补）：抓包对照（Wireshark 看 TLS ClientHello）、最小 anytls/trojan 客户端实现、fake-ip 与 DNS 缓存的边界实验。
