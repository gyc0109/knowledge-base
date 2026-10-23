---
title: sing-box 阶段 3 核心抽象：Inbound/Outbound/Router/Rule 四组接口、InboundContext 字段全景与 mihomo Metadata 逐项对照
date: 2026-10-23
category: tech/proxy/sing-box
tags: [sing-box, 源码阅读, 接口设计, InboundContext, Go]
status: resolved
---

## 问题

阶段 2 把一条连接的链路走通了，但沿途出现的接口很多：`Inbound`、`Outbound`、`Router`、`ConnectionRouterEx`、`Rule`、`RuleAction`、`Lifecycle`、`ConnectionHandler`、`ConnectionTracker`……哪些是主干、哪些只是可选能力？

还有一个更实际的问题：`InboundContext` 有六十多个字段，一条普通 HTTP 连接到底填了哪些、是谁填的？它和 mihomo 的 `C.Metadata`（28 个字段）该怎么对上？

## 结论

主干是四组接口，都定义在 `adapter/` 根层：

| 接口 | 定义 | 职责 | 关键点 |
| --- | --- | --- | --- |
| `Inbound` | `Lifecycle` + `Type()` + `Tag()` | 描述一个入站；**不包含收连接的方法** | 收连接是可选能力 `ConnectionHandler`，由 `TCPInjectableInbound` 组合 |
| `Outbound` | `Type/Tag/Network/Dependencies` + `N.Dialer` | 描述一个出站，本质是**拨号器** | 只负责建连，双向 relay 由 `ConnectionManager` 做 |
| `Router` | `Lifecycle` + `ConnectionRouterEx` + `PreMatch` + DNS 劫持 + `Rules/RuleSet` + tracker | 匹配规则、选出站、观测切面 | 同时服务 TCP、UDP、TUN 三条入口 |
| `Rule` | `HeadlessRule`（`Match`/`String`）+ `Lifecycle` + `Type` + `Action` | 描述「条件」，动作单独成 `RuleAction` | 动作分终结性与非终结性，用 `IsFinalAction` 区分 |

`InboundContext` 是贯穿全链路的「连接单据」，字段按**谁填**分组：

| 来源 | 字段 |
| --- | --- |
| listener / 入站 | `Inbound`、`InboundType`、`Source`、`Destination`、`OriginDestination`、`Network` |
| 协议层 | `Destination`（覆盖）、`User` |
| 嗅探动作 | `Protocol`、`Domain`、`Client`、`SniffContext`、`SnifferNames`、`SniffError` |
| 路由与规则 | `RouteRule`、`RouteOutbound`、各类 `*Match` 缓存、`NetworkStrategy`/`NetworkType`/`Fallback*` |
| DNS / fake-ip | `FakeIP`、`DNSResponse`、`NamedDNSResponses`、`QueryType`、`DestinationAddresses` |
| 拨号选项 | `UDPConnect`、`UDPTimeout`、`TLSFragment`、`TLSRecordFragment`、`TLSSpoof`、`UDPDisableDomainUnmapping` |

和 mihomo 的对应关系可以一句话概括：**mihomo 的 `Metadata` 用方法表达语义（`String()`/`Pure()`/`Resolved()`），sing-box 的 `InboundContext` 用字段缓存 + 显式 helper 表达**；`ProxyAdapter` 的组解包在 sing-box 里没有统一接口，由 group 类 outbound 自己在 `DialContext` 里递归。

## 详细分析

### 一、Inbound：最小接口 + 可选能力

```go
type Inbound interface {
	Lifecycle
	Type() string
	Tag() string
}

type TCPInjectableInbound interface {
	Inbound
	ConnectionHandler      // NewConnection(ctx, conn, metadata, onClose)
}
```

设计意图很清楚：**「是一个入站」和「能接收任意连接」是两件事**。

- `tun` 入站不实现 `NewConnection`——它的连接来自 IP 包，走的是 `NewPacket` / TUN 自己的回调；
- `mixed`、`socks`、`http` 实现 `TCPInjectableInbound`，所以既可以被 listener 直接调用，也可以被别的入站通过 `detour` 注入（阶段 2 的 `routeConnection` 第一分支）；
- 编译期断言写在文件顶部，例如 `protocol/mixed/inbound.go` 的 `var _ adapter.TCPInjectableInbound = (*Inbound)(nil)`。

这种「小接口 + 可选组合」在 sing-box 里到处都是：`UDPInjectableInbound`、`OutboundWithPreferredRoutes`、`OutboundWithMultiplex`、`FlowOutbound`。新增能力时只加组合接口，不改主接口，已有实现不受影响——这是它比 mihomo 的巨型 `constant.Adapter` 更容易扩展的原因。

### 二、Outbound：本质是拨号器

```go
type Outbound interface {
	Type() string
	Tag() string
	Network() []string          // tcp / udp / icmp
	Dependencies() []string     // detour 等依赖，用于引用关系
	N.Dialer                    // DialContext(ctx, network, destination) / ListenPacket(...)
}
```

三个容易误解的点：

1. **`Outbound` 没有 `NewConnection`**。它只负责「怎么拨通上游」，拨通后的双向拷贝、超时、关闭通知都在 `route/conn.go` 的 `ConnectionManager`。所以写一个自定义出站只需要实现拨号，不需要管 relay。
2. **`Network()` 决定可用性**：`routeConnection` 里会检查 `common.Contains(selectedOutbound.Network(), "tcp")`，不支持就直接报 `TCP is not supported by outbound: xxx`。`block` 出站正是靠这个机制拒绝流量。
3. **组也是 outbound**：`selector` / `urltest` 实现 `DialContext` 时先挑成员，再把拨号委托过去；mihomo 的 `ProxyAdapter.Unwrap` 在 sing-box 里没有对应抽象，是各组的内部实现细节。

`FlowOutbound` 是 TUN 专用扩展（`tun.Port` + `PreMatchFlow`），让直连出站的 ICMP 端口能参与 TUN 的 flow 转发，阶段 10 再展开。

### 三、Router：五件事装在一个接口里

```go
type Router interface {
	Lifecycle
	ConnectionRouter          // RouteConnection / RoutePacketConnection（已废弃）
	ConnectionRouterEx        // 带 onClose 的版本，实际在用
	PreMatch(metadata InboundContext, firstPacket []byte) PreMatchResult
	HijackDNSPacket(ctx context.Context, payload []byte, writer N.PacketWriter, metadata InboundContext)
	RuleSet(tag string) (RuleSet, bool)
	Rules() []Rule
	NeedFindProcess() bool
	NeedFindNeighbor() bool
	NeighborResolver() NeighborResolver
	AppendTracker(tracker ConnectionTracker)
	ResetNetwork()
}
```

按用途分五类：

| 类别 | 方法 | 谁用 |
| --- | --- | --- |
| 连接路由 | `RouteConnectionEx` / `RoutePacketConnectionEx` | 所有流式入站 |
| TUN 预匹配 | `PreMatch` + `JudgeFlow` | TUN 的 flow 直通（如 ICMP） |
| DNS 劫持 | `HijackDNSPacket` / `hijackDNSStream` | TUN、redirect 入站 |
| 规则集 | `RuleSet`、`Rules`、`NeedFindProcess`、`NeedFindNeighbor` | rule-set、进程/邻居匹配 |
| 观测 | `AppendTracker` | trafficcontrol、clash-api、v2ray-api 统计 |

`ConnectionRouter` 不带 `onClose`，已经标记 `Deprecated`；`ConnectionRouterEx` 才带关闭回调，`N.CloseOnHandshakeFailure` 依赖它通知入站「握手失败」。保留两套是为了兼容旧实现，新代码一律用 Ex 版本。

### 四、Rule 与 RuleAction：把「条件」和「动作」拆开

```go
type HeadlessRule interface {
	Match(metadata *InboundContext) bool
	String() string
}

type Rule interface {
	HeadlessRule
	SimpleLifecycle
	Type() string
	Action() RuleAction
}

type RuleAction interface {
	Type() string
	String() string
}
```

和 mihomo 最大的区别：mihomo 的 `Rule.Match` 返回 `(bool, string)`，第二个值就是出站名——「匹配」和「去哪」绑在一起。sing-box 把它们拆成两个对象，带来三个能力：

- **非终结动作**：`sniff`、`resolve`、`evaluate` 只补充 metadata，匹配继续往下走；`IsFinalAction()` 明确区分：
  ```go
  func IsFinalAction(action RuleAction) bool {
  	switch action.Type() {
  	case C.RuleActionTypeSniff, C.RuleActionTypeResolve, C.RuleActionTypeEvaluate:
  		return false
  	default:
  		return true
  	}
  }
  ```
- **动作可复用**：同一种 `route` 动作可以带不同的 rewrite 选项（override_address、override_port、TLS fragment 等），匹配条件不需要重复写。
- **规则可嵌套**：`type: logical` 的规则内部再引用其它规则，条件表达式化——这是阶段 5 的内容。

`SimpleLifecycle`（`Start`/`Close`）出现在 `Rule` 上，是因为 rule-set 可能需要加载外部资源（远程规则集、MMDB），规则本身也有生命周期。

### 五、InboundContext：字段全景与「谁填的」

在 `routeConnection` 入口插一行日志打印整个结构体（临时插桩，跑完已还原）：

```go
metadata.Network = N.NetworkTCP
r.logger.WarnContext(ctx, "INSTRUMENT ", fmt.Sprintf("%+v", metadata))
```

一条 `curl -x http://127.0.0.1:17896 http://example.com` 的结果（只保留非空字段和关键零值）：

```text
Inbound:mixed-in  InboundType:mixed  Network:tcp
Source:127.0.0.1:53290  Destination:example.com:80
OriginDestination:127.0.0.1:17896
RouteOriginalDestination::0
UDPDisableDomainUnmapping:false  UDPConnect:false  UDPTimeout:0s
TLSFragment:false  TLSRecordFragment:false  TLSSpoof:  TLSSpoofMethod:wrong-sequence
NetworkStrategy:<nil>  NetworkType:[]  FallbackNetworkType:[]  FallbackDelay:0s
DestinationAddresses:[]  DNSResponse:<nil>  NamedDNSResponses:map[]
FakeIP:false  PreMatch:false
IPVersion:0  User:  Outbound:  RouteRule:  RouteOutbound:  Protocol:  Domain:
```

逐项读：

| 字段 | 值 | 谁填的 | 含义 |
| --- | --- | --- | --- |
| `Inbound` / `InboundType` | `mixed-in` / `mixed` | `mixed.newUserConnection` | 入站 tag 与类型 |
| `Network` | `tcp` | `routeConnection` 强制设置 | 网络类型，UDP 走另一条入口 |
| `Source` | `127.0.0.1:53290` | listener 的 `Accept` | 客户端地址 |
| `Destination` | `example.com:80` | HTTP 协议层 | 目标，域名不做预解析 |
| `OriginDestination` | `127.0.0.1:17896` | listener | 连接在本机落地时的地址；透明代理场景用来还原原始目的 |
| `RouteOriginalDestination` | `:0`（无效） | 规则 override 时才填 | 被改写前的目标 |
| `Protocol` / `Domain` | 空 | 只在 `sniff` 动作执行后填 | 嗅探结果 |
| `FakeIP` | false | `prepareMatchMetadata` 反查命中才置 true | 目的地址是否来自 fake-ip 池 |
| `RouteRule` / `RouteOutbound` | 空 | 匹配完成后填（本行日志在匹配前） | 命中规则的描述与出站 tag |

两个内存/并发上的细节：

- **`InboundContext` 是值类型，按值传递**。`WithContext` 存指针、`ExtendContext` 返回副本，所以在子协程里改字段不会串到别的连接；listener 复用同一个局部变量也不会出问题（复制发生在进入协议层时）。
- **规则缓存字段（`*Match`）用 `ResetRuleCache()` 每条规则前清空**，避免上一条规则算过的 CIDR 结论影响下一条。这类字段是性能优化，不是业务语义。

### 六、和 mihomo 三件套逐项对照

| sing-box | mihomo | 差异 |
| --- | --- | --- |
| `Inbound` + `ConnectionHandler` | `constant.Adapter`（Inbound） | sing-box 拆成小接口，收连接是可选能力 |
| `Outbound`（`N.Dialer`） | `constant.ProxyAdapter`（`DialContext`/`ListenPacketContext`/`Unwrap`） | mihomo 的 `Unwrap` 是接口方法，sing-box 无对应，组内部自己解 |
| `Router` | `tunnel.Tunnel` + `Dispatcher` | sing-box 把规则、tracker、DNS 劫持都收进 Router；mihomo 分散在 tunnel/hub |
| `Rule` + `RuleAction` | `C.Rule`（`Match` 返回出站名） | sing-box 条件与动作分离，支持非终结动作与嵌套逻辑 |
| `InboundContext`（60+ 字段） | `C.Metadata`（28 字段） | sing-box 字段更多，含 DNS 响应、规则缓存、拨号选项 |
| `RuleSet` | `provider.RuleProvider` | 都是「外部规则集合」，sing-box 多了引用计数 `IncRef/DecRef` |
| `ConnectionTracker` | `statistic.Manager` / `tunnel` 里的 hook | 都是观测切面，sing-box 只有一个接口方法 |
| `Lifecycle.Start(stage, scope)` | 无统一生命周期 | sing-box 所有组件（含 Rule/RuleSet）统一四阶段启动 |

语义上的区别最值得记住：**mihomo 的 Metadata 是可变单据 + 富方法，sing-box 的 InboundContext 是可变单据 + 纯字段**。所以 sing-box 里很多判断写成外部函数（如 `adapter.JudgeFlow`、`dialer.DialSerialNetwork`），而不是方法。

### 七、抽象如何决定扩展方式

新增一个入站/出站要做的事，从接口就能推出来：

```go
// 1. 定义选项结构体（option/）
type FooInboundOptions struct { ListenOptions; /* … */ }

// 2. 实现 Inbound（或 TCPInjectableInbound）
type Inbound struct {
	inbound.Adapter           // 提供 Type()/Tag()
	router adapter.ConnectionRouterEx
}
func (h *Inbound) Start(stage adapter.StartStage, scope *adapter.Scope) error { /* 绑端口 */ }
func (h *Inbound) NewConnection(ctx context.Context, conn net.Conn, metadata adapter.InboundContext, onClose N.CloseHandlerFunc) { /* … */ }

// 3. 注册到 registry（protocol/foo/inbound.go）
func RegisterInbound(registry *inbound.Registry) {
	inbound.Register[option.FooInboundOptions](registry, "foo", NewInbound)
}

// 4. 在 include/registry.go 的 InboundRegistry() 里调用
```

第 3 步的 `Register` 同时登记了选项构造函数和实例构造函数：前者供解码期 `type → 结构体`，后者供 `box.New` 时 `type → 实例`。这就是阶段 1 那条「注册表在 context 里」的抽象落到代码上的样子。

## 实测记录

2026-10-23，sing-box v1.14.3（`-tags with_gvisor`），Go 1.27.1 / linux amd64：

- 在 `route/route.go` 的 `routeConnection` 中临时插入 `fmt.Sprintf("%+v", metadata)` 日志，重新编译并跑一条 HTTP 代理连接，得到的 `InboundContext` 关键字段：`Inbound:mixed-in`、`InboundType:mixed`、`Network:tcp`、`Source:127.0.0.1:53290`、`Destination:example.com:80`、`OriginDestination:127.0.0.1:17896`、`RouteOriginalDestination::0`、`FakeIP:false`、`Protocol` 与 `Domain` 为空、`RouteRule`/`RouteOutbound` 为空（日志位于匹配之前）
- 同一连接此前的 info/debug 日志显示匹配结果为 `match[0] domain=example.com => route(direct)`，但 `RouteRule`/`RouteOutbound` 是在匹配之后才写回 metadata 的
- 插桩后 `git status --porcelain` 无输出（`route/route.go` 已还原），源码副本保持与 tag 一致
- 编译期断言 `var _ adapter.TCPInjectableInbound = (*Inbound)(nil)` 在 `protocol/mixed/inbound.go` 中存在；`protocol/tun/inbound.go` 没有该断言，TUN 不使用 `NewConnection`

## 自测题

1. 为什么 `Inbound` 接口不含 `NewConnection`？`detour` 功能依赖的是哪个组合接口？
2. `Outbound` 只实现 `DialContext` 就够了，双向 relay 由谁完成？这个拆分对比 mihomo 的 `ProxyAdapter` 有什么好处？
3. `RuleAction` 里哪些动作是非终结的？`IsFinalAction` 用在哪里、为什么需要区分？
4. 一条 HTTP 代理连接的 `InboundContext.Destination` 是谁填的？`OriginDestination` 又是什么，什么时候和 `Destination` 不同？
5. mihomo 的 `ProxyAdapter.Unwrap` 在 sing-box 里对应什么？为什么没有做成接口方法？

## 参考资料

- 源码工作区与学习路线：`tech/proxy/sing-box/README.md`
- 上一阶段：[sing-box 阶段 2 一条连接的生命周期](2026-10-23-sing-box阶段2-一条连接的生命周期-从Accept到relay的八步链路与连接ID日志.md)
- Clash 侧对应阶段：[mihomo 三个核心接口验证：Metadata 全字段、RuleMatchHelper 的惰性 DNS、ProxyAdapter 的 Unwrap 组解包](../clash/2026-10-22-mihomo三个核心接口读懂-Metadata与Rule和ProxyAdapter及RuleMatchHelper惰性设计.md)
- 接口定义：`adapter/inbound.go`、`adapter/outbound.go`、`adapter/router.go`、`adapter/rule.go`、`adapter/handler.go`、`adapter/lifecycle.go`
- 注册机制：`adapter/inbound/registry.go`、`include/registry.go`
