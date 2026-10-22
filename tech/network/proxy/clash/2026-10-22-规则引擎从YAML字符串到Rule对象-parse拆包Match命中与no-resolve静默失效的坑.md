---
title: 规则引擎从 YAML 字符串到 Rule 对象：ParseRulePayload 拆包、Match 命中实测、no-resolve 拼错静默失效的坑
date: 2026-10-22
category: tech/network/proxy/clash
tags: [mihomo, 源码阅读, 规则, no-resolve, Go]
status: resolved
---

## 问题

阶段 2 里 `match()` 就是一个 for 循环调 `rule.Match(metadata, helper)`——但 YAML 里一行 `- DOMAIN,example.com,REJECT` 变成 Rule 对象、以及匹配时的先后关系、`no-resolve`/`src` 这些参数怎么消费，都还得看 `rules/`：

1. 一条规则字符串怎么被拆成 tp / payload / target / params？payload 里含逗号的 AND(...)、DOMAIN-REGEX 怎么不被切碎？
2. 各类规则的 `Match` 分别比什么？什么时候动用阶段 3 的 `helper.ResolveIP`？
3. 参数写错（比如 `noresolve`）会怎样——校验拦截还是静默吞掉？

## 结论

**两步编译 + 一次线性扫描**：

- **拆包**：`RC.ParseRulePayload(line, true)` 把一行字符串切成 4 段。逗号不是全切，`AND/OR/NOT/SUB-RULE/DOMAIN-REGEX/PROCESS-*-REGEX` 这 7 类走「target 必在末尾」的特殊拆法（payload = 中段 join），其余类型严格 `tp,payload,target,params`；
- **构造**：`R.ParseRule` 一个 switch 把 35 种类型分发给各自的构造器（`RC.NewDomain` … `logic.NewAND`，后者内部再递归 ParseRule），构造失败的错误在 config 层被包上 `rules[i]` 前缀（阶段 1 的 `config.go:1118` 即此处）；
- **匹配**：tunnel 的 `match()` 线性扫描，**首条命中即走**；匹配函数本体都很短——`Domain` 就一行 `RuleHost() == domain`，`DomainSuffix` 是 `HasSuffix("."+suffix) || domain == suffix`，`IPCIDR` 在 contains 前调 `helper.ResolveIP()`（除非 `no-resolve`）；
- **实测坑**：`ParseParams` 用 `slices.Contains(params, "no-resolve")` 白名单读参数，**未知参数静默忽略**——`no-resolve` 拼成 `noresolve` 时 `-t` 直接通过（exit 0），语义悄然丢失。

## 详细分析

### 一、拆包：为什么只有 7 类特殊拆法

`rules/common/base.go · ParseRulePayload`：

```text
一般:  tp, payload, target, params3, params4…
特殊:  MATCH                 只有 target（没 payload 没 params）
       NOT/OR/AND/SUB-RULE   payload 含逗号且无 params → target 取 item[len-1]
       DOMAIN-REGEX / PROCESS-NAME-REGEX / PROCESS-PATH-REGEX
                             payload 含逗号（正则里可以有 ,）→ 同上特殊拆
```

`AND,((DOMAIN,baidu.com),(NETWORK,UDP)),DIRECT` 的粒子性很关键：`parsePayload` 在构造时把 `(…)` 段再交给 `payloadToRule → common.ParseRulePayload(subPayload, false)` **递归 ParseRule**（`rules/logic/logic.go:82`），provider 就这样支持任意深层的逻辑嵌套，拆包函数不需要理解括号语义。

**校验兜底来自拆包函数的上游两处**：

- `config.go:1104-1114`（阶段 1 讲过了）：target 必须是 proxies/sub-rules 里能对上号的对象；
- `rules/parser.go:13`：`tp != "MATCH" && payload == ""` → `missing subsequent parameters`。

### 二、构造：switch 一个 35 case 的“注册表”

`rules/parser.go · ParseRule`（出站目标是否 REJECT/DIRECT 这种存在性校验不在此处，见 config.go:1108）:

```text
DOMAIN / DOMAIN-SUFFIX / DOMAIN-KEYWORD / DOMAIN-WILDCARD / DOMAIN-REGEX
  → common.NewDomain/Suffix/Keyword/Wildcard/Regex      # 字符串匹配，最便宜
GEOSITE / GEOIP / IP-ASN ...
  → RC.NewGEOSITE / NewGEOIP / NewIPASN                # 依赖 geodata 数据库
IP-CIDR / SRC-IP-CIDR / IP-SUFFIX ...
  → RC.NewIPCIDR(...)                                  # netip.Prefix.Contains
SRC-PORT/DST-PORT/IN-PORT  → RC.NewPort
PROCESS-*  → RC.NewProcess（读 /proc，成本高，挂 helper.FindProcess）
AND/OR/NOT/SUB-RULE  → logic.New*  复合规则
RULE-SET  → RP.NewRuleSet  provider 动态规则集（阶段 8）
MATCH  → RC.NewMatch—— unconditional return true （见上 final.go）
```

**每条规则文件都不过几十行**（`rules/common/` 下 domain.go 仅 39 行）：字段是 payload/adapter 的值包装 + `Match` 一段比对。**config→Rule 的映射在 config.go，Rule→出站的执行语义全在各文件**。这就确定了「改一条规则行为只需要动它所在的文件」的维护半径。

### 三、匹配：谁用什么比对、谁触发 DNS

| 类型 | `Match` 比对什么 | helper 调用 | 说明 |
| --- | --- | --- | --- |
| `Domain` | `RuleHost() == domain` | 无 | 小写化后整体比对 |
| `DomainSuffix` | `HasSuffix("."+suffix) \|\| domain==suffix` | 无 | `baidu.com` 能匹配但不产生误配 `xbaidu.com` 的关键是 `"."+suffix` |
| `DomainKeyword` | `strings.Contains(domain, kw)` | 无 | 会误配子串，这是设计使然 |
| `DomainRegex/Wildcard` | Go 正则（regex 类型）/ `path.Match`（wildcard 类型） | 无 | payload 可以含逗号 → 特殊拆法 |
| `IPCIDR` | `ipnet.Contains(DstIP)` | `helper.ResolveIP()` 除非 noResolve | 没域名给 IP 就要查 DNS |
| `SrcIPCIDR` | `ipnet.Contains(SrcIP)` | 无（src 天然有） | 构造时强 noResolve=true |
| `Port` | `port == expected`（Src/Dst/In 三选一） | 无 | |
| `Process` | `metadata.Process == payload` | `helper.FindProcess()` | 只有读 /proc 能查，默认模式关闭 |
| `GEOSITE/GEOIP` | geodata 查询 | GeoSite 无，GeoIP 走 ResolveIP+ASN | 底层是 trie/mmdb |
| `MATCH` | `return true, adapter` | 无 | 兜底，Payload()="" 所以日志显示 `match Match` |
| logic AND/OR/NOT | 子规则递归逆变 | 传递（透传） | NOT 取反，OR 短路，AND 全真 |
| `SubRule` | 入口时查 `subRules[name]` | 传递 | `SUB-RULE(规则名,target)` 跳去执行一段 |
| `RuleSet` | provider 的 trie contains | 透传 noResolve | 规则列表来自文件/HTTP 动态 |

**PASS 语义**：logic.go `matchSubRules` 里 `a == "PASS-RULE" || helper.CheckPassRule(a)` —— 让 AND/OR/NOT 的一部分「不挡道地放弃」——复合规则命中且子规则的 target 是 PASS 类时可让后续规则继续。同一段机制阶段 2 在 match() 的 Unwrap 循环里也出现过一次（`C.Pass`/`C.Rematch`）。

### 四、实测：命中日志与三个陷阱

配置（真实跑）：

```yaml
rules:
  - DOMAIN,example.com,REJECT
  - IP-CIDR,104.20.23.154/32,DIRECT,no-resolve
  - DOMAIN-SUFFIX,wikipedia.org,DIRECT
  - MATCH,DIRECT
```

| 操作 | 内核日志 | 客户端表现 |
| --- | --- | --- |
| `curl -x http://… http://example.com` | `match Domain(example.com) using REJECT` | **502**（REJECT 经 HTTP 代理转成 502 Bad Gateway） |
| `curl -x socks5h://… https://example.com` | `match Domain(example.com) using REJECT` | **连接复位**（curl 000） |
| `curl -x http://… http://www.wikipedia.org` | `match DomainSuffix(wikipedia.org) using DIRECT` | 301（正常转发） |

三个陷阱：

1. **规则顺序 > 规则类型**：DOMAIN 精确匹配排在 IP-CIDR 前面，example.com 连接**根本不会**触发 helper.ResolveIP——顺序就是语义，fake-ip 下尤其如此（IP 类规则排前面会迫使每次先读 DNS）；
2. **参数拼错静默失效**：`no-resolve` 拼成 `noresolve`，`-t` 通过（exit 0）、语义丢失。`src` 亦然：写入 SRC 域名段规则时先拼错也直接当无效。（读法上，`RC.ParseParams` 只认 `src`/`no-resolve` 两个词，其余忽略）
3. **MATCH 的 Payload() 为空**：日志显示 `match Match using DIRECT` 而不是 `Match(MATCH)`——因为 `Payload()` 返回 ""。别把它当 bug；`SUB-RULE` 的 payload 一样由逻辑决定。

也顺便测一下 `-f` 的 IP-CIDR 问题：fake-ip 模式里 `IP-CIDR` 对 fan-in 的 DstIP (198.18.0.4) 匹配会先走 `IsFakeIP`→把 DstIP 视作已 resolved，**不会**真查 DNS 的名字——这就是 no-resolve 不再是热点的原因之一（对比 redir-host 模式）。

### 数据流小结

```text
YAML 一行 `DOMAIN-SUFFIX,example.com,REJECT`
  │ ParseRulePayload（逗号拆包 + target 语义段）
  ▼
R.ParseRule → RC.NewDomainSuffix(host, adapter)   ← 一行构造
  │ config.go 再包一层 RuleWrapper（命中/未命中统计, hitCount）
  ▼
[C.Rule] 列表 → tunnel.UpdateRules
  │ match(): for range rules → rule.Match(metadata, helper)
  │  ├ Domain 类: 纯字符串
  │  ├ IP 类: helper.ResolveIP() → 真 DNS → netip.Prefix.Contains
  │  ├ AND/OR/NOT/SUB-RULE: 递归 logic + PASS 协商
  │  └ RuleSet: 动态 provider 列表
  ▼
首条命中 → proxies[Adapter()] → (阶段 2) Unwrap 组解包 → DialContext
```

## 参考资料

- 前置：[mihomo 三个核心接口验证](../2026-10-22-mihomo三个核心接口读懂-Metadata与Rule和ProxyAdapter及RuleMatchHelper惰性设计.md)（Rule/RuleMatchHelper 的定义和 helper 钩子语义）、[一条 TCP 连接在 tunnel 里的生命周期](../2026-10-22-一条TCP连接在tunnel里的生命周期-插桩验证handleTCPConn九步.md)（消费方 match()）
- 后续：阶段 7 DNS 模块（helper.ResolveIP 半边奇的关系在那里完整）；阶段 8 rule-provider 动态规则
- 源码：`rules/parser.go`（35 case switch）、`rules/common/base.go`（ParseRulePayload 拆包）、`rules/common/{domain,domain_suffix,ipcidr,...}.go`（各种比对，都极短）、`rules/logic/logic.go`（AND/OR/NOT/SUB-RULE + PASS_Rules）

## 自测题

1. `AND,((DOMAIN,baidu.com),(NETWORK,UDP)),DIRECT` 被拆成几段、payload 和 target 分别是哪部分？谁再递归拆这些子段？
2. `DomainSuffix` 为什么用 `HasSuffix("."+suffix)` 而不只 `HasSuffix(suffix)`？
3. `IP-CIDR` 与 `DOMAIN` 类规则同时存在于规则表时，谁影响 DNS 查询的触发？与规则顺序之间是什么关系？
4. 实测中 `no-resolve` 拼错 `-t` 不报错——想把这个坑从根上改掉，思路是什么？（提示：ParseParams 目前 unknown 参数是丢弃）
5. REJECT 命中后 HTTP 代理路径为何是 502？这和阶段 3 提过的 REJECT/RejectDrop 类型有什么关系？
