---
title: sing-box 阶段 1 启动与配置加载：JSON 两段式解码、box.New 装配顺序、四阶段 Start 与 SIGHUP 热重载
date: 2026-10-23
category: tech/proxy/sing-box
tags: [sing-box, 源码阅读, 配置, 启动流程, 生命周期, Go]
status: resolved
---

## 问题

阶段 0 已经把最小配置跑通，但内核里到底发生了什么还没拆开：一份 JSON 是在哪一步变成内存里的对象？`box.New` 里二十多个管理器按什么顺序造？`Start` 为什么分四次、每次只启动一部分组件？

更实际的问题是排错时怎么定位：同样是「配置写错」，为什么有的错误在 `check` 就报出来，有的要等到连接进来才在日志里出现？改完配置让进程生效，`SIGHUP` 到底做了什么？

## 结论

一次启动分三段，边界清楚：

| 阶段 | 入口 | 做的事 | 出错表现 |
| --- | --- | --- | --- |
| 1. 解码 | `readConfigAndMerge()` → `json.UnmarshalExtendedContext[option.Options]` | JSON 逐字段填入 `option` 结构体，`type` 字段决定用哪个结构体 | `decode config at ...`，退出码 1 |
| 2. 构造 | `box.New(options)` | 建日志、各管理器、路由、DNS，并按配置逐个 `Create` 组件 | `initialize inbound[0]: ...`，退出码 1 |
| 3. 启动 | `instance.Start()` | 四个 `StartStage` 按固定顺序启动组件，绑定端口、建网卡 | `start service: start inbound: ...`，退出码 1 |

四条容易记错的结论：

1. **`type` 的分派发生在解码期，不在构造期**。`Inbound.UnmarshalJSONContext` 先读出 `type`/`tag` 两个字段，再从 context 里的注册表 `CreateOptions(type)` 拿到对应结构体，然后二次解码。所以未知类型报的是 `decode config`，不是 `initialize`。
2. **JSON 解码开启 `DisallowUnknownFields`**：字段名拼错（`listen_portt`）会直接报 `unknown field`，不会静默忽略——这比 YAML 内核宽容得多。
3. **`check` 会完整跑 `box.New`**，所以「配置结构错、组件参数错、tag 重复」都能查出来；但**引用关系不做静态校验**：规则指向不存在的出站 tag，`check` 照样 exit 0，连接进来才打 `router: outbound not found: nope`。
4. **`SIGHUP` 是「先校验、再整体重建」**：新配置 `check` 通过就 `Close()` 旧实例、重新走一遍 `New`+`Start`；`check` 失败只打一行 `reload service: ...`，旧实例继续服务。

## 详细分析

### 一、配置从哪里来：-c、-C、stdin 与合并规则

`cmd.go` 的三个全局参数决定了读取方式：

| 参数 | 含义 | 细节 |
| --- | --- | --- |
| `-c, --config` | 配置文件路径，**可重复** | 特殊值 `stdin` 表示从标准输入读 |
| `-C, --config-directory` | 目录，读其中所有 `.json` | 按文件名排序后加入列表 |
| `-D, --directory` | 工作目录 | 先 `Chdir`，相对路径都以它为基准 |

所有来源汇总成列表后按 **path 字符串排序**，再交给 `mergeOptionsList()`。只有一份配置时直接使用；多份时走 `badjson.MergeJSON(ctx, options, merged, false)`。

实测合并语义（`sing-box merge <输出路径>` 可以把结果落盘检查）：

```bash
# m1.json：log.info + mixed:17891 + direct + route.final=direct
# m2c.json：log.debug + mixed:17892 + direct(second) + route.final=second

/tmp/sb-lab merge /tmp/merged2.json -c /tmp/m1.json -c /tmp/m2c.json
```

结果：

| 字段类型 | 合并行为 | 例子 |
| --- | --- | --- |
| 数组（`inbounds` / `outbounds` / `rules` …） | **追加** | 两个入站都保留，按文件顺序排列 |
| 对象/标量（`log` / `route` / `dns` …） | **先到先得**，后者不覆盖 | `log.level` 保持 `info`，`route.final` 保持 `direct` |

这也解释了为什么合并前会重新做一遍 `checkOptions`：两个文件各写一条 `tag: direct` 的出站，合并后触发 `duplicate outbound/endpoint tag: direct` 直接失败。**tag 在 `outbounds` 与 `endpoints` 之间是同一个命名空间**，同名同样报错。

### 二、JSON 怎么变成 option.Options：`type` 决定结构体

下面这张图是 `Inbound.UnmarshalJSONContext` 两段式解码的流程：

```mermaid
flowchart TD
    A["JSON 配置片段"] --> B["第一段：只解出 type 和 tag"]
    B --> C["从 context 取 InboundOptionsRegistry"]
    C --> D{"CreateOptions(type) 是否命中"}
    D -->|"否"| E["报 unknown inbound type，带 decode config 前缀"]
    D -->|"是"| F["第二段：其余字段解进该类型结构体"]
    F --> G["写入 h.Options"]
    G --> H["checkOptions 只查 tag 唯一性"]
```

`option/options.go` 的顶层结构就是配置的骨架：

```go
type _Options struct {
	RawMessage           json.RawMessage       `json:"-"`
	Schema               string                `json:"$schema,omitempty"`
	Log                  *LogOptions           `json:"log,omitempty"`
	DNS                  *DNSOptions           `json:"dns,omitempty"`
	NTP                  *NTPOptions           `json:"ntp,omitempty"`
	Certificate          *CertificateOptions   `json:"certificate,omitempty"`
	CertificateProviders []CertificateProvider `json:"certificate_providers,omitempty"`
	HTTPClients          []HTTPClient          `json:"http_clients,omitempty"`
	NetworkNamespaces    []NetworkNamespace    `json:"network_namespaces,omitempty"`
	Endpoints            []Endpoint            `json:"endpoints,omitempty"`
	Inbounds             []Inbound             `json:"inbounds,omitempty"`
	Outbounds            []Outbound            `json:"outbounds,omitempty"`
	Route                *RouteOptions         `json:"route,omitempty"`
	Services             []Service             `json:"services,omitempty"`
	Experimental         *ExperimentalOptions  `json:"experimental,omitempty"`
}
```

解码入口 `Options.UnmarshalJSONContext` 做三件事：

```go
decoder := json.NewDecoderContext(ctx, bytes.NewReader(content))
decoder.DisallowUnknownFields()          // 1. 未知字段直接报错
err := decoder.Decode((*_Options)(o))    // 2. 逐字段解码（各字段可自定义 UnmarshalJSONContext）
o.RawMessage = content                   // 3. 原始字节留给合并/reference 用
return checkOptions(o)                   // 4. 跨字段校验：tag 唯一性等
```

**关键在 `Inbound` 自己的 `UnmarshalJSONContext`**，两段式解码：

```go
func (h *Inbound) UnmarshalJSONContext(ctx context.Context, content []byte) error {
	// 第一段：只认 type / tag
	err := json.UnmarshalContext(ctx, content, (*_Inbound)(h))
	// 从 context 取注册表，按 type 造一个空的结构体
	registry := service.FromContext[InboundOptionsRegistry](ctx)
	options, loaded := registry.CreateOptions(h.Type)
	if !loaded {
		return E.New("unknown inbound type: ", h.Type)
	}
	// 第二段：把除 type/tag 外的字段解进这个结构体
	err = badjson.UnmarshallExcludedContext(ctx, content, (*_Inbound)(h), options)
	h.Options = options
	return nil
}
```

三处设计后果：

- **注册表必须在 context 里**，否则报 `missing inbound fields registry in context`。注册表由 `include.Context(ctx)` 注入——CLI 在 `preRun` 里调用，libbox 等外部集成方也必须自己调，否则连配置都解不出来。
- **错误在解码期暴露**：`unknown inbound type: nope`、`unknown outbound type: ...`、字段类型不符，都带 `decode config at <path>` 前缀。
- **选项结构体是按类型注册的**：`include/registry.go` 里 `mixed.RegisterInbound(registry)` 这类调用同时登记了「类型名 → 空结构体构造函数」和「类型名 → 真正构造函数」，解码用前者，`box.New` 用后者。

`checkOptions()` 是解码后的跨字段校验，只做四件事：

| 函数 | 校验内容 | 报错文案 |
| --- | --- | --- |
| `checkInbounds` | 入站 tag 唯一（空 tag 按下标代替） | `duplicate inbound tag: mixed-in` |
| `checkOutbounds` | 出站与 endpoint 共用一个 tag 空间 | `duplicate outbound/endpoint tag: direct` |
| `checkCertificateProviders` | 证书提供者 tag 唯一 | `duplicate certificate provider tag: ...` |
| `checkHTTPClients` | http client 必须写 tag 且唯一 | `missing http client tag` |

注意它**只查唯一性，不查引用**：`route.rules[].outbound`、`detour`、`route.final` 指向谁，这里一概不管。

### 三、box.New 的装配顺序：谁先造、为什么

下面这张图是 `box.New` 按固定顺序装配的七个步骤，以及逐个 `Create` 组件的先后：

```mermaid
flowchart TD
    A["1 从 context 取六个注册表"] --> B["2 算 needCacheFile / needClashAPI / needV2RayAPI / needAPIService"]
    B --> C["3 建日志工厂、证书仓库、netns 管理器"]
    C --> D["4 建六个管理器空壳"]
    D --> E["5 建 DNS router 和 router 并 Initialize 规则"]
    E --> F["6 逐个 Create 组件"]
    F --> G["DNS servers"]
    G --> H["endpoints"]
    H --> I["inbounds"]
    I --> J["services"]
    J --> K["outbounds"]
    K --> L["certificate providers"]
    L --> M["7 三个兜底 Initialize 及 platform / cache-file / clash-api / v2ray-api / NTP"]
```

`New()` 在根 `box.go` 的 110–489 行，近 380 行全是装配。按实际执行顺序归纳成七步：

| 步骤 | 做什么 | 关键代码 / 失败文案 |
| --- | --- | --- |
| 1 | 从 context 取六个注册表，缺一个就报错 | `missing inbound registry in context` |
| 2 | 处理 experimental 选项，算出 `needCacheFile` / `needClashAPI` / `needV2RayAPI` / `needAPIService` | 决定后面要不要造控制面 |
| 3 | 建日志工厂、证书仓库、netns 管理器 | `create log factory` |
| 4 | 建六个管理器：endpoint / inbound / outbound / service / dns-transport / certificate-provider | 这一步只是空壳，还没创建任何组件 |
| 5 | 建 DNS router 并 `Initialize(dnsOptions.Rules)`；建 connection、network、http client、router，router 也 `Initialize(routeOptions.Rules, routeOptions.RuleSet)` | `initialize DNS router` / `initialize router` |
| 6 | 按配置逐个 `Create` 组件：**DNS servers → endpoints → inbounds → services → outbounds → certificate providers** | `initialize DNS server[0]` / `initialize inbound[0]` … |
| 7 | 三个兜底 `Initialize`：outbound 默认 direct、dns-transport 默认 local、http client 默认 implicit；然后是 platform、cache-file、clash-api、v2ray-api、NTP | `create clash-server` |

两个容易看漏的设计：

**为什么先建 router 再建组件？** router 构造时从 context 里取各个 manager（`route/router.go:52` 的 `NewRouter`），是个「持有引用」的空壳；组件创建时把 `router` 传进去，反向依赖就此闭环。真正的规则解析发生在 `router.Initialize`，那时规则里引用的 tag 还不存在——所以引用只能延迟到匹配时解析（见下一节）。

**为什么 inbounds 比 outbounds 先创建？** 入站可能引用 DNS 规则或 endpoint，但它们不依赖出站对象；出站组（selector/urltest）反而要引用其它出站，放在最后创建可以减少「前向引用」。最终顺序并不保证任意引用都成立，兜底还是靠运行时懒解析。

三个 `Initialize(fallback)` 是阶段 0 那个「省略 route 也能跑」现象的来源：

```go
outboundManager.Initialize(func() (adapter.Outbound, error) {
	return direct.NewOutbound(ctx, router, logFactory.NewLogger("outbound/direct"), "direct",
		option.DirectOutboundOptions{})
})
dnsTransportManager.Initialize(func() (adapter.DNSTransport, error) { /* local */ })
httpClientManager.Initialize(func() (*httpclient.ManagedTransport, error) { /* implicit default */ })
```

没有 `route.final`、也没有任何出站时，管理器用这个函数现场造一个 `direct` 顶上；DNS 同理回退到 `local`。它们不是「隐藏默认值」，而是**首次需要时才调用的工厂**，所以日志里能看到 `deprecated.Report(...OptionImplicitDefaultHTTPClient)` 这类提示。

### 四、StartStage：四次遍历，每次启动一部分

`adapter/lifecycle.go` 定义了四个阶段：

```go
const (
	StartStateInitialize StartStage = iota  // "initialize"
	StartStateStart                         // "start"
	StartStatePostStart                     // "post-start"
	StartStateStarted                       // "finish-start"
)
```

`Box.Start()` → `start()` → `preStart()`，实际顺序如下（组件名取自 `box.go` 的 `startComponents` 调用）：

| 阶段 | 启动的组件（按顺序） | 目的 |
| --- | --- | --- |
| 内部服务 `Initialize` | cache-file、clash-api、v2ray-api | 控制面先把存储和监听准备好 |
| 组件 `Initialize` | http-client → network → dns-transport → dns-router → connection → router → outbound → endpoint → certificate-provider → inbound → service | **只做初始化，不监听** |
| 组件 `Start`（第一批） | outbound → dns-transport → network → connection → http-client → router → dns-router | 出站和 DNS 先可用，保证入站一开就能转发 |
| 内部服务 `Start` | cache-file、clash-api、v2ray-api | |
| NTP | ntp service | |
| 组件 `Start`（第二批） | endpoint → certificate-provider → **inbound** → service | 到这里才开始绑端口、建 TUN |
| 组件 `PostStart` | 全部 10 个组件 | 依赖关系全部就绪后的收尾 |
| 内部服务 `PostStart` | 同上 | |
| 组件 `Started` | network → dns-transport → dns-router → connection → router → outbound → endpoint → certificate-provider → inbound → service | 全部就绪信号 |
| 内部服务 `Started` | 同上 | |

「入站在第二批才 Start」正是阶段 0 那个现象的机制：`check` 只走到 `New`，而 TUN 的协议栈在 `StartStateStart` 才创建，所以缺 gvisor 标签时 `check` 通过、`run` 失败。

`Scope` 负责把错误串成人类可读的链，并管理清理顺序。每个组件第一次 `Start` 时会登记一个 child scope 和 cleanup；`Close()` 时**逆序**执行 cleanup：

```go
func (s *Scope) Start(name string, component Lifecycle, stage StartStage) error {
	// … 第一次见到这个组件就建 child scope + cleanup（close 时逆序执行）
	err = component.Start(stage, child)
	if err != nil {
		return E.Cause(err, stage, " ", name)   // 例："start inbound/tun[tun-in]: ..."
	}
}
```

所以阶段 0 那条报错能逐层读出来：

```text
start service: start inbound: start inbound/tun[tun-in]: gVisor is not included in this build
└─ cmd_run.create      └─ Scope("inbound")  └─ inbound.Manager  └─ tun 组件自己的错误
```

`E.Cause(err, "start service")` 在 `cmd_run.go` 的 `create()` 里，`start inbound` 来自 `startComponents` 传入的组件名 `"inbound"`，最后一段来自 `inbound.Manager.Start` 拼的 `"inbound/" + Type() + "[" + Tag() + "]"`。

### 五、check 的校验边界：静态的到构造为止，动态的等到连接

把前四节串起来，`check` 的覆盖范围就很清楚了：

| 检查项 | check 能否发现 | 在哪里发现 |
| --- | --- | --- |
| JSON 语法、字段名拼写、字段类型 | ✅ | 解码 + `DisallowUnknownFields` |
| 未知 `type` | ✅ | `UnmarshalJSONContext` → 注册表 |
| tag 重复（入站 / 出站+endpoint / 证书 / http client） | ✅ | `checkOptions` |
| 组件内部参数非法（端口越界、证书路径错、协议必填项缺失） | ✅ | `box.New` 里的各 `Create` |
| 规则引用的出站 tag 不存在 | ❌ | 连接匹配时，日志 `router: outbound not found: nope` |
| `detour` 指向不存在的出站 | ❌ | 首次拨号时 |
| 端口被占用、TUN 建不起来、gvisor 栈缺失 | ❌ | `Start` 阶段 |
| DNS 上游连不上 | ❌ | 首次解析时 |

实测「规则引用不存在出站」：

```bash
# route.rules[0].outbound = "nope"
/tmp/sb-lab check -c /tmp/missing-out.json; echo $?   # → 0

/tmp/sb-lab run -c /tmp/missing-out.json
curl -x http://127.0.0.1:17890 http://example.com      # → HTTP 502
```

日志：

```text
INFO  inbound/mixed[mixed-in]: inbound connection to example.com:80
ERROR router: outbound not found: nope
```

这说明**引用完整性是「用的时候才查」**：规则对象在 `router.Initialize` 时只解析条件，出站 tag 字符串原样保留，匹配命中后才去 `outboundManager.Get(tag)`。好处是配置可以先写规则后写出站、也支持组之间的互相引用；代价是配置错误会推迟到生产流量上才暴露。阶段 5 会把这条路径完整走一遍。

### 六、SIGHUP：先 check、再重建，失败不打扰旧实例

下面这张时序图是 `SIGHUP` 重载时「先校验、再关旧、后重建」的分支过程：

```mermaid
sequenceDiagram
    participant L as run 外层循环
    participant K as check 独立校验
    participant O as 当前运行实例
    L->>K: 收到 SIGHUP 后调用 check
    alt 校验失败
        K-->>L: 返回错误
        L->>L: 记 reload service，continue 内层循环
        Note over O: 旧实例继续监听服务
    else 校验通过
        K-->>L: 返回 nil
        L->>O: cancel 并 Close
        L->>L: break 回外层
        L->>L: readConfigAndMerge 后重新 create 新实例
    end
```

`cmd_run.go` 的 `run()` 是个双层循环，外层管「配置重建」，内层等信号：

```go
for {
	instance, cancel, createErr := create(options)   // ← New + Start
	if createErr != nil { return createErr }
	for {
		osSignal := <-osSignals
		if osSignal == syscall.SIGHUP {
			err = check()                             // 1. 用当前配置文件做完整校验
			if err != nil {
				log.Error(E.Cause(err, "reload service"))
				continue                              // 2. 校验失败：继续用旧实例
			}
		}
		cancel()
		err = instance.Close()                        // 3. 校验通过：关闭旧实例
		if osSignal != syscall.SIGHUP { return nil }  //    Ctrl-C / SIGTERM 直接退出
		break                                         // 4. 回外层，重新读配置 + 重建
	}
	options, err = readConfigAndMerge()
}
```

两个细节值得注意：

- **`check()` 是独立的一次 `box.New`**，和正在运行的实例无关；它不会占用端口（不 Start），所以可以在旧实例还监听时安全执行。
- **重载是「关掉重建」而不是热更新**：所有连接会断开，`cache.db` 等持久状态通过文件保留。和 mihomo 的 `PUT /configs?force=true` 是同一种语义，只是触发方式从 REST 换成了信号。

实测（`/tmp/reload.json`，先把 tag 改成 `mixed-reloaded`、端口改为 17895，再写坏 JSON）：

| 操作 | 结果 |
| --- | --- |
| `kill -HUP`（配置合法） | 旧实例关闭，新实例启动：`inbound/mixed[mixed-reloaded]: tcp server started at 127.0.0.1:17895`，17890 端口消失，新端口请求 200 |
| `kill -HUP`（配置非法） | 日志 `ERROR reload service: decode config at /tmp/reload.json: invalid character 'b' ...`，旧实例继续在 17895 服务，请求仍 200 |

## 实测记录

2026-10-23，sing-box v1.14.3（`-tags with_gvisor`），Go 1.27.1 / linux amd64：

- 字段名拼错：`decode config at /tmp/typo.json: inbounds[0].listen_portt: json: unknown field "listen_portt"`，exit 1
- 重复入站 tag：`decode config at /tmp/dup.json: duplicate inbound tag: mixed-in`，exit 1
- 未知类型：`decode config at /tmp/bad.json: inbounds[0]: unknown inbound type: nope`，exit 1
- 规则引用不存在出站：`check` exit 0；`run` 后请求返回 502，日志 `ERROR router: outbound not found: nope`
- `merge` 两个各含 `tag: direct` 出站的配置：`unmarshal merged config: duplicate outbound/endpoint tag: direct`
- `merge` 不冲突的两份配置：`inbounds` 两条都保留（17891 + 17892），`outbounds` 追加为 `direct` + `second`；两份都写了 `log` 和 `route` 时，**第一份的值生效**（`log.level=info`、`route.final=direct`）
- `kill -HUP` 合法改配置：新日志 `inbound/mixed[mixed-reloaded]: tcp server started at 127.0.0.1:17895` → `sing-box started (0.00s)`；`ss -ltn` 只剩 17895
- `kill -HUP` 非法配置：`ERROR reload service: decode config at /tmp/reload.json: invalid character 'b' looking for beginning of object key string: row 1, column 3`；旧实例端口继续返回 200

## 自测题

1. 配置里把 `listen_port` 写成 `listen_portt`，报错为什么带 `decode config` 前缀而不是 `initialize inbound`？哪一行代码保证拼错不会静默忽略？
2. `Inbound` 为什么要解码两次？第二次解码用到的结构体是从哪里拿的，拿不到会报什么？
3. `box.New` 里 inbounds 比 outbounds 先创建，但规则可以引用还没创建的出站 tag——这中间是谁把引用留到后面解析的？`check` 为什么查不出这种引用错误？
4. 一份配置只有 `inbounds`、没有任何 `outbounds` 和 `route`，启动后连接却能直连——`New` 里哪段代码兜的底？它是立即执行还是延迟执行？
5. `SIGHUP` 重载时如果新配置有语法错，进程会退出吗？旧连接和旧监听端口会怎样？

## 参考资料

- 源码工作区与学习路线：`tech/proxy/sing-box/README.md`
- 上一阶段：[sing-box 阶段 0 环境：浅克隆 v1.14.3、ldflags 版本注入、编译标签体系与最小配置跑通](2026-10-23-sing-box阶段0-环境与跑起来-浅克隆v1.14.3编译标签与最小配置.md)
- Clash 侧对应阶段：[配置如何变成内核状态：main.go → executor.Parse → ApplyConfig 分发链](../clash/2026-10-22-配置如何变成内核状态-main.go到executor.ApplyConfig的启动链.md)
- 生命周期接口：`adapter/lifecycle.go`；装配主体：根 `box.go`；配置结构：`option/options.go` + `option/inbound.go` + `option/outbound.go`
- 官方配置文档：`docs/configuration/`（随 v1.14.3 一起发布）
