---
title: sing-box 阶段 5 路由：规则字段分组的与或语义、type logical 的嵌套与 invert、inline/local/remote 三种 rule_set、动作终结性与 final 兜底
date: 2026-10-23
category: tech/proxy/sing-box
tags: [sing-box, 源码阅读, 路由, 规则引擎, rule_set, final]
status: resolved
---

## 问题

阶段 4 结束时，入站已经把目的地和用户填进了 `InboundContext`，接下来要回答「这条连接走哪个出站」：

- `route.rules` 里一条规则的多个字段（`domain`、`port`、`ip_cidr`……）之间是「与」还是「或」？同一个字段写多个值呢？
- `type: logical` 的 `mode` 和 `invert` 怎么组合？嵌套规则里能不能再写动作？
- `rule_set` 的 inline / local / remote 三种形态分别怎么加载，引用不到时是在 `check` 还是 `run` 阶段报错？
- 规则的 `action` 有哪几种？为什么 `sniff`、`resolve` 不结束匹配，而 `route`、`reject` 会？
- 一条规则都没命中时走哪里？`route.final` 写错和完全不写，行为有什么不同？

## 结论

- **一条默认规则的字段是「组内或、组间与」**：同一字段的多个值（如 `domain: [a, b]`）任一命中即可；不同字段（如 `domain` 与 `port`）必须同时满足。`domain` 和 `domain_suffix` 合成为一个匹配器，二者之间是「或」。
- **空规则是全域匹配**：`{}` 解码后 `action` 缺省为 `route`，`IsValid` 为真，`allItems` 为空时 `Match` 直接返回 `true`。若 `outbound` 也为空，运行时会在命中的瞬间报 `outbound not found: `（空 tag），`check` 阶段不会报错。
- **`type: logical` 把若干「只含条件、不含动作」的子规则按 `and`/`or` 组合，`invert` 取反整个结果**；子规则里写动作会在解码期被拒绝：`rule action is not supported in nested rules`。
- **`rule_set` 有三种来源**：`inline` 直接写在配置里，`local` 读本地文件（`.json` 推断为 source、`.srs` 推断为 binary），`remote` 按 `update_interval` 下载更新。本地文件带 `fswatch` 监听，改文件即热加载。**引用不存在的 tag 在 `check` 阶段不报错**，`run` 到 `post-start` 初始化规则时才报 `rule-set not found: xxx`。
- **动作分终结与非终结**：`route` / `reject` / `hijack-dns`（以及带 `outbound` 的 `bypass`）终结匹配；`sniff` / `resolve` 执行副作用后继续下一条。终结动作命中即 `break`，后面的规则不再看——这就是「第一条命中生效」。
- **没命中任何规则时取默认出站**：`final` 指定的 outbound；`final` 为空时取**第一个创建的 outbound**；一个 outbound 都没有时自动创建一个 `direct` 兜底。`final` 写了不存在的 tag 时，`check` 通过，`run` 在 `initialize outbound` 阶段报 `default outbound not found`。

## 详细分析

### 一、规则从 JSON 到对象：又一层两段式

`route.rules` 的元素是 `option.Rule`，和 inbound/outbound 一样用「先看 `type`、再解其余字段」的两段式：

```go
// option/rule.go
type _Rule struct {
	Type           string      `json:"type,omitempty" enum:"default,logical"`
	DefaultOptions DefaultRule `json:"-"`
	LogicalOptions LogicalRule `json:"-"`
}
```

`UnmarshalJSONContext` 先解出 `type`，把 `type` 从 payload 里移除，再按类型解到 `DefaultOptions` 或 `LogicalOptions`。`DefaultRule` 由两部分拼成：

```go
type DefaultRule struct {
	RawDefaultRule   // 条件字段：domain/port/ip_cidr/...
	RuleAction       // 动作字段：action/outbound/reject_method/...
}
```

两部分的字段在同一个 JSON 对象里平铺（`badjson.UnmarshallExcluded`），所以配置里看不出分界，代码里是分开构造的。

`route/rule.NewRule` 再做一次语义检查：

```go
switch options.Type {
case "", C.RuleTypeDefault:
	if !options.DefaultOptions.IsValid() { return nil, E.New("missing conditions") }
	switch options.DefaultOptions.Action {
	case "", C.RuleActionTypeRoute:
		if options.DefaultOptions.RouteOptions.Outbound == "" && checkOutbound {
			return nil, E.New("missing outbound field")
		}
	}
	...
}
```

注意最后一个参数：路由初始化时传的是 `checkOutbound = false`（`route/router.go:79`）。**规则里引用的 outbound 不做静态校验**，`final` 也不做——所有引用错误都推到运行时。这是 `check` 与 `run` 边界的一部分，阶段 1 已经从那头看过一次。

还有一点容易误解：`missing conditions` 在顶层规则里几乎不可达。因为 `action` 缺省会被补成 `route`（`RuleAction.UnmarshalJSON`），`DefaultRule.IsValid` 用反射比较整个结构体，已经不等于零值了。空对象 `{}` 因此是一条合法的「无条件 + 默认动作」规则，而 `{"invert":true,"action":"reject"}` 也合法——但 `Match` 在 `allItems` 为空时直接返回 `true`，`invert` 根本没机会生效。

### 二、字段怎么变成 items，匹配怎么算

下面这张图是 `abstractDefaultRule.Match` 的判断顺序（组内或、组间与，`invert` 最后取反）：

```mermaid
flowchart TD
    A["Match 入口"] --> B{"allItems 为空"}
    B -->|"是"| C["直接返回 true"]
    B -->|"否"| D["matchInner 调 evaluateGroups 评估各组"]
    D --> E["r.items 逐个必须命中"]
    E --> F{"是否存在 ruleSetItem"}
    F -->|"是"| G["matchWithOuterGroups 合并判断"]
    F -->|"否"| H["groups.done 全部组都满足"]
    G --> I{"invert 为真"}
    H --> I
    I -->|"是"| J["整个结果取反"]
    I -->|"否"| K["返回 matched"]
    J --> K
```

`NewDefaultRule` 把条件字段逐个变成 `RuleItem`，并且**按语义分到不同的组**：

```go
type abstractDefaultRule struct {
	items                   []RuleItem  // inbound、network、protocol、process...
	sourceAddressItems      []RuleItem  // source_ip_cidr、source_ip_is_private
	sourcePortItems         []RuleItem  // source_port、source_port_range
	destinationAddressItems []RuleItem  // domain*、ip_cidr、ip_is_private
	destinationIPCIDRItems  []RuleItem  // ip_cidr、ip_is_private（单独一份）
	destinationPortItems    []RuleItem  // port、port_range
	allItems                []RuleItem  // 全部，用于 String()
	ruleSetItem             *RuleSetItem
	invert                  bool
	action                  adapter.RuleAction
}
```

匹配逻辑在 `abstractDefaultRule`：

```go
func (r *abstractDefaultRule) Match(metadata *adapter.InboundContext) bool {
	if len(r.allItems) == 0 {
		return true
	}
	matched := r.matchInner(metadata)
	if r.invert {
		...
	}
	return matched
}

func (r *abstractDefaultRule) matchInner(metadata *adapter.InboundContext) bool {
	groups := r.evaluateGroups(metadata)
	for _, item := range r.items {
		if !item.Match(metadata) {
			return false
		}
	}
	var matched bool
	if r.ruleSetItem != nil {
		matched = r.ruleSetItem.matchWithOuterGroups(metadata, groups)
	} else {
		matched = groups.done()
	}
	...
	return matched
}
```

可以读成三层：

| 层 | 语义 | 代码 |
| --- | --- | --- |
| 组内 | **或**：同一组里任一 item 命中即可 | `matchAnyItem` |
| 组间 | **与**：所有出现的组都要满足 | `groups.done()` |
| `r.items` | **与**：非地址类字段逐个必须命中 | `for _, item := range r.items` |

所以 `{"domain":["a.test"],"port":[80]}` 表示「a.test 且 80 端口」，而 `{"domain":["a.test","b.test"]}` 表示「a 或 b」。`domain` 与 `domain_suffix` 共用 `NewDomainItem(domains, suffixes)`，二者合成一个匹配器，内部是或。

domain 匹配还有一个取值顺序：**优先用 `metadata.Domain`（嗅探或代理协议填的），为空才退回 `Destination.Fqdn`**，并且统一转小写。这解释了为什么阶段 4 的 `sniff` 能让域名规则命中一个 IP 目标。

### 三、逻辑规则：组合的是「无动作的子规则」

`type: logical` 的结构：

```json
{
  "type": "logical",
  "mode": "and",
  "rules": [ { "domain_suffix": ["logic.test"] }, { "port": [18081] } ],
  "invert": true,
  "action": "route",
  "outbound": "alt"
}
```

构造时对每个子规则做两件事：

```go
for i, subOptions := range options.Rules {
	if err := validateNoNestedRuleActions(subOptions, true); err != nil { ... }
	subRule, err := NewRule(ctx, logger, subOptions, false)
	rule.rules[i] = subRule
}
```

- 子规则**只能是条件**，写 `action` / `outbound` 会在解码期报 `rule action is not supported in nested rules`；
- 子规则递归调用 `NewRule(..., false)`，所以嵌套的逻辑规则也允许。

`Match` 的行为：

- `mode: and`：从 `true` 开始，遇到第一个不命中就停；
- `mode: or`：从 `false` 开始，遇到第一个命中就停；
- `invert: true`：把整个结果取反，`String()` 渲染成 `!(...)`。

匹配前后有 `snapshotRuleMatch(metadata)` / `restore`，把子规则匹配过程中写进 metadata 的缓存恢复原状，避免副作用泄漏到外层。日志里能直接看出结构：

```
match[2] domain=a.test || domain=b.test => route(alt)
match[6] !(domain_suffix=logic.test && port=18081) => route(alt)
```

### 四、rule_set：三种来源，一套接口

下面这张图是三种 `rule_set` 形态从构造到 `post-start` 取引用的过程：

```mermaid
flowchart TD
    A["Router.Initialize 构造 rule_set 对象"] --> B{"type 形态"}
    B -->|"inline"| C["直接构造，空 rules 报 empty inline rule-set"]
    B -->|"local"| D["读本地文件，按扩展名推断 source 或 binary"]
    B -->|"remote"| E["按 url 下载，按 update_interval 更新"]
    D --> F["fswatch 监听，改文件热加载"]
    A --> G["post-start 阶段 RuleSetItem.Start"]
    C --> G
    D --> G
    E --> G
    G --> H{"router.RuleSet(tag) 取到引用"}
    H -->|"否"| I["报 rule-set not found，check 阶段发现不了"]
    H -->|"是"| J["规则集参与匹配"]
```

```json
"rule_set": [
  { "type": "inline", "tag": "inline-set", "rules": [ { "domain": ["set.test"] } ] },
  { "type": "local",  "tag": "local-set",  "path": "/etc/sing-box/local-set.json" },
  { "type": "remote", "tag": "remote-set", "url": "https://example.com/set.srs", "update_interval": "1d" }
]
```

| 形态 | 必填 | 加载方式 | 备注 |
| --- | --- | --- | --- |
| `inline` | `tag`、`rules` | 直接构造，空 `rules` 报 `empty inline rule-set` | 不能多 tag |
| `local` | `tag`、`path` | 读文件，按扩展名推断格式 | `fswatch` 监听，改文件热加载 |
| `remote` | `tag`、`url` | 下载并按 `update_interval` 更新 | 支持 `initial_path`、`http_client` |

`format` 只有 `source` 和 `binary` 两种，省略时按路径/URL 的扩展名推断：`.json` → source，`.srs` → binary，其它则报 `missing format`。多 tag 场景（一个文件里放多份规则集）要求 `path`/`url` 里带 `{tag}` 占位符，否则报 `missing {tag} placeholder in path`。

加载和匹配是分开的：

- 构造在 `Router.Initialize`，只建对象；
- `RuleSetItem.Start()` 才去 `router.RuleSet(tag)` 取引用，取不到就 `rule-set not found: xxx`。这个过程发生在 `StartStatePostStart`（日志前缀 `post-start router: initialize rule[...]`），所以 `check` 完全发现不了。

remote 规则集还有 `update_interval` 和下载失败时的行为，属于阶段 8（组与订阅）的范围，这里只记形态。

`rule_set` 在规则里**是一个 item**，与其它字段是「与」的关系。实测 `{"domain_suffix":["combo.test"],"rule_set":["ports"]}` 配合只含 `port:[18083]` 的规则集，`combo.test:18083` 命中，`combo.test:18082` 落到 `final`。

一个实现细节：如果规则集内部恰好只有一条不带动作的默认规则，`matchWithOuterGroups` 会把它「合并」进外层条件组一起判断（`mergeableRuleProvider`），避免嵌套匹配的开销。语义不变，但断点跟代码时会看到两条不同的路径。

### 五、动作与终结性：匹配循环什么时候停

下面这张图是 `matchRule` 逐条匹配时，各种动作如何决定继续还是终结：

```mermaid
flowchart TD
    A["逐条取下一条规则"] --> B{"Match 命中"}
    B -->|"否"| A
    B -->|"是"| C["打印 match 日志"]
    C --> D{"动作类型"}
    D -->|"sniff 或 resolve"| A
    D -->|"route 或 reject 或 hijack-dns"| E["终结：break 选中该规则"]
    D -->|"bypass 且带 outbound"| E
    D -->|"bypass 不带 outbound"| A
    D -->|"direct 或 route-options"| A
    E --> F["交给 routeConnection 执行"]
```

规则的动作在 `RuleAction` 里，可配置的是 `route` / `route-options` / `direct` / `bypass` / `reject` / `hijack-dns` / `sniff` / `resolve`。`matchRule` 的主循环：

```go
for currentRuleIndex, currentRule := range r.rules {
	metadata.ResetRuleCache()
	if !currentRule.Match(metadata) { continue }
	r.logger.DebugContext(ctx, "match[", currentRuleIndex, "] ", currentRule, " => ", currentRule.Action())
	switch action := currentRule.Action().(type) {
	case *R.RuleActionSniff:   // 嗅探后继续
	case *R.RuleActionResolve: // 解析后继续
	}
	switch currentRule.Action().Type() {
	case C.RuleActionTypeRoute, C.RuleActionTypeReject, C.RuleActionTypeHijackDNS:
		selectedRule = currentRule
		break match
	case C.RuleActionTypeBypass:
		if bypassAction.Outbound == "" { continue match }
		selectedRule = currentRule
		break match
	}
}
```

| 动作 | 终结 | 作用 |
| --- | --- | --- |
| `route` | 是 | 选 `outbound`，可带 `override_address`/`override_port`、TLS 分片等 route options |
| `reject` | 是 | 丢弃；TCP 上 `method: reply` 不支持，连接直接断开 |
| `hijack-dns` | 是 | 把连接交给 DNS 处理 |
| `bypass` | 带 `outbound` 时是，不带时否 | 绕过当前出站（如把流量交回内核） |
| `direct` | 否 | v1.14.3 的 `matchRule` 未把它列入终结分支，只打印后继续 |
| `sniff` | 否 | 填充 `Protocol`/`Domain`，然后继续 |
| `resolve` | 否 | 提前解析域名，填充 IP 相关字段，然后继续 |

`direct` 出站是阶段 6 的内容，和 `action: direct` 不是一回事。**`action: direct` 在 v1.14.3 的路由匹配里不终结**：`matchRule` 的终结分支只列了 `route`/`reject`/`hijack-dns`，实测它会打印 `match[i] ... => direct` 后继续匹配下一条，最终走后续规则或 `final`，自己构造的 dialer 并没有被用上。`route-options` 只改 metadata（覆盖地址、网络策略、分片等），不选出站，同样必须搭配后续的终结动作。

每条规则匹配前都会 `metadata.ResetRuleCache()`，避免上一条规则的缓存影响下一条；动作命中后，`selectedRule` 和 `selectedRuleIndex` 被带回 `routeConnection`：

```go
if selectedRule == nil {
	defaultOutbound := r.outbound.Default()
	...
	selectedOutbound = defaultOutbound
}
```

没命中就是「用默认出站」，日志里不会有 `match[...]` 行，只有后续的 `outbound/direct[...]` 行。

### 六、没命中与 final：默认出站的三层兜底

`route.final` 不是一条规则，而是「所有规则都没给出终结动作」时的出站 tag。它的解析在 outbound 管理器里：

```go
// adapter/outbound/manager.go
func (m *Manager) Start(stage adapter.StartStage, scope *adapter.Scope) error {
	if stage == adapter.StartStateInitialize {
		if m.defaultTag != "" && m.defaultOutbound == nil {
			defaultEndpoint, loaded := m.endpoint.Get(m.defaultTag)
			if !loaded {
				return E.New("default outbound not found: ", m.defaultTag)
			}
			m.defaultOutbound = defaultEndpoint
		}
		if m.defaultOutbound == nil {
			directOutbound, err := m.defaultOutboundFallback()
			...
			m.defaultOutbound = directOutbound
		}
	}
}
```

三种情况：

| `route.final` | outbounds | 结果 |
| --- | --- | --- |
| 写了，且存在 | 任意 | 用该 outbound |
| 空 | 至少一个 | 用**第一个创建**的 outbound（`Create` 时 `defaultTag == ""` 且还没有默认出站） |
| 空 | 零个 | 自动创建一个 `direct` 出站作为兜底 |
| 写了，但不存在 | 任意 | `check` 通过；`run` 在 `Initialize` 阶段报 `default outbound not found: xxx` |

注意第四行和规则引用 outbound 是同一个模式：**tag 引用一律延迟到运行时校验**。`check` 只做解码和 `box.New`，`box.New` 不触发 `StartStateInitialize`。

### 七、和 mihomo 的对照

| | mihomo | sing-box |
| --- | --- | --- |
| 规则列表 | `rules:` 自上而下，首条命中即停 | `route.rules` 同，但「命中」指**终结动作**命中 |
| 默认出口 | `MATCH` 规则 | `route.final`（不占规则位） |
| 动作能力 | 规则只选代理，动作固定为「转发」 | 规则自带 `action`：转发/拒绝/嗅探/解析/劫持 DNS |
| 逻辑组合 | `SUB-RULE` + `sub-rules` | `type: logical` + `mode: and/or` + `invert` |
| 规则集 | `rule-providers`（behavior: domain/ipcidr/classical） | `rule_set`：inline/local/remote，format source/binary |
| GEOSITE / GEOIP | `GEOSITE` / `GEOIP` 规则 | 1.8 废弃、1.12 移除，改用 rule_set |
| IP 规则的 DNS 解析 | `no-resolve` 控制是否解析 | 域名目标上的 `ip_cidr` 默认不命中；用 `resolve` 动作提前解析 |
| 命中日志 | 无统一的逐条日志（debug 级别有） | `match[i] <规则> => <动作>`，逐条可见 |

两份设计最大的差别是**动作模型**。mihomo 的规则回答「走哪个代理」，剩下的事（拒绝、DNS、嗅探）由别的机制完成；sing-box 的规则回答「做什么」，选出口只是其中一种动作。由此带来两个直接后果：

1. sing-box 的规则可以「只产生副作用」而不结束匹配（`sniff`、`resolve`），mihomo 做不到；
2. sing-box 的 `MATCH` 等价物被挪出规则列表，`final` 不能带条件，也不参与匹配日志。

Clash 侧的规则解析与 `no-resolve` 细节见 [规则引擎：从 YAML 字符串到 Rule 对象](../clash/2026-10-22-规则引擎从YAML字符串到Rule对象-parse拆包Match命中与no-resolve静默失效的坑.md)。

### 八、排错对照表

| 现象 / 日志 | 含义 | 位置 |
| --- | --- | --- |
| `unknown rule type: xxx` | `type` 只能是 `default`/`logical`/省略 | `option/rule.go` |
| `unknown logical mode: ` | logical 规则没写 `mode` | `route/rule/rule_default.go` |
| `rule action is not supported in nested rules` | logical 的子规则里写了 `action` | 同上 |
| `domain: empty item is not allowed` | 列表里出现空字符串 | `rule_item_domain.go` |
| `outbound not found: `（空 tag） | 空规则 `{}` 命中，`action` 缺省 route 但没写 outbound | `route/route.go` |
| `rule-set not found: xxx` | `rule_set` tag 写错，`post-start` 才报 | `rule_item_rule_set.go` |
| `default outbound not found: xxx` | `final` 指向不存在的 outbound | `adapter/outbound/manager.go` |
| `missing outbound field` | 只在 Go API 侧 `checkOutbound=true` 时出现 | `route/rule/rule_default.go` |
| 规则不命中但配置看起来没问题 | 目标是 IP、字段是 `domain`；或跨字段写成了「或」的预期 | 第二、四节 |

## 实测记录

2026-10-23，sing-box v1.14.3（`-tags with_gvisor`），Go 1.27.1 / linux amd64。实验配置：一条 `mixed` 入站（`127.0.0.1:17900`），两个 `direct` 类型的出站（`direct`、`alt`），通过 CONNECT 目标的主机名/端口区分规则。

规则链（按数组顺序）：

```json
[
  { "domain": ["reject.test"], "action": "reject" },
  { "domain": ["and.test"], "port": [18080], "action": "route", "outbound": "alt" },
  { "type": "logical", "mode": "or", "rules": [{ "domain": ["a.test"] }, { "domain": ["b.test"] }], "action": "route", "outbound": "alt" },
  { "rule_set": ["inline-set"], "action": "route", "outbound": "alt" },
  { "domain": ["both.test"], "action": "route", "outbound": "alt" },
  { "domain": ["both.test"], "action": "route", "outbound": "direct" },
  { "type": "logical", "mode": "and", "rules": [{ "domain_suffix": ["logic.test"] }, { "port": [18081] }], "invert": true, "action": "route", "outbound": "alt" }
]
```

按探测顺序（目标 → 命中日志 → 最终出站）：

| 目标 | 命中日志 | 出站 |
| --- | --- | --- |
| `reject.test:80` | `match[0] domain=reject.test => reject` | 无（连接重置） |
| `and.test:18080` | `match[1] domain=and.test port=18080 => route(alt)` | alt |
| `and.test:80` | `match[6] !(domain_suffix=logic.test && port=18081) => route(alt)` | alt |
| `a.test:80` | `match[2] domain=a.test \|\| domain=b.test => route(alt)` | alt |
| `b.test:80` | 同上 | alt |
| `set.test:80` | `match[3] rule_set=inline-set => route(alt)` | alt |
| `both.test:80` | `match[4] domain=both.test => route(alt)` | alt（规则 5 未再看） |
| `logic.test:18080` | `match[6] !(domain_suffix=logic.test && port=18081) => route(alt)` | alt |
| `logic.test:18081` | 无 match 行 | direct（final） |
| `notme.test:80` | `match[6] ...` | alt |
| `random.test:80` | `match[6] ...` | alt |

几条要点：

- `and.test:80` 没有命中规则 1（`port` 不满足），一路走到规则 6；这就是「不同字段是与」的直接证据；
- `both.test` 命中规则 4 后，规则 5 的同条件规则没有再出现在日志里，说明终结动作命中即停；
- `logic.test:18081` 使规则 6 的 `and` 子条件成立、`invert` 后为假，最终没有任何 `match` 行，落到 `final`；
- `reject.test` 只出现 `match[0] ... => reject`，没有任何 `outbound/...` 行，客户端收到 200（HTTP CONNECT 的乐观应答）后连接被重置。

其他实测：

| 实验 | 结果 |
| --- | --- |
| `{"invert":true,"action":"reject"}` | `check` 通过；`allItems` 为空时 `Match` 在取反之前就返回 true，等价于全域拒绝 |
| `{}` | `check` 通过；命中日志 `match[0] => route()`，随后 `ERROR router: outbound not found: ` |
| `{"domain_suffix":["combo.test"],"rule_set":["ports"]}` + 规则集 `[{"port":[18083]}]` | `combo.test:18083` → `match[0] domain_suffix=combo.test rule_set=ports => route(alt)`；`combo.test:18082` → 无 match 行，final direct |
| local 规则集（`/tmp/local-set.json`，`version: 3`，含 domain 与 ip_cidr） | `.json` 自动按 source 解析；`fileset.test` 命中 `match[0] rule_set=local-set`，`other.test` 落 final |
| logical 子规则带 `action` | `check` 报 `route.rules[0].rules[0]: rule action is not supported in nested rules` |
| `type: weird` | `check` 报 `unknown rule type: weird` |
| logical 缺 `mode` | `check` 报 `initialize router: parse rule[0]: unknown logical mode: ` |
| `domain: [""]` | `check` 报 `domain: empty item is not allowed` |
| `rule_set: ["nope"]` | `check` 通过；`run` 报 `start service: post-start router: initialize rule[0]: rule-set not found: nope` |
| `final: "nope"` | `check` 通过；`run` 报 `start service: initialize outbound: default outbound not found: nope` |
| 不写 `final`、不写出站 | `run` 正常启动，自动创建 direct 兜底 |
| `action: "direct"` 规则后接 `route(alt)` 规则 | 日志 `match[0] domain=x.test => direct` 后继续出现 `match[1] ... => route(alt)`，最终走 alt |

## 自测题

1. 一条规则里写 `{"domain":["a.test","b.test"],"port":[80,443]}`，命中条件用一句话怎么说？`domain` 和 `domain_suffix` 同时写呢？
2. 为什么 `{}` 这样一条规则不会被 `check` 拒绝？它在运行时会造成什么后果？
3. `type: logical` 的子规则为什么不能带 `action`？如果确实需要对子条件分别做不同动作，配置该怎么组织？
4. `rule_set` 引用写错时，为什么 `check` 发现不了？错误在启动的哪个阶段、以什么日志形式出现？
5. `route.final` 为空和写了不存在的 tag，分别会怎样？`action: direct` 在 v1.14.3 的路由规则里实际做了什么？

## 参考资料

- 源码工作区与学习路线：`tech/proxy/sing-box/README.md`
- 上一阶段：[sing-box 阶段 4 入站](2026-10-23-sing-box阶段4-入站-mixed首字节分派socks4与socks5与HTTP代理裸报文实测-嗅探动作与入站协议的两层区分.md)
- 下一阶段：sing-box 阶段 6 出站与协议（direct/block/group/trojan）
- Clash 侧对应阶段：[规则引擎：从 YAML 字符串到 Rule 对象](../clash/2026-10-22-规则引擎从YAML字符串到Rule对象-parse拆包Match命中与no-resolve静默失效的坑.md)
- 规则定义与构造：`option/rule.go`、`route/rule/rule_default.go`、`route/rule/rule_abstract.go`、`route/rule/rule_item_domain.go`
- 匹配循环与动作：`route/route.go`（`matchRule`、`routeConnection`）、`route/rule/rule_action.go`
- 规则集：`route/rule/rule_set.go`、`route/rule/rule_set_local.go`、`route/rule/rule_set_remote.go`、`option/rule_set.go`
- 默认出站：`adapter/outbound/manager.go`
