---
title: 入站 listener 如何把连接变成 Metadata：mixed 首字节协议探测实测、HTTP/SOCKS 两条入站路径对照
date: 2026-10-22
category: tech/network/proxy/clash
tags: [mihomo, 源码阅读, listener, HTTP代理, SOCKS5]
status: resolved
---

## 问题

阶段 2 里每条连接都以 `Tunnel.HandleTCPConn(conn, metadata)` 进入内核——但这个 metadata 是入站「变」出来的。要看：

1. **mixed 端口同时收 HTTP 代理、SOCKS4、SOCKS5、TLS**——协议是怎么用一个首字节分出来的？
2. HTTP CONNECT 与 plain GET 两条子路径分别在哪个函数落到 tunnel？（plain GET 看似不经规则）——它到底经不经？
3. 与我们自己写的 `examples/toy_proxy.py`（100 行 HTTP CONNECT 实现）的结构差异在哪，哪些被砍了？

## 结论

**入站的全部职责就是「认协议 + 把目标地址、来源、入口类型填进 `inbound.NewXxx()` 造 Metadata」**，自身不做任何规则判断：

- `listener/listener.go` 是**编排层**：配置 → `ReCreateXxx()`（锁内对比旧地址，同址保留、异址重建，`portIsZero` 即关闭）→ 每 ReCreate 一个协议；
- `listener/mixed/mixed.go` 是**复用探测器**：`Peek(1)` 看首字节——`0x04`=SOCKS4、`0x05`=SOCKS5、**其余全部当 HTTP**（含 TLS ClientHello 0x16）；
- `listener/http/proxy.go` 里两条路径：**CONNECT → 回 200 Connection established → `inbound.NewHTTPS` 递进 tunnel**；**plain GET → 内部 HTTP client 的 Transport.DialContext 用 `N.Pipe()` 自拨号 → `inbound.NewHTTP` 再递进 tunnel**（都经过规则匹配，实测日志证实 plain GET 也打 `match Match using DIRECT`）；
- `adapter/inbound/{http,https}.go` 只是 20 行的「填表函数」，核心逻辑在 `parseSocksAddr`/`parseHTTPAddr`：给 Metadata 填 Host/DstIP/DstPort/Type/RawSrc/DstAddr，然后 `ApplyAdditions`（WithSrcAddr/InAddr/InName/InUser）；
- `Addition` 函数式选项让**同一个 Metadata 构造函数**服务所有入站变体（壳层 listener、tunnels 配置、不同 AuthStore）。

四个真实首字节探针实测：SOCKS5 回 `05 00` 方法协商字节；HTTP GET 被代理转发到 200 响应；SOCKS4 与 TLS 首包因协议内协商卡 timeout（结果同样是「没有 HTTP 响应」就证明探测器判定正确）。

## 详细分析

### 一、编排层 listener.go：ReCreate + 保留判定

`executor.ApplyConfig → updateListeners → ReCreateHTTP/ReCreateSocks/ReCreateMixed/…`（`listener.go:200`-`525`），每个函数一个 `XxxMux` 互斥锁。mixed 的完整判定（`listener.go:443-494`）：

```go
addr := genAddr(bindAddress, port, allowLan)   // bindAddress="*", allow-lan=false → 127.0.0.1
if mixedListener != nil {
    if mixedListener.RawAddress() != addr {
        mixedListener.Close(); mixedListener = nil             // 地址变了 → 重建
    } else {
        shouldTCPIgnore = true                                  // 同址 → 保留 TCP
    }
}
// UDP 监听同样判定（socks.NewUDP）
if shouldTCPIgnore && shouldUDPIgnore { return }                // 同址 → 不动，热重载不抖动
if portIsZero(addr) { return }                                  // 端口=0 → 关闭不启
mixedListener, err = mixed.New(addr, tunnel)
mixedUDPLister, err = socks.NewUDP(addr, tunnel)
```

这就是面板热重载时「mixed 监听器不变」的源码语义：**重建只在地址变化时发生**，reloading 只换 provider/proxies/rules，监听器只在需要时切换。

### 二、mixed 的首字节探测器

`listener/mixed/mixed.go:140-165`：

```go
go func() {
    for {
        c, err := ml.listener.Accept()
        ...
        store := config.AuthStore
        if !inbound.IsRemoteAddrDisAllowed(c.RemoteAddr()) {     // skip-auth-prefixes / lan-disallowed
            _ = c.Close(); continue
        }
        go handleConn(c, tunnel, store, additions...)           // 每连接一个 goroutine
    }
}()

func handleConn(conn net.Conn, tunnel C.Tunnel, store auth.AuthStore, additions ...inbound.Addition) {
    bufConn := N.NewBufferedConn(conn)         // 有 Peek 能力的缓冲 conn
    head, _ := bufConn.Peek(1)
    switch head[0] {
    case socks4.Version:   // 0x04
        socks.HandleSocks4(bufConn, tunnel, store, additions...)
    case socks5.Version:   // 0x05
        socks.HandleSocks5(bufConn, tunnel, store, additions...)
    default:
        http.HandleConn(bufConn, tunnel, store, additions...)
    }
}
```

**实测**（四条探针打 7890）：

| 首包 | 结果 | 判定依据 |
| --- | --- | --- |
| `\x05\x01\x00`（SOCKS5 握手） | 回 `0500` | 进入 SOCKS5 分支并回方法协商 |
| `GET http://example.com/ HTTP/1.1…` | 收到完整 HTTP 200 响应 | 进入 HTTP 分支，内核代为转发 |
| `\x04\x01\x00\x50…`（SOCKS4 半个握手） | timeout | 进入 SOCKS4 分支但请求体不完整，连接挂起 |
| `\x16\x03\x01…`（TLS ClientHello 首字节 0x16） | timeout | 进入 HTTP 分支但 GET 请求行解析失败，连接无响应 |

注意 0x16 **不是** HTTP 的合法方法名起始，但 mixed 探测器**不排除它**——所以 TLS ClientHello 会掉进 HTTP 分支解析失败。也就是说 mixed 的设计哲学是「SOCKS 两个整数识别、其他全按 HTTP」，对非 HTTP 客户端给出的是「出错连接」而非协议协商——这和阶段 0 用 `curl` 只用 mixed 端口就能跑通完全吻合。

### 三、HTTP 入站两条路径的完整对照

`listener/http/proxy.go · HandleConn`（for loop 接受 keep-alive）：

**路径 A：CONNECT（HTTPS 隧道，和 curl chrome 一致）**

```go
resp, user := authenticate(request, authenticator)   // Proxy-Authorization Basic
if trusted {
    if request.Method == http.MethodConnect {
        fmt.Fprintf(conn, "HTTP/1.1 %03d %s\r\n\r\n", 200, "Connection established")
        tunnel.HandleTCPConn(inbound.NewHTTPS(request, conn, additions...))
        return     // hijack connection —— 往后的字节全交给双向通道
    }
    ...
}
```

**路径 B：plain GET（http:// 目标不经 CONNECT，classic 代理语义）**

```go
$client在 newClient 时注入：
Transport.DialContext = func(ctx, network, address) (net.Conn, error) {
    dstAddr := socks5.ParseAddr(address)         // "example.com:80" → AtypDomainName 编码
    left, right := N.Pipe()                       // 内存管道 = 一个 IS-BACK "内芯"连接
    go tunnel.HandleTCPConn(inbound.NewHTTP(dstAddr, srcConn, right, additions...))
    return left, nil
}
// 接下来 resp, err = client.Do(request) —— client像平常一样出站拨号应答
```

**关键事实（实验核实）**：plain GET 依然会出 `[TCP] ... match Match using DIRECT` 日志——那来自内部 client 的 DialContext 走 tunnel HandleTCPConn（`listener/http/client.go:38`）。**两条 HTTP 子路径都会通过规则匹配**，只是 metadata.Type 不同：CONNECT（`HTTPS`）与 plain GET（`HTTP`）阶段 3 的实测已有 type 佐证。

**keep-alive 的四种响应标志**（`proxy.go:131-142`）：`resp.Close`、`Proxy-Connection: keep-alive`、`Connection: keep-alive`、`Keep-Alive: timeout=4`——这些处理对 学「协议加壳」很有用，是 shell 版（Clash 旧内核）简化掉的。

### 四、toy_proxy.py 对照：等效改写注记

按逐段等价对照（参照 `examples/toy_proxy.py` 的 HTTP CONNECT-only 实现）：

| toy_proxy.py | mihomo 对应 | 差异说明 |
| --- | --- | --- |
| `accept()` 循环 | mixed.go Accept 循环 | mihomo 有 skip-auth / lan 地址白名单 |
| 逐字节 `read_request_line()` 解析 | `ReadRequest(conn.Reader())`（标准库） | mihomo fork 了 `metacubex/http` 库，支持 proxy 语义 |
| `socks5_handle()` 未实现 | tcp.go HandleSocks5 | 混合入站探测我用第一行字节 |
| `# only HTTP CONNECT` 注释 | proxy.go 的 isUpgradeRequest 分支（WebSocket upgrade 走双向拷贝） | 砍去的部分 |
| `threads=1` 串行 | 每连接一个 goroutine | 等效但并发能力本质不同 |
| 回 200 后直接 io 双向拷贝 | 回 200 后 `tunnel.HandleTCPConn` → tunnel 处理 | toy 只能直连，mihomo 进规则匹配 |

**从 toy 到 mihomo 的最大一步**：toy 直接 `socket.connect(target)` **出站**；mihomo 多出一条 `Protocol TUNNEL = tunnel/proxy`：把「这个客户端连接」作为参数输入 `tunnel.HandleTCPConn`，由内核决定出站（DIRECT/REJECT/节点）——**入站代码完全不知出站实现**。

### 五、Addition：一个 Metadata 构造函数服务所有入站变体

`adapter/inbound/addition.go`：**构造 metadata 的函数签名固定**（`NewHTTP/NewSocket/NewHTTPS` 全同），而**每个 listener 从各自位置传 addition**：

```go
WithSrcAddr(net.Addr)      // SrcIP/SrcPort 来源
WithInName("DEFAULT-MIXED")   // 入站名（tunnels 配置 named inbound）
WithSpecialRules("")          // tunnels inbound 计算 sub-rules 命名空间
WithSpecialProxy("")          // tunnels inbound 指定固定出口
WithInUser(user)              // HTTP basic auth 代理用户
```

阶段 2 的 rematch、阶段 8 的 tunnels 全都吃这些字段。**一个 NewXxx 不变、addition 组合可变**的模式意味着——想给新入站加个字段（如入站 TFO 信息、bypass 标记），无需改 Metadata 结构（constant/）或 Match 逻辑（tunnel），**只造一个 Addition**。

### 数据流小结

```text
Accept → 新 BufferedConn → Peek(1)
   ├ 0x04 → HandleSocks4 → inbound.NewSocket(Type=SOCKS4) ─┐
   ├ 0x05 → HandleSocks5 Connection established → NewHTTPS(Type=HTTPS)│
   └ 其他 → http.HandleConn
        ├ CONNECT   → client.Do → Transport.DialContext → N.Pipe → NewHTTP(Type=HTTP)│
        └ plain GET → 回 200 后直接双向互拷（CONNECT 劫持）  或══│
                                                                        ▼
                                                          tunnel.HandleTCPConn(conn, metadata)
```

## 关于一次实验失误的记录

本阶段第一次对照时曾打出 `doesn't match any rule using DIRECT` 日志，让排查陷入歧途：根因不是代码，**是 &lt;未 kill 干净的旧内核实例仍在监听 7890&gt; 导致新启动的实例 bind 失败**、curl 打到了旧进程上，日志和流程两者都失真。pkill -f 的模式匹配误伤外层 shell（exit 144）让 kill 「看起来成功」但 mihomo 存活。

**教训：跑内核实验前先只跑一个实例**：`pgrep -x mihomo-lab`（用 -x 就不会自伤外层 shell），`ss -tlnp | grep 7890` 用 -l 确认端口绑定归属。

## 参考资料

- 前置：[配置如何变成内核状态](../2026-10-22-配置如何变成内核状态-main.go到executor.ApplyConfig的启动链.md)（updateListeners 建入口的过程）、[一条 TCP 连接在 tunnel 里的生命周期](../2026-10-22-一条TCP连接在tunnel里的生命周期-插桩验证handleTCPConn九步.md)（HandleTCPConn 消费 metadata）
- 后续对照：阶段 5 rules/ 消费 metadata 的流程；以及 trojan server 入站（同 mixed 结构：Accept → Per-link Per-link goroutine → NewXxx metadata 递进）
- toy_proxy.py：`tech/network/proxy/clash/examples/toy_proxy.py`，需先跑通再对比
- 源码：`listener/listener.go`（编排）、`listener/mixed/mixed.go`（host 探测）、`listener/http/{proxy,client}.go`（HTTP 入站两条路径）、`adapter/inbound/{http,https,addition,util}.go`

## 自测题

1. mixed detect 用的是哪个函数探测首字节？为什么 0x16（TLS ClientHello）掉进 HTTP 分支而不是「其他 HTTP-Socks-Socks」？
2. plain GET via HTTP proxy 是哪个函数把它拨号 → tunnel？它为什么不像 CONNECT 那样「劫持链接」？
3. `withRange skip-auth-prefixes`（含局域网白名单）在 Accept 循环中的哪一步生效？unauthorized 报文打到 skip-auth 网段外会怎样？
4. `WithSpecialRules("")` / `WithSpecialProxy("")` 这两个 Addition 默认都传空——它们什么时候会变非空（阶段 8 的 tunnels inbound）？
5. 热重载时 mixed 监听器什么时候保留、什么时候重建？`portIsZero(addr)` 是什么语义？
