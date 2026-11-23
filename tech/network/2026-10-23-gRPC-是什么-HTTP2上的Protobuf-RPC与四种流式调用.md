---
title: gRPC 是什么：HTTP/2 上跑 Protobuf 的 RPC 框架，四种流式调用与 REST 对比
date: 2026-10-23
category: tech/network
tags: [gRPC, Protobuf, HTTP/2, RPC, 微服务, 流式调用, REST]
status: open
---

## 问题

经常看到 gRPC：微服务之间用它通信、Kubernetes 的 CRI 是 gRPC、很多云原生工具都提供 gRPC 接口。它和 REST / JSON 到底差在哪？为什么要有它？什么时候不该用？

## 结论

**gRPC 不是新的传输协议，而是「用 Protobuf 定义接口 + 用 HTTP/2 传输」的一套 RPC 框架。** 名字现在通常解释为递归缩写 *gRPC Remote Procedure Calls*，2015 年由 Google 开源。

一次调用在线上就是一次 HTTP/2 请求：

| 环节 | gRPC 的约定 |
|---|---|
| 方法定位 | `:path` = `/包名.服务名/方法名` |
| 内容类型 | `content-type: application/grpc` |
| 请求体 | 5 字节前缀（1 字节压缩标志 + 4 字节大端长度）+ Protobuf 字节 |
| 调用结果 | HTTP 状态通常是 200，真正的结果在 **trailers** 的 `grpc-status` / `grpc-message` |
| 超时 | `grpc-timeout` 请求头 |
| 流式 | 一个 HTTP/2 stream 上多个 DATA 帧，一个 DATA 帧一条消息 |

它的核心价值：**强类型接口 + 跨语言代码生成 + 二进制高效 + HTTP/2 多路复用 + 原生流式 + 统一超时和错误码**。

代价也很明确：**浏览器不能直接调**（要 gRPC-Web 加代理）、报文不可读、调试门槛比 `curl` 高、对代理和负载均衡有额外要求。

## 详细分析

### 一、gRPC 由三块拼成：IDL、序列化、传输

```text
┌──────────────┐   protoc     ┌──────────────────┐
│  .proto 文件  │ ──────────▶ │ 各语言客户端/服务端 │
│ 服务 + 消息定义 │  代码生成    │ stub / skeleton   │
└──────────────┘              └────────┬─────────┘
                                       │ Protobuf 序列化
                                       ▼
                              ┌──────────────────┐
                              │ HTTP/2（多路复用） │
                              └──────────────────┘
```

三块各管一件事：

1. **IDL（接口定义语言）**：`.proto` 文件写清楚有哪些服务、方法、参数和返回值。这是唯一事实来源，客户端和服务端都从它生成代码。
2. **Protobuf（序列化）**：消息按字段编号压成二进制，不带字段名，体积比等价 JSON 小，解析也更快。
3. **HTTP/2（传输）**：提供多路复用、头部压缩（HPACK）、流控、双向流。gRPC 直接复用这些能力，所以不需要自己造传输层。

关键认知：**gRPC 的「魔法」很少，大部分是 HTTP/2 的标准行为加一层很薄的帧格式。** 下面会用手工构造的请求证明这一点。

### 二、Protobuf 编码：字段编号 + wire type

先看一条最小的消息：

```proto
message HelloRequest {
  string name = 1;
}
```

`name = "gRPC"` 序列化后是 6 个字节：

```text
0a 04 67 52 50 43
│  │  └─────────── "gRPC" 的 ASCII
│  └────────────── 长度 4
└───────────────── tag：字段号 1，wire type 2
```

tag 的算法是：

```text
tag = (field_number << 3) | wire_type
0x0a = (1 << 3) | 2 = 8 + 2
```

常用 wire type：

| 值 | 类型 | 典型场景 |
|---|---|---|
| 0 | varint | int32/int64/bool/enum |
| 1 | 64-bit | fixed64/double |
| 2 | length-delimited | string/bytes/嵌套消息 |
| 5 | 32-bit | fixed32/float |

数字类型的编码更省：`CountReply { int32 value = 3 }` 序列化后是 `08 03`——`08` 是「字段 1，varint」，`03` 是值。

**proto3 的坑：默认值不上线。** `value = 0` 序列化出来是**空字节**，不是 `08 00`。所以接收端拿到 0 时，分不清「对方明确传了 0」还是「对方根本没设置」。需要区分时，字段加 `optional`（proto3 的显式存在性）。

### 三、一次 unary 调用在线上长什么样

用 Python 写一个 `SayHello` 服务，客户端走本地 TCP 代理，抓到的 HTTP/2 帧如下（HPACK 头部里的明文字符串已解出）：

```text
C->S HTTP/2 preface: b'PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n'
C->S HEADERS stream=1
     :path: /demo.Greeter/SayHello
     :authority: 127.0.0.1:50052
     content-type: application/grpc
     te: trailers
     grpc-timeout: 2S
     user-agent: grpc-python/1.84.1 grpc-c/56.0.0
C->S DATA stream=1 len=11
     00 00 00 00 06 0a 04 67 52 50 43
S->C HEADERS stream=1
     :status: 200
     content-type: application/grpc
S->C DATA stream=1 len=19
     00 00 00 00 0e 0a 0c 48 65 6c 6c 6f 2c 20 67 52 50 43 21
S->C HEADERS stream=1 flags=END_STREAM   ← trailers
     grpc-status: 0
     grpc-message:
```

逐段拆：

- **请求体 11 字节** = 5 字节 gRPC 前缀 + 6 字节 Protobuf。前缀里 `00` 表示未压缩，`00 00 00 06` 是大端消息长度，后面正好是 `0a 04 "gRPC"`。
- **响应体 19 字节** = 5 字节前缀 + 14 字节 Protobuf，`0a 0c` 后面是 `Hello, gRPC!`（12 字节）。
- **trailers** 是第二个 HEADERS 帧，带 `END_STREAM`。这是 gRPC 和普通 REST 最大的外观差异：HTTP 状态码永远是 200，业务状态放在 trailers 里。这样服务端可以先持续发数据，最后再给最终状态。

用 `curl` 手工构造同样的帧也能调通，不需要 gRPC 库：

```bash
# 请求体：压缩标志 0 + 长度 6 + Protobuf（字段 1，字符串 "grpc"）
printf '\x00\x00\x00\x00\x06\x0a\x04grpc' > req.bin

curl -s --http2-prior-knowledge -D - -o resp.bin \
  -H 'content-type: application/grpc' \
  -H 'te: trailers' \
  --data-binary @req.bin \
  http://127.0.0.1:50051/demo.Greeter/SayHello

od -An -tx1 resp.bin
# 00 00 00 00 0e 0a 0c 48 65 6c 6c 6f 2c 20 67 72 70 63 21
```

响应头里能看到 `grpc-status: 0`。反过来，**用 HTTP/1.1 请求同一个服务会直接失败**——gRPC 依赖 HTTP/2 的 stream、trailers 和帧机制，没有 HTTP/1.1 兼容模式。

### 四、四种调用方式

`.proto` 里用 `stream` 关键字区分：

```proto
service Greeter {
  // 1. 一元调用：一请求一响应
  rpc SayHello (HelloRequest) returns (HelloReply);

  // 2. 服务端流：一请求，多响应
  rpc CountDown (CountRequest) returns (stream CountReply);

  // 3. 客户端流：多请求，一响应
  rpc Upload (stream Chunk) returns (UploadResult);

  // 4. 双向流：多请求，多响应，互相独立
  rpc Chat (stream Message) returns (stream Message);
}
```

| 模式 | 方向 | 典型场景 |
|---|---|---|
| Unary | 1 → 1 | 普通 API 调用、查库、下单 |
| Server streaming | 1 → N | 日志推送、大结果集分页、进度上报 |
| Client streaming | N → 1 | 大文件分块上传、批量写入 |
| Bidirectional | N ↔ N | 聊天、实时协作、双向遥测 |

服务端流在线上就是**同一个 stream 上连续多个 DATA 帧**。抓包里 `CountDown(from=3)` 的响应：

```text
S->C DATA stream=3  00 00 00 00 02 08 03   ← value=3
S->C DATA stream=3  00 00 00 00 02 08 02   ← value=2
S->C DATA stream=3  00 00 00 00 02 08 01   ← value=1
S->C DATA stream=3  00 00 00 00 00         ← value=0，proto3 默认值 → 空消息
S->C HEADERS stream=3 flags=END_STREAM     ← trailers，结束
```

每个 DATA 帧可以装一条或多条消息；接收端按 5 字节前缀切分。流结束由 `END_STREAM` 标志和 trailers 表示，不靠关闭 TCP 连接。

### 五、和 REST / JSON 的对比

| 维度 | gRPC | REST + JSON |
|---|---|---|
| 接口契约 | `.proto` 强类型，编译期检查 | OpenAPI 可选，运行时才暴露问题 |
| 代码生成 | 官方支持多语言，一条命令 | 依赖第三方生成器 |
| 报文格式 | Protobuf 二进制，体积小、解析快 | 文本 JSON，人可读 |
| 传输 | 必须 HTTP/2 | HTTP/1.1 即可 |
| 浏览器直调 | 不行，需要 gRPC-Web + 代理 | 天然支持 |
| 流式 | 四种模式原生支持 | 通常靠 SSE / WebSocket / chunked 自己拼 |
| 缓存 | 不适合 HTTP 缓存（POST + 二进制） | GET + ETag / Cache-Control 成熟 |
| 调试 | grpcurl + server reflection，或抓包 | `curl`、浏览器 DevTools 直接看 |
| 负载均衡 | 需要 L7（HTTP/2 感知），L4 会把长连接钉死在一台后端 | L4/L7 都容易 |
| 超时/错误码 | 框架统一（`grpc-timeout`、16 个状态码） | 每个团队自己约定 |

几个容易被夸大的点：

- **「gRPC 一定比 REST 快」不成立。** 小报文、内网、低 QPS 时，JSON 的解析开销可以忽略；gRPC 的优势主要来自 HTTP/2 多路复用、长连接和二进制编码，在**高并发、大报文、多语言**场景才明显。
- **HTTP/2 的多路复用只解决 HTTP 层的队头阻塞。** 底层仍是 TCP，丢包时所有 stream 一起等重传（HTTP/3 的 QUIC 才解决这个问题）。gRPC 也支持跑在 HTTP/3 上，但不是默认。
- **gRPC 的流式不是「无限推送」**。它有流控窗口和默认 4 MiB 的单消息上限，传大文件要分块。

### 六、错误处理：HTTP 200 + grpc-status

正常 RPC 层错误通常仍返回 HTTP 200，真正的状态在 trailers：

| grpc-status | 名称 | 含义 |
|---|---|---|
| 0 | OK | 成功 |
| 1 | CANCELLED | 调用方取消 |
| 2 | UNKNOWN | 未知错误 |
| 3 | INVALID_ARGUMENT | 参数不合法 |
| 4 | DEADLINE_EXCEEDED | 超时 |
| 5 | NOT_FOUND | 找不到 |
| 6 | ALREADY_EXISTS | 已存在 |
| 7 | PERMISSION_DENIED | 无权限 |
| 8 | RESOURCE_EXHAUSTED | 资源耗尽/限流 |
| 9 | FAILED_PRECONDITION | 状态不满足前置条件 |
| 10 | ABORTED | 并发冲突中止 |
| 11 | OUT_OF_RANGE | 越界 |
| 12 | UNIMPLEMENTED | 方法未实现 |
| 13 | INTERNAL | 内部错误 |
| 14 | UNAVAILABLE | 服务不可用，通常可重试 |
| 15 | DATA_LOSS | 数据丢失/损坏 |
| 16 | UNAUTHENTICATED | 未认证 |

调用不存在的方法，服务端返回的就是 12：

```text
code = StatusCode.UNIMPLEMENTED | numeric = 12 | details = Method not found!
```

超时通过请求头传递，单位是 `H/M/S/m/u/n`：

```text
grpc-timeout: 2S
```

服务端收到后应据此中止工作；超时后客户端拿到 `DEADLINE_EXCEEDED`。这比 REST 里各写各的 `timeout` 参数统一得多。

### 七、最小可运行示例（Python）

`demo.proto`：

```proto
syntax = "proto3";
package demo;

service Greeter {
  rpc SayHello (HelloRequest) returns (HelloReply);
  rpc CountDown (CountRequest) returns (stream CountReply);
}

message HelloRequest { string name = 1; }
message HelloReply { string message = 1; }
message CountRequest { int32 from = 1; }
message CountReply { int32 value = 1; }
```

生成代码并启动：

```bash
python3 -m venv .venv
.venv/bin/pip install grpcio grpcio-tools
.venv/bin/python -m grpc_tools.protoc -I. --python_out=. --grpc_python_out=. demo.proto
```

服务端：

```python
from concurrent import futures
import grpc
import demo_pb2 as pb
import demo_pb2_grpc as pb_grpc

class Greeter(pb_grpc.GreeterServicer):
    def SayHello(self, request, context):
        return pb.HelloReply(message=f"Hello, {request.name}!")

    def CountDown(self, request, context):
        for i in range(getattr(request, "from"), -1, -1):
            yield pb.CountReply(value=i)

server = grpc.server(futures.ThreadPoolExecutor(max_workers=4))
pb_grpc.add_GreeterServicer_to_server(Greeter(), server)
server.add_insecure_port("127.0.0.1:50051")
server.start()
server.wait_for_termination()
```

客户端：

```python
import grpc
import demo_pb2 as pb
import demo_pb2_grpc as pb_grpc

with grpc.insecure_channel("127.0.0.1:50051") as channel:
    stub = pb_grpc.GreeterStub(channel)
    print(stub.SayHello(pb.HelloRequest(name="gRPC"), timeout=2).message)
    for r in stub.CountDown(pb.CountRequest(**{"from": 3})):
        print(r.value, end=" ")
```

输出的 `SayHello` 响应就是前面抓包里的 `Hello, gRPC!`。

**一个实测踩到的坑**：proto 字段名用了 `from` 这个 Python 关键字，生成代码里字段名仍是 `from`，没法写 `msg.from`（语法错误），只能用 `getattr(request, "from")` 或 `CountRequest(**{"from": 3})`。字段命名要避开目标语言的关键字——同一个 proto 会生成多种语言的代码，这类冲突很难全部避开。

### 八、什么时候该用、什么时候不该用

**适合：**

- 内部微服务之间高频、低延迟、强契约的调用
- 多语言栈，需要一套 IDL 生成各语言客户端
- 需要服务端流 / 双向流的场景（日志、推送、实时协作）
- 移动端到后端：二进制报文省流量，接口变更由代码生成兜底

**不适合：**

- **面向浏览器的公开 API**：浏览器拿不到 HTTP/2 trailers，需要 gRPC-Web + Envoy 之类代理做转换
- **简单 CRUD、需要 HTTP 缓存的场景**：GET + ETag 的组合更省事
- **需要人肉调试、第三方随时接入的开放接口**：JSON + OpenAPI 的门槛低得多
- **基础设施不支持 HTTP/2 的环境**：老代理、某些 L4 负载均衡会直接破坏 gRPC

相关阅读：gRPC 的报文最终仍是 HTTP/2 帧，想看清请求行、头部、body 的对应关系，见 [HTTP 报文结构与 curl 参数映射](2026-09-29-HTTP-报文结构与curl-参数映射.md)；手工调试 gRPC 之外的 HTTP 接口见 [curl 常用参数与替代 Postman](2026-09-29-curl-常用参数与替代Postman.md)。

## 实测记录

环境：Python 3.13.5，grpcio 1.84.1，protobuf 7.36.2，curl 8.14.1（nghttp2 1.64.0）。

**1. 一元调用抓包**（客户端 → 本地日志代理 → 服务端）：

```text
C->S HTTP/2 preface: b'PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n'
C->S HEADERS stream=1 strings=[':path', '/demo.Greeter/SayHello', ':authority',
  '127.0.0.1:50052', 'content-type', 'application/grpc', 'trailers',
  'grpc-accept-encoding', 'identity, deflate, gzip', 'grpc-timeout', '2S',
  'user-agent0grpc-python/1.84.1 grpc-c/56.0.0 (linux; chttp2)']
C->S DATA stream=1 len=11 grpc_compressed=0 grpc_msg_len=6 payload=0a0467525043
S->C HEADERS stream=1 strings=['content-type', 'application/grpc', ...]
S->C DATA stream=1 len=19 grpc_compressed=0 grpc_msg_len=14
     payload=0a0c48656c6c6f2c206752504321
S->C HEADERS stream=1 flags=0x05 strings=['grpc-status', 'grpc-message']
```

**2. curl 手工构造 gRPC 帧**：

```text
HTTP/2 200
content-type: application/grpc
grpc-accept-encoding: identity, deflate, gzip
grpc-status: 0
grpc-message:

resp.bin:
00 00 00 00 0e 0a 0c 48 65 6c 6c 6f 2c 20 67 72 70 63 21
```

`00` 未压缩，长度 14，payload 解出 `Hello, gRPC!`。

**3. HTTP/1.1 访问同一服务**：

```text
HTTP版本=0 状态=000
```

连接直接失败，说明 gRPC 不走 HTTP/1.1。

**4. 服务端流的帧序列**（`CountDown(from=3)`）：

```text
S->C DATA stream=3 len=7 payload=0803
S->C DATA stream=3 len=7 payload=0802
S->C DATA stream=3 len=7 payload=0801
S->C DATA stream=3 len=5 grpc_msg_len=0 payload=
S->C HEADERS stream=3 flags=0x05
```

最后一条 `value=0` 因 proto3 默认值规则序列化为空消息，但 gRPC 帧仍保留 5 字节前缀。

**5. 未知方法**：

```text
code = StatusCode.UNIMPLEMENTED | numeric = 12 | details = Method not found!
```

## 参考资料

- [gRPC 官方文档](https://grpc.io/docs/)
- [Protocol Buffers 编码指南](https://protobuf.dev/programming-guides/encoding/)
- [RFC 9113 — HTTP/2](https://www.rfc-editor.org/rfc/rfc9113)
- [gRPC 状态码说明](https://grpc.io/docs/guides/status-codes/)

## 一句话总结

gRPC 把接口契约交给 `.proto`、把序列化交给 Protobuf、把传输交给 HTTP/2，自己只加一层薄薄的帧格式和状态码——选它图的是强契约与流式，不用它多半卡在浏览器和调试门槛上。
