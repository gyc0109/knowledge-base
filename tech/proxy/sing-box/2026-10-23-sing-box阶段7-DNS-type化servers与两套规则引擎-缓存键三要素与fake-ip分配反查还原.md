---
title: sing-box 阶段 7 DNS：type 化的 servers 与两套规则引擎、缓存键的三要素、fake-ip 的分配与反查还原
date: 2026-10-23
category: tech/proxy/sing-box
tags: [sing-box, 源码阅读, DNS, fake-ip, 缓存]
status: resolved
---

## 问题

阶段 6 讲完了「选好出站怎么拨出去」，但拨号目标常常是域名，得先解析。这一阶段回答：

- v1.14 的 `dns.servers` 为什么和旧教程长得完全不一样？老写法 `address: "..."` 会怎样？
- 一条 DNS 查询从入站进来，要经过哪些环节才能落到某个上游服务器？`hijack-dns` 在这里扮演什么角色？
- `dns.rules` 和 `route.rules` 是同一套东西吗？为什么 DNS 规则的动作里没有 `outbound`？
- 缓存键里为什么除了域名和类型，还有服务器 tag、客户端子网、「环境哈希」？
- fake-ip 的地址怎么分配？一个假 IP 回到路由层时，怎么变回域名？为什么重启后映射就没了？
- `dns.strategy` 在哪一层生效？`prefer_ipv4` 和 `ipv4_only` 的实际查询行为差在哪？

## 结论

- **v1.14 的 DNS 服务器是「带 type 的组件」**：`{"type":"udp"|"tcp"|"tls"|"https"|"quic"|"h3"|"local"|"hosts"|"fakeip"|"dhcp"|"mdns", ...}`，旧的 `address: "8.8.8.8"` 简写已被移除，解码期直接报 migration 链接；顶层 `dns.fakeip` 选项同样在 1.14.0 移除，fake-ip 只能作为一台 `type: fakeip` 的服务器存在。
- **DNS 服务器由 `TransportManager` 管理**，规则和出站管理器如出一辙：tag 必须唯一、默认服务器不能是 fakeip、**只允许一个 fakeip 服务器**、服务器之间可以有依赖并按依赖顺序启动（带环检测）。没写 `dns` 段时自动补一台 `local`（走 systemd-resolved / 系统解析器）。
- **查询有三个入口**：TUN 里劫持的 DNS 包、任意入站上被 `action: hijack-dns` 命中的 53 端口流量、以及内核内部 `Lookup`（出站拨号解析域名时用）。前两者走 `Exchange`（原样转发 DNS 报文），后者走 `Lookup`（会应用 `strategy`）。
- **`dns.rules` 与 `route.rules` 结构同源但动作不同**：同样是 default / logical 两段式，同样有 domain、ip_cidr、rule_set、invert 等条件；动作是 `route`（选服务器）、`route-options`、`reject`、`predefined`（返回固定应答）、`evaluate` / `respond`（v1.14 新增），没有 `outbound`。
- **DNS 有两套规则引擎**：老式的「逐条问、按响应过滤、可换下一条重试」的 legacy 模式，和 v1.14 的 walk 模式（支持 `evaluate`、可挂起等待子查询）。由规则里用到的条件/动作自动选择，不需要手工开关。
- **缓存键 = 问题 + 服务器 tag + 客户端子网 + 环境哈希**。同一个域名问不同上游、不同 ECS、或网络环境变了（换网卡/网关），都是不同的缓存条目；TTL 取响应里最小值，`optimistic` 让过期条目先返回旧值再后台刷新。
- **fake-ip 是顺序分配**：IPv4 从 `range.Addr().Next()` 再 `Next()` 开始，也就是 `198.18.0.0/15` 的第一个可用地址是 `198.18.0.2`；域名↔IP 的关系存在 store 里（默认内存，配了 `experimental.cache_file` 才落盘）。
- **假 IP 回到路由层时靠反查还原**：`prepareMatchMetadata` 发现目的地址落在 fakeip 段内，就用 store 查出域名，把 `destination` 改写成域名，并置 `FakeIP=true`、保留 `OriginDestination`。之后 domain 类规则才能命中。查不到映射就报 `missing fakeip record, try enable experimental.cache_file`。
- **`strategy` 只在 `Lookup` 层生效**：`ipv4_only` 只发 A 查询；`prefer_ipv4` 并发发 A 和 AAAA，再按优先级排序；`Exchange` 原样转发客户端报文，不改查询类型。

## 详细分析

### 一、配置形态：v1.14 的断裂式迁移

旧版 sing-box 的 DNS 服务器是一行字符串：

```json
{ "address": "https://1.1.1.1/dns-query", "detour": "proxy" }
```

v1.14.0 把它整个换成了带 `type` 的对象。`option/dns.go` 在解码时先探测旧的 `fakeip` 字段，再对 `type` 做分派：

```go
func (o *DNSServerOptions) UnmarshalJSONContext(ctx context.Context, content []byte) error {
	...
	switch o.Type {
	case "", C.DNSTypeLegacy:
		return E.New(legacyDNSServerRemovedMessage)
	default:
		options, loaded = registry.CreateOptions(o.Type)
		if !loaded {
			return E.New("unknown transport type: ", o.Type)
		}
	}
	err = badjson.UnmarshallExcludedContext(ctx, content, (*_DNSServerOptions)(o), options)
	...
}
```

这里的 `Type` 为空就说明写的是旧格式，直接抛「已移除」而不是「未知字段」——错误信息里带 migration 文档链接。**升级时最常撞的就是这一条**。

顶层结构（`option/dns.go`）：

```go
type RawDNSOptions struct {
	Servers        []DNSServerOptions `json:"servers,omitempty"`
	Rules          []DNSRule          `json:"rules,omitempty"`
	Final          string             `json:"final,omitempty" reference:"dns_server"`
	ReverseMapping bool               `json:"reverse_mapping,omitempty"`
	DNSClientOptions
}

type DNSClientOptions struct {
	Strategy         DomainStrategy        `json:"strategy,omitempty"`
	Timeout          badoption.Duration    `json:"timeout,omitempty"`
	DisableCache     bool                  `json:"disable_cache,omitempty"`
	DisableExpire    bool                  `json:"disable_expire,omitempty"`
	IndependentCache bool                  `json:"independent_cache,omitempty"`  // 已废弃
	CacheCapacity    uint32                `json:"cache_capacity,omitempty"`
	Optimistic       *OptimisticDNSOptions `json:"optimistic,omitempty"`
	ClientSubnet     *badoption.Prefixable `json:"client_subnet,omitempty"`
}
```

和 `route.final` 一样，`dns.final` 是「没有规则命中时用哪台服务器」。区别在于默认值处理：`route.final` 为空时取第一个出站，`dns.final` 为空时取第一台服务器（`TransportManager.Create` 里的 `m.defaultTag == "" && m.defaultTransport == nil` 分支）。

### 二、TransportManager：服务器也是组件

`dns/transport_manager.go` 和出站管理器几乎是同一个模子：`transports` 切片 + `transportByTag` 映射 + `defaultTransport`。它在 `Create` 阶段就做了三条硬校验：

```go
if tag == m.defaultTag || (m.defaultTag == "" && m.defaultTransport == nil) {
	if transport.Type() == C.DNSTypeFakeIP {
		return E.New("default server cannot be fakeip")
	}
	m.defaultTransport = transport
}
if transport.Type() == C.DNSTypeFakeIP {
	if m.fakeIPTransport != nil {
		return E.New("multiple fakeip server are not supported")
	}
	m.fakeIPTransport = transport.(adapter.FakeIPTransport)
}
```

- **默认服务器不能是 fakeip**：fakeip 只会返回假地址，不可能拿来当兜底解析器。
- **只能有一台 fakeip**：整个进程只有一个 fake-ip 地址池，多台会争抢反查表。

启动顺序也不是简单的遍历，而是按 `Dependencies()` 拓扑排序：

```go
for _, dependency := range dependencies {
	if !started[dependency] {
		continue startOne
	}
}
```

依赖从哪来？远程 DNS 服务器本身可能是个域名（`server: "dns.example.com"`），或者带 `detour` 指向某出站，这些都要先能解析/启动。排序失败时会沿着依赖链打印 `circular server dependency: a -> b -> a` 或 `dependency[x] not found for server[y]`。

没有 `dns` 段时，`box.go` 注册的兜底工厂会造一台 local：

```go
dnsTransportManager.Initialize(func() (adapter.DNSTransport, error) {
	return dnsTransportRegistry.CreateDNSTransport(ctx, logFactory.NewLogger("dns/local"),
		"local", C.DNSTypeLocal, &option.LocalDNSServerOptions{})
})
```

日志里能看到它选了哪种系统解析方式：

```text
dns/local[local]: using systemd-resolved service as resolver
```

### 三、查询的三个入口与 Exchange/Lookup 的分工

这张图把三个查询入口和 `Exchange` / `Lookup` 两条路径的分工画在一起。

```mermaid
flowchart LR
    subgraph IN["查询入口"]
        T["TUN 内劫持的 DNS 包"]
        H["入站命中 action: hijack-dns 的 53 流量"]
        L["内核内部 Lookup（出站拨号 / action: resolve）"]
        O["type: dns 出站"]
    end
    T --> EX["Exchange：原样转发客户端报文，不应用 strategy"]
    H --> EX
    O --> EX
    L --> LK["Lookup：自造 A/AAAA 查询，应用 strategy"]
    EX --> P["prepareExchange：拒绝解析器发现查询、校验单 question、写入元数据"]
    P --> RT["dns.router"]
    LK --> RT
```

DNS 路由器对外有两个方法，用途完全不同：

| 方法 | 调用方 | 行为 |
| --- | --- | --- |
| `Exchange(ctx, msg, opts)` | `hijack-dns`、TUN DNS、`type: dns` 出站 | 原样转发客户端报文，返回报文；不应用 `strategy` |
| `Lookup(ctx, domain, opts)` | 出站拨号、`action: resolve` | 自己构造 A/AAAA 查询，应用 `strategy`，返回 `[]netip.Addr` |

`Exchange` 的入口处理在 `prepareExchange`，它干的事包括：拒绝「解析器发现」类查询（`isResolverDiscoveryQuery`，防止被当成 DNS 探测入口）、检查 question 数量必须为 1、把查询元数据写进 `InboundContext`（`Domain`、`QueryType`、`IPVersion`、`QueryDNSSEC`、`QueryClientSubnet`），然后按 `legacyDNSMode` 分到两套引擎。

`hijack-dns` 是连接层和 DNS 层的接缝。UDP 侧在 pre-match 阶段就能判断：

```go
// route/route.go preMatch
case *R.RuleActionHijackDNS:
	if metadata.Network != N.NetworkUDP {
		return continueResult
	}
	return adapter.PreMatchResult{Action: adapter.PreMatchHijackDNS}
```

命中后交给 `hijackDNSPacket`，把每个 UDP 包当作独立 DNS 报文递进 `router.Exchange`。TCP 侧则在 `routeConnection` 里处理，按长度前缀读一条报文（`protocol/dns/handle.go` 的 `HandleStreamDNSRequest`）。

所以「让 sing-box 接管 DNS」并不需要 TUN——只要有一条能收 UDP 的入站，再写一条 `{"port": 53, "action": "hijack-dns"}` 的路由规则即可。这一步是很多「DNS 不生效」问题的分水岭：**没有 `hijack-dns`，DNS 流量就只是一条普通的 UDP 连接，会按 `route.final` 直接发出去，`dns.rules` 根本不会被看到。**

### 四、规则引擎：legacy 与新 walk

这张图说明 `resolveLegacyDNSMode` 如何在 legacy 与 walk 两套规则引擎之间做选择，以及冲突时为何启动报错。

```mermaid
flowchart TD
    S["扫描 dns.rules 的条件与动作"] --> A1{"规则动作用了 evaluate / respond / match_response?"}
    A1 -->|"是"| L1{"同时命中任意 legacy 触发条件?"}
    L1 -->|"是"| ERR["两者同时出现会报错"]
    L1 -->|"否"| WALK["新 walk 引擎：可在规则上挂起与恢复"]
    A1 -->|"否"| C1{"规则有 ip_cidr / ip_is_private / ip_accept_any 响应地址过滤?"}
    C1 -->|"是"| LEG["legacy 引擎：逐条试，响应不满足就换下一条"]
    C1 -->|"否"| C2{"动作带非默认 strategy?"}
    C2 -->|"是"| LEG
    C2 -->|"否"| C3{"rule_set 含 IP 段条件且未声明 rule_set_ip_cidr_match_source?"}
    C3 -->|"是"| LEG
    C3 -->|"否"| WALK
```

`dns.rules` 的条目和 `route.rules` 一样是两段式（default / logical），条件字段几乎是路由规则的一个子集（`domain`、`domain_suffix`、`domain_keyword`、`domain_regex`、`ip_cidr`、`port`、`source_ip_cidr`、`rule_set`、`invert`…），但动作是 DNS 专属的：

| 动作 | 含义 |
| --- | --- |
| `route`（默认） | 选定 `server`，可选 `strategy`、`disable_cache`、`rewrite_ttl`、`client_subnet` |
| `route-options` | 不改服务器，只改查询选项，继续往下匹配 |
| `reject` | 直接拒绝；默认回 REFUSED，`method: drop` 则丢弃不回包 |
| `predefined` | 返回一个预置应答（A/AAAA/TXT/MX 等），不查上游 |
| `evaluate` | 先问 `server`，再用 `match_response` 的条件检查响应，决定是否继续 |
| `respond` | 用当前响应直接应答（配合 `evaluate` / `race`） |

两套引擎由 `resolveLegacyDNSMode` 自动选择。触发 legacy 的条件是「需要看到响应内容」的能力：

- 规则里用了 `ip_cidr`、`ip_is_private`、`ip_accept_any` 这类**响应地址过滤**；
- 动作里带了非默认的 `strategy`（要按策略重查）；
- rule_set 里含有 IP 段条件，且没有声明 `rule_set_ip_cidr_match_source`。

反过来，用了 `evaluate` / `respond` / `match_response` 就**强制**新引擎，两者同时出现会报错。legacy 模式的语义是「逐条试」：

```go
for {
	transport, rule, ruleIndex = r.matchDNS(ctx, rules, true, ruleIndex, isAddressQuery(message), &dnsOptions)
	...
	response, err := r.client.Exchange(dnsCtx, transport, message, ..., responseCheck)
	if responseCheck != nil && rejected {
		continue   // 这条规则的响应不满足条件，问下一条
	}
	return response, transport, err
}
```

新引擎 `walkDNSRules` 则是状态机：它可以在某条规则上「挂起」（比如 `evaluate` 需要先完成一次子查询），等结果回来再 `resumeExchangeWithRules`。这也是 v1.14 新增 `evaluate` 这类「基于响应做决策」能力的基础。日常配置里绝大多数规则都落在 legacy 分支，读源码时先看 `exchangeLegacy` 就够了。

### 五、缓存：key 里到底有什么

`dns/client.go` 的缓存键有四部分：

```go
type dnsCacheKey struct {
	dns.Question      // 域名 + 类型 + 类
	transportTag string // 哪台服务器答的
	clientSubnet netip.Prefix // ECS 子网
	environment  uint64 // 网络环境哈希
}
```

为什么要这么细？

- **服务器 tag**：`dns.rules` 让 `a.test` 走上游 A、`b.test` 走上游 B。如果只按域名缓存，同一域名换服务器就串味了。
- **客户端子网**：带 ECS 的应答是按网段定制的，不同子网答案不同。
- **环境哈希**：`environmentHash` 把网络环境（默认网卡、网关等）和服务器自己声明的 environment 一起做 FNV 哈希。切换 Wi-Fi、换网卡后缓存自动失效，避免拿着上一个网络的解析结果去拨号。

TTL 处理在 `computeTimeToLive` / `normalizeTTL`：取响应中所有记录的最小 TTL，负缓存（NXDOMAIN 等）用 SOA 的 minimum。`disable_expire` 让条目永不过期；`optimistic` 更激进——过期后先把旧答案返回，同时后台发起刷新：

```go
func (c *Client) backgroundRefreshDNS(transport adapter.DNSTransport, key dnsCacheKey, ...)
```

持久化不在 DNS 模块里，而在 `experimental.cache_file`：`store_dns` 让缓存跨进程存活，`store_rdrc` 存反向映射，`store_fakeip` 存 fake-ip 表。DNS 客户端只通过 `adapter.DNSCacheStore` 接口读写，于是「内存缓存」和「磁盘缓存」是同一套逻辑的两个后端。

### 六、fake-ip：分配、反查与持久化

这张图按顺序展示 fake-ip 地址回到路由层后如何反查成域名，以及映射缺失时在哪个环节失败。

```mermaid
sequenceDiagram
    participant C as 客户端
    participant R as 路由层 prepareMatchMetadata
    participant S as fakeip Store
    participant G as 规则引擎
    participant O as 出站
    C->>R: 连接 198.18.0.2:18080
    R->>S: Lookup(198.18.0.2)
    alt 映射存在
        S-->>R: 返回域名 fake.test
        R->>R: destination 改写为 fake.test:18080，FakeIP=true，保留 OriginDestination
        R->>G: 以域名进入规则匹配
        G->>O: domain 规则命中，按动作拨号
    else 映射缺失
        S-->>R: 未加载
        Note over R: 失败并返回 missing fakeip record 错误，连接中止
    end
```

fakeip 服务器的 `Exchange` 只接受 A/AAAA：

```go
if question.Qtype != mDNS.TypeA && question.Qtype != mDNS.TypeAAAA {
	return nil, E.New("only IP queries are supported by fakeip")
}
address, err := t.store.Create(domain, question.Qtype == mDNS.TypeAAAA)
return dns.FixedResponse(message.Id, question, []netip.Addr{address}, C.DefaultDNSTTL), nil
```

`C.DefaultDNSTTL` 是 600 秒。分配是顺序的：

```go
if s.inet4Range.IsValid() {
	s.inet4Current = s.inet4Range.Addr().Next()   // Start 时
}
...
nextAddress := s.inet4Current.Next()               // Create 时再 +1
```

所以 `198.18.0.0/15` 的第一个分配地址是 `198.18.0.2`（实测一致），到段尾回绕到 `.0.2` 重新开始。同一个域名再次查询会命中 `FakeIPLoadDomain`，拿到同一个地址——**fake-ip 对域名是稳定的，对「第几个来问」才敏感**。

真正的魔法发生在路由层。`prepareMatchMetadata` 在匹配规则之前执行：

```go
if metadata.Destination.Addr.IsValid() && r.dnsTransport.FakeIP() != nil &&
	r.dnsTransport.FakeIP().Store().Contains(metadata.Destination.Addr) {
	domain, loaded := r.dnsTransport.FakeIP().Store().Lookup(metadata.Destination.Addr)
	if !loaded {
		return E.New("missing fakeip record, try enable `experimental.cache_file`")
	}
	metadata.OriginDestination = metadata.Destination
	metadata.Destination = M.Socksaddr{Fqdn: domain, Port: metadata.Destination.Port}
	metadata.FakeIP = true
}
```

三个后果：

1. **domain 规则能匹配假 IP 连接**——规则引擎看到的是域名，不是 `198.18.x.x`。
2. **出站拿到的是域名**，直连出站要自己再解析一次；代理出站则把域名直接发走（远端解析）。
3. **映射是易失的**：store 默认是内存实现，进程重启后 `198.18.0.2` 就查不到了，连接直接报 `missing fakeip record`。要跨重启保留，必须开 `cache_file.store_fakeip`。

实测里这个坑非常直观：前一个实例分配了 `198.18.0.2`，重启后拿同一个 IP 去连，日志立刻是 `missing fakeip record`；重新查询一次 `fake.test` 后同样的 IP 就能用了。

### 七、strategy 与并发查询

`Lookup` 先决定策略：

```go
func (r *Router) resolveLookupStrategy(options adapter.DNSQueryOptions) C.DomainStrategy {
	if options.LookupStrategy != C.DomainStrategyAsIS { return options.LookupStrategy }
	if options.Strategy != C.DomainStrategyAsIS { return options.Strategy }
	return r.defaultDomainStrategy
}
```

优先级是「调用方指定 > 规则动作指定 > `dns.strategy`」。三种取值的实际行为：

| strategy | 发出的查询 | 结果 |
| --- | --- | --- |
| `ipv4_only` | 只发 A | 只用 IPv4 |
| `ipv6_only` | 只发 AAAA | 只用 IPv6 |
| `prefer_ipv4` | A 与 AAAA **并发** | 都有则 v4 优先 |
| `prefer_ipv6` | A 与 AAAA **并发** | 都有则 v6 优先 |

并发部分用 `task.Group` 同时跑两个 `lookupWithRulesType`，最后 `sortAddresses` 合并。实测 `prefer_ipv4` 时上游一次收到 `type=1` 和 `type=28` 两条查询，`ipv4_only` 时只有 `type=1`。

`ipv4_only` 不只是「过滤结果」，它**根本不发 AAAA**——这对减少无谓查询、绕开某些只支持 v4 的上游很有用。

### 八、与 mihomo 对照

| | mihomo | sing-box v1.14.3 |
| --- | --- | --- |
| 配置形态 | `dns.nameserver` + `fallback` + `proxy-server-nameserver` 三段 | `dns.servers` 一种列表，靠 `rules` 分流 |
| 规则 | `nameserver-policy`（域名→服务器） | `dns.rules` 完整规则引擎（域名/IP/端口/进程/rule_set） |
| fake-ip | `enhanced-mode: fake-ip` + `fake-ip-range` + `fake-ip-filter` | `type: fakeip` 服务器 + `dns.rules` 控制哪些域名进池 |
| fake-ip 持久化 | 内存，重启重置 | 可选 `cache_file.store_fakeip` |
| 缓存 | 内存 + `cache_file` 持久化 | 内存/磁盘两后端，键含 ECS 与环境哈希 |
| 反查还原 | fake-ip 池反查域名，改写 metadata | 同样在路由前置步骤改写 destination，额外保留 `OriginDestination` |
| 上游协议 | UDP/TCP/DoH/DoT/QUIC | 同一组，另有 `hosts` / `dhcp` / `mdns` / `local` |
| 双栈策略 | `ipv4-prefer` 等 | `strategy: prefer_ipv4` 等 |

概念能一一对上，但 sing-box 把「哪个域名走哪个上游」完全统一进了规则引擎，表达能力更强，代价是配置更啰嗦；mihomo 的 `nameserver-policy` 更短平快。

### 九、排错表

| 现象 | 可能原因 | 定位方法 |
| --- | --- | --- |
| 启动报 `legacy DNS server formats are deprecated … removed in 1.14.0` | 还在用 `address` 简写 | 改成 `type` + `server`/`server_port` |
| 报 `legacy DNS fakeip options … removed in 1.14.0` | 还在用顶层 `dns.fakeip` | 改成 `type: fakeip` 服务器 + 规则 |
| `check` 过、`run` 报 `default DNS server not found: x` | `dns.final` 写了不存在的 tag | 核对 `servers[].tag` |
| 日志 `transport not found: x` 后仍返回结果 | 规则里的 `server` 写错，运行时跳过该规则落到 final | `check` 不校验这个引用，看 debug 日志 |
| 报 `default server cannot be fakeip` | `dns.final` 指向了 fakeip 服务器 | 换一台真实解析器做 final |
| 报 `multiple fakeip server are not supported` | 配了两台 `type: fakeip` | 只保留一台 |
| 假 IP 连接报 `missing fakeip record, try enable experimental.cache_file` | 映射在内存里，进程重启后丢了 | 重新查询域名，或开 `cache_file.store_fakeip` |
| DNS 规则完全没生效 | 流量没命中 `hijack-dns`，被当成普通 UDP 发走了 | 加 `{"port":53,"action":"hijack-dns"}`，看是否出现 `dns: exchange` 日志 |
| 域名规则匹配不到假 IP 连接 | 目的地址不在 fakeip 段 / 不是由本实例分配 | 看是否打印 `found fakeip domain` |
| 改了上游但答案没变 | 缓存命中 | 看 `dns: cached …`，或临时 `disable_cache: true` |

## 实测记录

### 一、实验拓扑

```text
  probe7.py ── SOCKS5 UDP ASSOCIATE ──> mixed 入站 127.0.0.1:18510
                                            │
                                            └─ route.rules: port 53 → hijack-dns
                                                    │
                                                    ▼
                                              dns.router
                                    ┌───────────────┼───────────────┐
                              stub.test         fake.test       blocked.test
                                    │               │               │
                            udp 127.0.0.1:15353  fakeip 池      reject
                              （dnsstub.py）    198.18.0.0/15
```

核心配置：

```json
{
  "dns": {
    "servers": [
      { "type": "udp", "tag": "stub", "server": "127.0.0.1", "server_port": 15353 },
      { "type": "fakeip", "tag": "fakeip", "inet4_range": "198.18.0.0/15" },
      { "type": "local", "tag": "local" }
    ],
    "rules": [
      { "domain_suffix": ["stub.test"],    "server": "stub" },
      { "domain_suffix": ["fake.test"],    "server": "fakeip" },
      { "domain": ["blocked.test"],        "action": "reject" }
    ],
    "final": "local",
    "strategy": "ipv4_only"
  },
  "route": {
    "rules": [
      { "port": 53, "action": "hijack-dns" },
      { "domain_suffix": ["fake.test"], "outbound": "alt", "override_address": "127.0.0.1" },
      { "domain": ["blocked.test"], "action": "reject" }
    ],
    "final": "d",
    "default_domain_resolver": { "server": "stub" }
  }
}
```

### 二、按规则分流：三种结果

通过 SOCKS5 UDP 把 DNS 报文发到 `1.1.1.1:53`，由 `hijack-dns` 截下来：

```text
$ python3 probe7.py query stub.test
stub.test rcode=0 answers=['127.0.0.1']

$ python3 probe7.py query fake.test
fake.test rcode=0 answers=['198.18.0.2']

$ python3 probe7.py query blocked.test
blocked.test rcode=5 answers=[]
```

对应的 debug 日志：

```text
dns: exchange stub.test. IN A
dns: match[0] domain_suffix=stub.test => route(stub)
dns: exchanged A stub.test. 60 IN A 127.0.0.1

dns: exchange fake.test. IN A
dns: match[1] domain_suffix=fake.test => route(fakeip)
dns: exchanged A fake.test. 600 IN A 198.18.0.2

dns: exchange blocked.test. IN A
dns: match[2] domain=blocked.test => reject
```

三行 `match[i]` 精确对应配置里规则的下标，`route(...)` 括号里是选中的服务器 tag。TTL 也印证了两条路径的差别：stub 回的是自己写死的 60，fakeip 回的是常量 `C.DefaultDNSTTL = 600`。reject 默认回 `REFUSED`（rcode 5），客户端拿到的是「明确被拒」而不是超时。

### 三、缓存：第二次查询不再打上游

连查两次 `stub.test`，`dnsstub.py` 的终端只打印一行 `query name=stub.test type=1`，第二次没有新行；sing-box 侧日志变成：

```text
dns: cached stub.test NOERROR 59
```

`59` 是剩余 TTL（60 秒减去间隔）。缓存命中时 `match[i]` 那行也不再出现——**缓存查找在规则匹配之前**，命中就直接返回，连规则都不走。这一点很关键：改了 `dns.rules` 后旧答案仍然生效，直到 TTL 到期或重启。

### 四、fake-ip 回程：假 IP 如何变回域名

```text
$ curl -x socks5h://127.0.0.1:18510 http://fake.test:18080/ -s -o /dev/null -w '%{http_code}\n'
200
```

日志按顺序：

```text
inbound/mixed[in]: inbound connection to fake.test:18080
route: found fakeip domain: fake.test
route: match[1] domain_suffix=fake.test => route(alt,override-address=127.0.0.1)
outbound/direct[alt]: outbound connection to 127.0.0.1:18080
```

注意 `curl` 走的是 `socks5h`（域名交给代理解析）。此时客户端并没有查过 fake-ip——sing-box 在路由前先对 `fake.test` 做了一次内部解析，拿到 `198.18.0.2`，再在 `prepareMatchMetadata` 里反查回 `fake.test`。整条链是：

1. `Lookup(fake.test)` → fakeip 服务器 → `198.18.0.2`
2. 目的地址落在 `198.18.0.0/15` 内 → `Store().Lookup(198.18.0.2)` → `fake.test`
3. `destination` 改写成 `fake.test:18080`，`FakeIP=true`，`OriginDestination=198.18.0.2:18080`
4. domain 规则命中，`override_address` 把实际拨号目标改成 `127.0.0.1:18080`

第 3 步之后，规则引擎看到的已经是域名；第 4 步的 `override_address` 是路由动作的能力（见阶段 5），和 DNS 无关，这里只是为了把实验流量导到本地 HTTP 服务。

### 五、重启即失效：fake-ip 的内存 store

把 sing-box 停掉再起，直接拿旧的 `198.18.0.2` 去连（用 `curl --resolve` 或让客户端的 DNS 缓存返回旧值），日志是：

```text
route: missing fakeip record, try enable `experimental.cache_file`
```

重新查询一次 `fake.test`，又分配回 `198.18.0.2`（顺序分配，池子是空的，第一个域名仍然拿 `.0.2`），连接立刻恢复。这验证了两件事：**分配的确定性来自「谁先来」而不是域名哈希**；**没有 `cache_file.store_fakeip` 时映射不落盘**。

### 六、strategy 的实际查询行为

`dnsstub.py` 会打印每次收到的 `type`：

| `dns.strategy` | stub 侧收到的查询 | 说明 |
| --- | --- | --- |
| `ipv4_only` | `type=1` | 完全不发 AAAA |
| `prefer_ipv4` | `type=1`、`type=28` | 并发两条 |
| `ipv6_only` | `type=28` | 完全不发 A |

`prefer_ipv4` 时两条查询几乎同时到达，说明是 `task.Group` 并发而非串行回退。

### 七、配置校验的边界

| 配置写法 | `sing-box check` | 实际运行 |
| --- | --- | --- |
| `final: "nope"`（不存在的 tag） | 通过 | `start service: initialize dns-transport: default DNS server not found: nope` |
| 规则里 `server: "nope"` | 通过 | 日志 `dns: transport not found: nope`，该规则被跳过，落到 final |
| 两台 `type: fakeip` | 失败 | `initialize DNS server[2]: multiple fakeip server are not supported` |
| `final: "fakeip"` | 失败 | `initialize DNS server[0]: default server cannot be fakeip` |
| 旧式 `address: "8.8.8.8"` | 失败 | `legacy DNS server formats are deprecated and removed in sing-box 1.14.0` |

前两行是重点：**跨对象的 tag 引用在 `check` 阶段不校验**，只能等 `Start` 装配时才暴露；`server` 写错甚至不是启动错误，而是运行时静默降级。排查「规则好像没生效」时，先 grep 日志里的 `transport not found`。

## 自测题

1. 为什么 `dns.final` 不允许指向 `type: fakeip` 的服务器，而 `dns.rules` 里却可以把域名 route 到 fakeip？
2. 一条 DNS 查询在什么条件下才**不会**进入 `dns.rules`？举出两种流量形态并说明各自卡在哪一层。
3. 缓存键里为什么需要「服务器 tag」这一维？只用域名+类型会出什么错？
4. fake-ip 分配的第二个域名拿到什么地址？如果先问 `a.test` 再问 `b.test`，然后重启进程，`a.test` 会拿到什么？
5. 客户端设 `strategy: ipv4_only` 和一个 SOCKS5 客户端自己只发 A 查询，两者在「AAAA 流量是否产生」上的区别是什么？分别作用在哪一层？

## 参考资料

- sing-box 官方文档：DNS <https://sing-box.sagonthera.com/configuration/dns/>
- sing-box 官方文档：DNS server <https://sing-box.sagonthera.com/configuration/dns/server/>
- sing-box 官方文档：DNS rules <https://sing-box.sagonthera.com/configuration/dns/rule/>
- sing-box 迁移指南（1.14 的 DNS 变更）<https://sing-box.sagonthera.com/migration/>
- 源码：`dns/router.go`、`dns/client.go`、`dns/transport_manager.go`、`dns/transport/fakeip/{fakeip,store}.go`、`option/dns.go`、`option/rule_dns.go`、`option/rule_action.go`、`route/route.go` 的 `prepareMatchMetadata`
- 同系列笔记：[阶段 5 路由](2026-10-23-sing-box阶段5-路由-规则字段分组的与或语义-逻辑规则与三种rule_set-动作终结性与final兜底.md)、[阶段 6 出站与协议](2026-10-23-sing-box阶段6-出站-direct与block与trojan全链路-56字节key握手-UDP帧格式与fallback抗探测.md)
- mihomo 侧对照：[DNS 模块与 fake-ip：中间件链与双上游并发和 fake-ip 池反查还原](../clash/2026-10-22-DNS模块与fake-ip-中间件链与双上游并发和fake-ip池反查还原.md)
