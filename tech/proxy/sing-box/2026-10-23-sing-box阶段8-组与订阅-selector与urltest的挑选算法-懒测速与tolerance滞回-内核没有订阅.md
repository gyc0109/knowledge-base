---
title: sing-box 阶段 8 组与订阅：selector 与 urltest 的挑选算法、懒启动测速与 tolerance 滞回、内核里没有「订阅」这件事
date: 2026-10-23
category: tech/proxy/sing-box
tags: [sing-box, 源码阅读, 策略组, urltest, 订阅]
status: resolved
---

## 问题

阶段 6 把单个出站讲完了，阶段 7 解决了「目的地是域名」。剩下的问题是「多个节点之间怎么选」：

- `selector` 和 `urltest` 都不是协议，为什么可以写在 `outbounds` 数组里？它们和普通出站是什么关系？
- `selector` 的初始选中项到底是哪个？`default`、缓存、第一个成员三者的优先级怎么排？
- `urltest` 多久测一次？为什么刚启动测过一次之后就再也不测了？`interval` 和 `idle_timeout` 各管什么？
- `tolerance` 具体拦的是什么？为什么两个节点差 9ms 却不切换，差 3 秒才切？
- 组的 `now` 显示的是成员，但如果成员本身又是一个组，延迟记录挂在谁头上？
- **sing-box 内核到底支不支持订阅 / provider？** 为什么网上很多 sing-box 教程里能看到订阅，而配置文档里找不到？

## 结论

- **组就是出站**。`selector` / `urltest` 和 `direct`、`trojan` 一样走 `outbound.Register` 注册，同样是 `adapter.Outbound`。路由规则、`route.final`、DNS 的 `detour` 都可以直接指向组，不需要任何特殊语法。
- **只有两种组**：`selector`（手动选）和 `urltest`（按延迟自动选）。mihomo 的 `fallback`、`load-balance`、`relay` 在 sing-box 内核里没有对应类型。
- **`selector` 的初始选择顺序是**：`cache_file` 里存的上次选择 → `default` 字段 → `outbounds[0]`。缓存优先于 `default`，这是刻意的：重启后要回到用户上次手动选的节点，而不是回到配置文件里的默认值。
- **手动切换的副作用有三件**：写回 `cache_file`（如果启用）、中断现有连接（仅当 `interrupt_exist_connections: true`）、通知延迟历史更新。重复选中同一个成员不会触发这三件事。
- **`urltest` 的测速是「懒」的**：启动时跑一次，之后只有**有连接真正用了这个组**才启动定时器（`Touch()`），定时器在超过 `idle_timeout`（默认 30 分钟）没有流量后自己停掉。没有流量就没有周期测速。
- **`tolerance`（默认 50ms）是滞回区间**：当前节点的延迟必须比候选节点慢出超过 tolerance，才允许切换；否则保持不动。这防止两个延迟接近的节点来回抖动。
- **`urltest` 的 TCP 和 UDP 分开选**（`selectedOutboundTCP` / `selectedOutboundUDP`），因为有的成员不支持 UDP。延迟历史以 **`RealTag`** 为键——嵌套组会被一直解到最底层的真实节点，所以内层组的延迟和顶层组看到的是同一份数据。
- **内核 v1.14.3 没有任何「订阅 / provider」实现**：顶层写 `providers` 直接是 `unknown field`；Clash API 的 `/providers/proxies` 是写死的空壳；从 v1.10 到 v1.14 的源码里都不存在 provider 包。订阅是**官方客户端在内核之外**完成的事情：拉订阅、解析、生成完整 config，再交给内核。内核里唯一会远程拉取的东西是 `rule_set` 的 `type: remote`。
- **控制面有两条切换通道**：Clash API 的 `PUT /proxies/<组名> {"name":"成员"}` 和新版 daemon gRPC 的 `SelectOutbound`。两者最终都调用 `Selector.SelectOutbound`，行为完全一致。

## 详细分析

### 一、组是出站：注册方式与生命周期

`protocol/group/selector.go` 的注册部分只有一行：

```go
func RegisterSelector(registry *outbound.Registry) {
	outbound.Register[option.SelectorOutboundOptions](registry, C.TypeSelector, NewSelector)
}
```

这就是阶段 6 讲的「两段式注册」——`CreateOptions` 负责把 JSON 解成 `SelectorOutboundOptions`，`CreateOutbound` 负责调 `NewSelector` 构造对象。组并没有独立的管理器、独立的配置文件段，它和 `direct` 完全平级。

选项本身也很短（`option/group.go`）：

```go
type SelectorOutboundOptions struct {
	Outbounds                 []string `json:"outbounds" reference:"outbound"`
	Default                   string   `json:"default,omitempty" reference:"outbound"`
	InterruptExistConnections bool     `json:"interrupt_exist_connections,omitempty"`
}

type URLTestOutboundOptions struct {
	Outbounds                 []string           `json:"outbounds" reference:"outbound"`
	URL                       string             `json:"url,omitempty"`
	Interval                  badoption.Duration `json:"interval,omitempty"`
	Tolerance                 uint16             `json:"tolerance,omitempty"`
	IdleTimeout               badoption.Duration `json:"idle_timeout,omitempty"`
	InterruptExistConnections bool               `json:"interrupt_exist_connections,omitempty"`
}
```

`reference:"outbound"` 这个 tag 是给 JSON Schema 生成和配置校验器用的：它告诉工具「这些字符串应该是某个出站的 tag」。但**它不在 `check` 阶段做存在性校验**——引用了不存在的 tag，`sing-box check` 照样通过，直到 `run` 阶段启动出站管理器才报错。这一点和 stage 7 里 `dns.final` 写错 tag 的行为一模一样。

启动顺序由 `adapter/outbound/manager.go` 的依赖拓扑排序负责。组把 `outbounds` 列表声明成自己的依赖：

```text
dependency[zzz] not found for outbound[g]
circular outbound dependency: g -> h -> g
```

两条报错都来自同一段排序代码。组可以嵌套组（`g` 里放 `h`），只要不成环。阶段 7 的 DNS 服务器依赖用的是同一套写法，只是对象不同。

### 二、selector：初始选择与切换副作用

`Selector.Start` 在 `StartStateStart` 阶段解析成员并决定初始选中项：

```go
func (s *Selector) Start(stage adapter.StartStage, scope *adapter.Scope) error {
	if stage != adapter.StartStateStart {
		return nil
	}
	for i, tag := range s.tags {
		detour, loaded := s.outbound.Outbound(tag)
		if !loaded {
			return E.New("outbound ", i, " not found: ", tag)
		}
		s.outbounds[tag] = detour
	}

	if s.Tag() != "" {
		cacheFile := service.FromContext[adapter.CacheFile](s.ctx)
		if cacheFile != nil {
			selected := cacheFile.LoadSelected(s.Tag())
			if selected != "" {
				if detour, loaded := s.outbounds[selected]; loaded {
					s.selected.Store(detour)
					return nil            // 缓存优先，直接返回
				}
			}
		}
	}

	if s.defaultTag != "" {
		detour, loaded := s.outbounds[s.defaultTag]
		if !loaded {
			return E.New("default outbound not found: ", s.defaultTag)
		}
		s.selected.Store(detour)
		return nil
	}

	s.selected.Store(s.outbounds[s.tags[0]])
	return nil
}
```

优先级一目了然：**缓存 > `default` > 第一个成员**。注意缓存里存的是 tag 字符串，如果那个 tag 在新配置里已经不存在（比如节点被删了），会静默落到 `default`——不会报错，也不会清掉缓存里的旧值。

切换走 `SelectOutbound`：

```go
func (s *Selector) SelectOutbound(tag string) bool {
	detour, loaded := s.outbounds[tag]
	if !loaded {
		return false
	}
	if s.selected.Swap(detour) == detour {
		return true                  // 选的是同一个，什么都不做
	}
	if s.Tag() != "" {
		if cacheFile := service.FromContext[adapter.CacheFile](s.ctx); cacheFile != nil {
			cacheFile.StoreSelected(s.Tag(), tag)
		}
	}
	s.interruptGroup.Interrupt(s.interruptExternalConnections)
	if s.history != nil {
		s.history.NotifyUpdated()
	}
	return true
}
```

三个细节值得记：

1. **`Swap` 的返回值是旧值**。所以「旧值 == 新值」就提前返回，重复点击同一个节点不会写盘、不会断连、不会触发 UI 刷新。
2. **`Interrupt(interruptExternalConnections)`** 的语义：只有开关为 `true` 时才真的断开已经建立的连接；`false` 时新连接走新节点，老连接继续跑完。
3. **写盘是同步的**：`StoreSelected` 直接写 bbolt 事务。切换频率高时（比如面板上连续点）会有多次小事务，但量级可以忽略。

数据面这边，`Selector.DialContext` 只是转发给当前选中项，并把连接包进 `interruptGroup`：

```go
conn, err := s.selected.Load().DialContext(ctx, network, destination)
if err != nil { return nil, err }
return s.interruptGroup.NewConn(conn, interrupt.IsExternalConnectionFromContext(ctx)), nil
```

`Network()` 也委托给当前成员——如果选中的成员只支持 TCP，组的 `Network()` 就只返回 TCP，上层（比如 Clash API 的 `udp` 字段）会跟着变。启动前 `selected` 为空时返回 `[tcp, udp]` 兜底。

### 三、urltest：谁来测、多久测、怎么选

`urltest` 把大部分逻辑放在 `URLTestGroup` 里，`URLTest` 自己只是壳。启动分两个阶段：

```go
case adapter.StartStateStart:
	// 解析成员，构造 URLTestGroup（校验 interval <= idle_timeout）
case adapter.StartStateStarted:
	s.group.PostStart()          // 立刻跑第一次测速
	scope.Add(s.group.Close)
```

`PostStart` 做两件事：标记 `started`、丢一个 goroutine 跑第一次 `CheckOutbounds`。**但定时器不在这里启动**：

```go
func (g *URLTestGroup) Touch() {
	if !g.started { return }
	if g.ticker != nil { g.lastActive.Store(time.Now()); return }
	ticker := time.NewTicker(g.interval)
	g.ticker = ticker
	g.pauseCallback = pause.RegisterTicker(g.pause, ticker, g.interval, nil)
	go g.loopCheck(ticker, g.close)
}
```

`Touch()` 只在 `URLTest.DialContext` / `ListenPacket` 的入口被调用——也就是**有真实连接经过这个组的时候**。所以完整的时间线是：

```text
启动 ──► PostStart ──► 立即测一次（所有成员）
                                │
              没有流量 ──────────┤ 定时器不存在，不再测
                                │
第一笔连接 ──► Touch ──► 创建 ticker（interval=3m 默认）
                                │
            每 interval 测一次 ◄─┤
                                │
     连续 idle_timeout（30m）没流量 ──► 停掉 ticker，等人再 Touch
```

这个设计在移动端很有意义：不产生流量就不发探测请求，省电省流量。代价是「刚启动测过、然后闲置、再回来」这段时间里延迟数据是旧的。

`loopCheck` 里还有一次补测：

```go
if time.Since(g.lastActive.Load()) > g.interval {
	g.lastActive.Store(time.Now())
	g.CheckOutbounds(g.ctx, false)
}
```

刚创建 ticker 时如果距离上次活跃已经超过一个 interval，先补测一次，不用等第一个 tick。

### 四、tolerance：切换的滞回区间

选择逻辑在 `URLTestGroup.Select`：

```go
func (g *URLTestGroup) Select(network string) (adapter.Outbound, bool) {
	var minDelay uint16
	var minOutbound adapter.Outbound
	switch network {
	case N.NetworkTCP:
		if g.selectedOutboundTCP != nil {
			if history := g.history.LoadURLTestHistory(RealTag(g.outbound, g.selectedOutboundTCP)); history != nil {
				minOutbound = g.selectedOutboundTCP
				minDelay = history.Delay
			}
		}
	case N.NetworkUDP:
		// 同上
	}
	for _, detour := range g.outbounds {
		if !common.Contains(detour.Network(), network) { continue }
		history := g.history.LoadURLTestHistory(RealTag(g.outbound, detour))
		if history == nil { continue }
		if minDelay == 0 || minDelay > history.Delay+g.tolerance {
			minDelay = history.Delay
			minOutbound = detour
		}
	}
	if minOutbound == nil {
		for _, detour := range g.outbounds {
			if !common.Contains(detour.Network(), network) { continue }
			return detour, false     // 没有任何历史，先用第一个能用的
		}
		return nil, false
	}
	return minOutbound, true
}
```

关键在于比较式 `minDelay > history.Delay + tolerance`：候选节点必须**比当前快出超过 tolerance** 才能取代它。默认 `tolerance` 是 50（`NewURLTestGroup` 里 `if tolerance == 0 { tolerance = 50 }`）。

实测用两个可控延迟的 SOCKS 代理验证了这一点（tolerance 设成 1000ms）：

| 步骤 | 成员 a | 成员 b | 结果 |
| --- | --- | --- | --- |
| 起步 | 10ms | 300ms | 选 a |
| b 变快 | 12ms | 3ms | **仍是 a**（只快 9ms，没超过 1000） |
| a 变慢 | 3002ms | 3ms | 切成 b（慢出 2999ms，超过 1000） |

`tolerance` 为 0 时，只要候选严格更快就切，实测 3ms vs 302ms 立即切换。

还有一个容易忽略的分支：**所有成员都没有历史时，返回第一个支持该网络的成员，并且返回 `false`**。`false` 表示「这不是测速结果，是兜底」，`performUpdateCheck` 只在 `exists == true` 时更新选中项。所以第一次测速完成之前，组照样能用，只是走第一个成员。

### 五、拨号失败与「删历史」的边界

`URLTest.DialContext` 在真实拨号失败时会删掉该成员的延迟历史：

```go
conn, err := outbound.DialContext(ctx, network, destination)
if err == nil { return ... }
s.logger.ErrorContext(ctx, err)
s.group.history.DeleteURLTestHistory(outbound.Tag())
return nil, err
```

但删除历史**不会**同时把 `selectedOutboundTCP` 置空。下一笔连接仍然会用旧选中项，直到下一次测速跑完 `performUpdateCheck` 重新 `Select`。所以故障切换的真实延迟是「下一笔失败 + 下一次测速」，不是「失败即切」。

实测：把 a 的代理进程杀掉，然后发起一笔连接——这笔连接仍然走了 a，失败；大约 3 秒后（`interval: 2s` 的下一个 tick）日志出现：

```text
outbound a unavailable: dial tcp 127.0.0.1:19081: connect: connection refused
```

之后 `now` 变成 b。成员恢复后，也要等下一轮测速才切回去。

### 六、RealTag 与嵌套组：延迟记录挂在哪

延迟历史是全局的一张表（`urltest.HistoryStorage`），键是**真实节点 tag**，不是你在 `/proxies` 里看到的那个名字。解析函数是：

```go
func RealTag(outboundManager adapter.OutboundManager, detour adapter.Outbound) string {
	tag := detour.Tag()
	for {
		group, isGroup := detour.(adapter.OutboundGroup)
		if !isGroup { return tag }
		tag = group.Now()
		detour, loaded = outboundManager.Outbound(tag)
		if !loaded { return tag }
	}
}
```

`selector(outer)` 里套 `urltest(inner)`，`inner` 里选 `b`，那么：

- `outer` 的 `Now()` 是 `"inner"`
- `inner` 的 `Now()` 是 `"b"`
- 延迟表中 `outer` 和 `inner` 查到的是同一条 `b` 的记录
- 通过 `/proxies/b/delay` 测出来的延迟，会写进 `b`；`outer` 和 `inner` 的 `history` 字段会立刻跟着变

实测印证：`GET /proxies/outer/delay` 返回 21ms，随后 `GET /proxies/b` 的 `history` 里出现 `delay: 21`，时间戳一致。

嵌套也让「切换」可以逐层解释：手动把 `outer` 从 `inner` 切到 `b`，只是绕过了内层；把 `outer` 切回 `inner`，实际走哪条仍由 `inner` 的测速结果决定。

**`References()` 是另一条链路**：`selector` 返回当前选中项，`urltest` 返回 TCP/UDP 两个选中项。`route/reference.go` 的引用管理器从 `route.final`、规则、DNS 规则出发做传递闭包，找出「真正可能被用到的出站」，再决定哪些出站可以保持空闲连接（`SetKeepIdleConnections`）。所以选中的节点才会维持热连接，没被选中的节点不会白占连接。

### 七、测速请求本身长什么样

`common/urltest/urltest.go` 的 `urlTest` 是一个极简 HTTP 客户端：

```go
if link == "" { link = "https://www.gstatic.com/generate_204" }
start := time.Now()
instance, err := detour.DialContext(ctx, "tcp", M.ParseSocksaddrHostPortStr(hostname, port))
if err != nil { return }
if N.NeedHandshakeForWrite(instance) { start = time.Now() }  // 握手型协议从写第一字节开始计时
req, _ := http.NewRequest(http.MethodHead, link, nil)
client := http.Client{
	Transport: &http.Transport{
		DialContext: func(ctx context.Context, network, addr string) (net.Conn, error) { return instance, nil },
		TLSClientConfig: &tls.Config{ Time: ntp.TimeFuncFromContext(ctx), RootCAs: adapter.RootPoolFromContext(ctx) },
	},
	CheckRedirect: func(req *http.Request, via []*http.Request) error { return http.ErrUseLastResponse },
	Timeout: C.TCPTimeout,     // 15s
}
```

要点：

- **方法固定为 HEAD**，不下载响应体；默认目标是 `https://www.gstatic.com/generate_204`。
- **不跟随重定向**（`ErrUseLastResponse`）——遇到 302 直接算完成，所以拿它测「节点能不能出网」是合适的，测「目标站点可达」则不合适。
- **超时 `C.TCPTimeout = 15s`**，比一般的 5s 宽松，慢节点也能测出数字而不是一律超时。
- **TLS 校验用的是系统根证书**，不会因为自签证书而误判。
- **支持多路复用的出站（trojan/vmess 等开了 multiplex）会先做一次「预热」**：在带 keep-session 标记的 context 里跑一遍，让 mux 会话建立，再跑正式计时。否则第一次测速会把建连开销算进延迟，数字偏大。

测速并发度是 10（`batch.WithConcurrencyNum[any](10)`），所有成员并行探测。`checking` 原子标志保证同一时刻只有一轮测速在跑，重入直接返回空结果。

`force=false` 时会跳过「历史还新鲜」的成员：

```go
history := b.history.LoadURLTestHistory(tag)
if !force && history != nil && time.Since(history.Time) < interval { continue }
```

Clash API 的延时测试走 `force=true`，面板上点一下就是强制重测。

### 八、控制面：两条切换通道

**Clash API**（阶段 9 会细讲）暴露了组的全部能力：

| 请求 | 作用 |
| --- | --- |
| `GET /proxies` | 所有出站 + 组；组带 `now` / `all` / `type`，还有一个写死的 `GLOBAL` 伪组，`now` 等于默认出站 |
| `GET /proxies/<名>` | 单个出站或组；`history` 是 `RealTag` 的延迟记录 |
| `PUT /proxies/<组名>` `{"name":"成员"}` | 切换 selector；非 selector 返回 400 `Must be a Selector` |
| `GET /proxies/<名>/delay?timeout=3000&url=...` | 强制测一次，返回 `{"delay":ms}`，并写入历史 |

`GET /proxies` 里的 `GLOBAL` 是给 Clash 面板兼容用的伪组——它不是真实出站，只是把「默认出站」包装成一个 Fallback 类型的组。

`getProxyDelay` 有一处小动作：

```go
if strings.HasPrefix(url, "http://") {
	url = ""
}
```

传入明文 `http://` 的测速地址会被替换成默认的 HTTPS 地址。原因是明文请求可能被中间设备劫持/缓存，测出来的延迟不可信。

**daemon gRPC**（`sing-box api` 子命令）是 v1.14 的新通道：

```protobuf
rpc SelectOutbound(SelectOutboundRequest) returns (google.protobuf.Empty) {}
rpc SubscribeGroups(google.protobuf.Empty) returns (stream Groups) {}
```

实现里同样只接受 `*group.Selector`：

```go
selector, isSelector := outboundGroup.(*group.Selector)
if !isSelector {
	return nil, status.Error(codes.InvalidArgument, "outbound is not a selector: "+request.GroupTag)
}
```

`SubscribeGroups` 是个流，组变化（切换、延迟更新）时推送整棵组树，字段包括 `selectable`（是否 selector）、`selected`、`items[].urlTestDelay`。`readGroups` 会把每个成员的 `RealTag` 延迟填进去。

### 九、「订阅」到底在哪：内核里没有

这是本阶段最容易误解的地方。网上大量 sing-box 配置里出现 `providers` 或「订阅」，但 **v1.14.3 的内核里根本没有这个概念**。证据有三条，都可以自己复现：

1. **顶层写 `providers` 直接解码失败**：

   ```text
   FATAL decode config: providers: json: unknown field "providers"
   ```

   `option.Options` 的字段是 `log / dns / ntp / certificate / certificate_providers / http_clients / network_namespaces / endpoints / inbounds / outbounds / route / services / experimental`，没有任何 provider 相关的顶层字段。

2. **Clash API 的 provider 接口是空壳**。`experimental/clashapi/provider.go` 里 `getProviders` 直接返回 `{"providers":{}}`，其余 handler 的实现全被注释掉；`/providers/rules` 返回 `{"providers":[]}`。代码里保留这些路由只是为了让 Clash 面板不报错。

3. **源码历史里也找不到**。从 v1.10 到 v1.14 的 tag 逐个探测 `option/provider.go`、`option/providers.go`、`adapter/provider.go`、`provider/remote.go`，全部 404——说明它不是「某个版本删掉了」，而是从来没进过内核。

那订阅是怎么工作的？分工是这样的：

```text
订阅 URL ──► 客户端（SFA / SFM / SFI 等）拉取、解析、生成完整 config.json
                                   │
                                   ▼
                          sing-box 内核（只管跑 config）
```

内核只认一份完整的、自包含的配置。所以：

- **换订阅 = 重新生成配置**，然后通过 SIGHUP 热重载或重启内核生效（阶段 1 讲过）。
- **节点列表更新**也一样，客户端负责合并，内核不感知「来源」。
- 内核里唯一会主动远程拉取的东西是 **`rule_set` 的 `type: remote`**：带 `url`、`update_interval`、`download_detour`，按周期更新规则集。它更新的是**规则**，不是节点。

这也是 sing-box 和 mihomo 最根本的架构差异之一：

| | mihomo | sing-box 内核 |
| --- | --- | --- |
| 订阅 / provider | 内核内置 `proxy-providers` / `rule-providers` | **没有**；由客户端生成配置 |
| provider 热更新 | REST `PUT /providers/proxies/<name>` | 不适用 |
| 远程资源 | provider + rule-provider | 只有 `rule_set type: remote` |
| 配置来源 | 可以是「配置 + provider 引用」的混合体 | 必须是一份完整配置 |

这个差异决定了排错入口：mihomo 里「订阅没更新」要看 provider 的 HTTP 缓存和定时器；sing-box 里同样的现象要去看客户端有没有重新生成配置、内核有没有重载。

### 十、与 mihomo 的组对照

| 能力 | mihomo | sing-box v1.14.3 |
| --- | --- | --- |
| 手动选择 | `select` 组 | `selector` |
| 延迟自动选择 | `url-test` 组 | `urltest` |
| 故障转移 | `fallback` 组（第一个 alive） | 无独立类型；`urltest` + tolerance 近似 |
| 负载均衡 | `load-balance` 组 | 无 |
| 链式代理 | `relay` 组 | 无独立类型（用 `detour` 字段串） |
| 健康检查频率 | `interval` + `lazy`（默认没人用不测） | `interval` + 有连接才启动定时器 + `idle_timeout` 自动停 |
| 防抖 | `tolerance`（默认 50） | `tolerance`（默认 50） |
| 切换是否断连 | 组级配置 | `interrupt_exist_connections`（默认 false） |
| 选择持久化 | `store-selected` + `cache.db` | `experimental.cache_file` 自动存 |
| 组的嵌套 | 支持 | 支持，延迟按 `RealTag` 扁平化 |
| 控制面 | REST `/proxies` | REST `/proxies` + gRPC `SelectOutbound` |

一句话总结：**mihomo 的组类型更全，sing-box 的组更「薄」但更统一**——组就是出站，所以任何能接受出站的地方都能放组，不需要为组单独设计一套引用规则。

### 十一、排错表

| 现象 | 原因 | 定位方法 |
| --- | --- | --- |
| 启动报 `dependency[x] not found for outbound[g]` | 组的 `outbounds` 里有不存在的 tag | 核对成员 tag；`check` 不会提前报 |
| 启动报 `circular outbound dependency: g -> h -> g` | 组之间互相引用 | 画出组依赖图，去掉环 |
| 报 `default outbound not found: x` | `default` 写的 tag 不在 `outbounds` 里 | 改 `default` 或补成员 |
| 报 `missing tags` | `outbounds` 是空数组 | 至少给一个成员 |
| 报 `interval must be less or equal than idle_timeout` | `urltest` 的 interval 比 idle_timeout 长 | 调小 interval 或调大 idle_timeout |
| `PUT /proxies/x` 返回 400 `Must be a Selector` | 对 `urltest` 或普通出站做手动切换 | 只有 selector 可手动切 |
| 组一直是第一个成员，延迟全空 | 还没测过速（没有流量触发 ticker） | 发一笔连接触发 `Touch`，或调 `/delay` 强制测 |
| 节点挂了但 `now` 不变 | 拨号失败只删历史，切换要等下一轮测速 | 看 `outbound x unavailable` 日志；必要时强制 delay |
| 切换后老连接没断 | `interrupt_exist_connections` 为 false | 改成 true（会牺牲正在传输的连接） |
| 重启后选中的节点变了 | 没开 `cache_file`，或成员 tag 已不存在 | 开 `experimental.cache_file`；核对 tag |
| 组内节点延迟看起来都一样 | 地址填的是同一个测速 URL，且都走同一出口 | 检查 `url` 与节点本身 |
| 配置里写了 `providers` 报 unknown field | 内核不支持订阅 | 由客户端生成完整配置 |

## 实测记录

### 一、实验拓扑：可控延迟的 SOCKS 代理

要让 `urltest` 测出可比较的延迟，需要两个「行为相同、只差响应速度」的出站。做法是起两个 Python SOCKS5 代理，每个连接从文件里读一个毫秒数，先 sleep 再连目标：

```text
              ┌──────────────► 19081  (读 d-a，1ms / 10ms / 3000ms)
mixed 19000 ──┤
  或 18080 ◄──└──────────────► 19082  (读 d-b，300ms / 3ms)

urltest 的测速 URL: http://127.0.0.1:18080/  （本地返回 204）
```

延迟文件的内容随时改，下一次连接立即生效，不用重启任何进程。测速目标用本地 HTTP 服务，避免把公网抖动算进来。

### 二、selector：初始值、切换、持久化

配置：

```json
"outbounds": [
  { "type": "socks", "tag": "a", "server": "127.0.0.1", "server_port": 19081 },
  { "type": "socks", "tag": "b", "server": "127.0.0.1", "server_port": 19082 },
  { "type": "selector", "tag": "sel", "outbounds": ["a", "b"], "default": "b" }
],
"route": { "final": "sel" }
```

启动后：

```text
GET /proxies/sel   → {"type":"Selector","now":"b","all":["a","b"]}
```

`default` 生效。通过 mixed 入站发一笔请求，b 的代理日志出现 `connect 127.0.0.1:18080`；a 没有任何记录。

`PUT /proxies/sel {"name":"a"}` 返回 204，再发请求：

```text
b.log: connect 127.0.0.1:18080 delay=300ms   ← 切换前
a.log: connect 127.0.0.1:18080 delay=1ms     ← 切换后
GET /proxies/sel → now=a
```

**重启验证缓存优先**：保持 `default: "b"` 不变，杀掉进程重新启动，`now` 仍然是 `a`——`cache_file` 里的选择压过了 `default`。删掉缓存文件再启动，则回到 `b`。

顺便验证了重复选择同一成员：连续两次 `PUT {"name":"a"}`，第二次返回 204 但既不断连也不改盘（`Swap` 返回值等于新值时提前返回）。

### 三、interrupt_exist_connections：断还是不断

用 `/stream` 端点每 200ms 发一块、共 50 块（约 10 秒），中途切换节点。

**`interrupt_exist_connections: true`**：

```text
curl: curl_exit=18 size=345
```

`exit 18` 是 `transfer closed with outstanding read data remaining`，只收到 5 块（约 1 秒）就被切断——正好是切换动作发生的时刻。

**`interrupt_exist_connections: false`**：

```text
curl: curl_exit=0 size=3490
```

完整收完 50 块，退出码 0。两种模式下新连接都立即走新节点，区别只在老连接是否被强制关闭。

### 四、懒测速：不碰它就不测

`urltest` 配置 `interval: 2s`、`idle_timeout: 30s`。启动后 4 秒，日志只有启动时的一轮：

```text
[0000] outbound a available: 3ms
[0000] outbound b available: 302ms
```

接下来 30 秒内不发起任何连接，日志里**没有新的测速记录**——此时 `interval` 是 2 秒，如果定时器在跑，应该有十几轮。原因就是 `ticker` 要等 `Touch()`。

发起一笔连接后，时间戳跳到 35 秒，之后每 2 秒一轮：

```text
[0035] outbound a unavailable: dial tcp 127.0.0.1:19081: connect: connection refused
[0035] outbound b available: 303ms
[0037] outbound a unavailable: ...
```

这个实验同时验证了懒启动和故障切换两件事。

### 五、故障切换与恢复的时间线

| 时刻 | 动作 | `now` |
| --- | --- | --- |
| 0s | 启动，首轮测速 a=3ms、b=302ms | a |
| 0–32s | 无流量，不定时测速 | a |
| 32s | 杀掉 a 的代理；发一笔连接（触发 ticker） | a（这笔连接失败） |
| 35s | 下一次测速发现 a 不可达，删历史 | **b** |
| 51s | 重启 a 的代理 | b |
| 51s | 下一轮测速 a=11ms | **a** |

注意 32s 那一笔连接是失败的：删历史不会立刻清空 `selectedOutboundTCP`，切换要等下一轮 `performUpdateCheck`。所以「节点挂掉」到「流量恢复」之间至少损失一笔连接，最多再等一个 `interval`。

### 六、tolerance 滞回：9ms 不换，3 秒才换

配置 `tolerance: 1000`、`interval: 2s`，延迟文件动态调整：

```text
step1  a=10ms  b=300ms  → now=a   （10 <= 300+1000，保持）
step2  a=12ms  b=3ms    → now=a   （12 <= 3+1000，虽然 b 更快也不换）
step3  a=3002ms b=3ms   → now=b   （3002 > 3+1000，切换）
```

日志对应：

```text
[0000] outbound a available: 12ms
[0006] outbound b available: 3ms
[0013] outbound a available: 3002ms
[0019] outbound b available: 2ms
```

step2 持续了几轮仍是 a，说明不是「谁快选谁」，而是「快出 tolerance 才换」。把 `tolerance` 改成 0 后，3ms vs 302ms 的第一轮测速就切到了快的一方。

### 七、嵌套组与 RealTag

```text
outer(selector: [inner, b], default inner)
  └─ inner(urltest: [a, b])
       ├─ a  3003ms
       └─ b  4ms
```

API 返回：

```text
outer  Selector now=inner  history=[{delay:4}]
inner  URLTest  now=b      history=[{delay:4}]
a      SOCKS               history=[{delay:3003}]
b      SOCKS               history=[{delay:4}]
```

`outer` 和 `inner` 的 `history` 是同一条 `b` 的记录。`GET /proxies/outer/delay` 返回 21ms 后，`/proxies/b` 的 `history` 时间戳与之完全相同——测外层组，写的是底层节点的账。

发一笔真实请求，命中的是 b 的代理日志，路径是 `outer → inner → b`。

### 八、配置校验与订阅证据

| 配置 | `check` | 运行时报错 |
| --- | --- | --- |
| selector `outbounds: []` | 通过 | `create service: initialize outbound[2]: missing tags` |
| selector 引用 `zzz` | 通过 | `start outbound: dependency[zzz] not found for outbound[g]` |
| selector `default: "zzz"` | 通过 | `start endpoint/selector[g]: default outbound not found: zzz` |
| urltest 引用 `zzz` | 通过 | `dependency[zzz] not found for outbound[g]` |
| urltest `interval 40m > idle_timeout 30m` | 通过 | `start endpoint/urltest[g]: interval must be less or equal than idle_timeout` |
| 两个 selector 互相引用 | 通过 | `circular outbound dependency: g -> h -> g` |
| 顶层 `"providers": []` | **失败** | `decode config: providers: json: unknown field "providers"` |

订阅相关的运行时证据：

```text
GET /providers/proxies  → {"providers":{}}
GET /providers/rules    → {"providers":[]}   (HTTP 200)
```

这两个接口存在只是为了兼容 Clash 面板的请求，没有任何后端实现。

## 自测题

1. `selector` 的初始选中项有哪三个来源？顺序是什么？缓存里存的 tag 在新配置里不存在时会发生什么？
2. `urltest` 启动后为什么可能长时间不测速？`interval` 和 `idle_timeout` 分别控制什么，两者的大小关系为什么必须满足？
3. `tolerance` 的比较式是 `minDelay > history.Delay + tolerance`。如果当前节点 100ms、候选 40ms、tolerance 50，会切换吗？改成 tolerance 10 呢？
4. 一个 selector 套着一个 urltest，`GET /proxies/<外层组>/delay` 测出的延迟写进了哪条记录？为什么？
5. 为什么 sing-box 内核里没有 `providers`，而 mihomo 有 `proxy-providers`？这个差异会让「订阅没更新」的排查入口落在哪一层？

## 参考资料

- sing-box 官方文档：Selector <https://sing-box.sagernet.org/configuration/outbound/selector/>
- sing-box 官方文档：URLTest <https://sing-box.sagernet.org/configuration/outbound/urltest/>
- sing-box 官方文档：Rule Set（`type: remote`）<https://sing-box.sagernet.org/configuration/rule-set/>
- 源码：`protocol/group/selector.go`、`protocol/group/urltest.go`、`common/urltest/urltest.go`、`adapter/experimental.go`、`adapter/outbound/manager.go`、`route/reference.go`、`experimental/clashapi/proxies.go`、`experimental/clashapi/provider.go`、`daemon/started_service.go`
- 同系列笔记：[阶段 6 出站与协议](2026-10-23-sing-box阶段6-出站-direct与block与trojan全链路-56字节key握手-UDP帧格式与fallback抗探测.md)、[阶段 7 DNS](2026-10-23-sing-box阶段7-DNS-type化servers与两套规则引擎-缓存键三要素与fake-ip分配反查还原.md)
- mihomo 侧对照：[策略组与订阅 provider：四类组挑选算法与 provider 热更新](../clash/2026-10-22-策略组与订阅provider-四类组挑选算法实测与provider热更新-store-selected持久化.md)
