---
title: curl 常用参数与替代 Postman：一条命令顶掉整个 Postman
date: 2026-09-29
category: tech/network
tags: [curl, HTTP, Postman, 命令行, API调试, 排错, 脚本]
status: open
---

## 问题

Postman 用来发 HTTP 请求、调 API。但它是个 GUI 应用，**要装、要登录、不能在 SSH 上直接跑、不能塞进 shell 脚本**。

curl 能不能顶替它？哪些能、哪些顶不了？常用参数怎么组织才不变成一坨记忆负担？

## 结论

**能顶掉 Postman 约 80% 的日常使用场景，而且在你真正会反复用到的那些场景里（排障、脚本化、CI、SSH 到跳板机）反而更强。**

顶不掉的是**工作区管理**那一层：集合、环境变量、断言/测试脚本、Mock Server、请求历史、团队共享、WS/SSE 调试。

**真正的高价值不是「curl 能发 POST」，而是这四个只有 curl 能做的事**：

| 能力 | 参数 | 为什么 Postman 给不了 |
|---|---|---|
| **把耗时拆成 DNS/TCP/TLS/首字节** | `-w '%{time_*}'` | Postman 只有一个总耗时数字 |
| **把一次请求的全部元数据导成 JSON** | `-w '%{json}'` | 这是最接近 Postman 响应面板的东西 |
| **看线上真实报文**（请求行/头/body 逐字节） | `--trace-ascii` | Postman 显示的是它自己重构的请求 |
| **绕过 DNS 钉住 IP** | `--resolve` | 排查「A/AAAA 配错」「要不要走 CDN」的唯一手段 |

**判断标准很简单**：如果这件事是**一次性的、要看响应的** → 用 Postman；如果这件事是**要重复做、要进脚本、要在只有 SSH 的机器上做、要定位是网络还是服务端的问题** → 用 curl。

## 详细分析

本文的输出在 Debian 13 / curl 8.14.1 / OpenSSL 3.5.7 上取得。

```console
$ curl --version
curl 8.14.1 (x86_64-pc-linux-gnu) libcurl/8.14.1 OpenSSL/3.5.7 zlib/1.3.1
  brotli/1.1.0 zstd/1.5.7 libidn2/2.3.8 libpsl/0.21.2 libssh2/1.11.1
  nghttp2/1.64.0 nghttp3/1.8.0 ...
Features: alt-svc AsynchDNS brotli GSS-API HSTS HTTP2 HTTP3 HTTPS-proxy IDN
          IPv6 Kerberos Largefile libz NTLM PSL SPNEGO SSL threadsafe
          TLS-SRP UnixSockets zstd
```

### 零、先搭个本地 echo server（不然只能对着公网试）

大部分 API 调试不需要真接口。**一个 40 行的 echo server 能让你离线复现本篇所有例子**：

```python
#!/usr/bin/env python3
"""最小 HTTP echo server：把 method/path/headers/body 原样回显。够用来练 curl。"""
import json
from http.server import BaseHTTPRequestHandler, HTTPServer

class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"          # 保持连接，才能看到 keep-alive
    def _handle(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n).decode("utf-8", "replace") if n else ""
        out = json.dumps({
            "method": self.command,
            "path": self.path,
            "headers": dict(self.headers),
            "body": body,
        }, ensure_ascii=False, indent=2).encode()
        code = self.path.strip("/").split("/")[0]
        if code.isdigit() and 100 <= int(code) <= 599:      # /404 -> 返回 404
            self.send_response(int(code)); self.send_header("Content-Type","application/json")
            self.send_header("Content-Length", str(len(out))); self.end_headers()
            self.wfile.write(out)
        elif self.path.startswith("/redirect"):
            self.send_response(302); self.send_header("Location", "/get")
            self.send_header("Content-Length","0"); self.end_headers()
        elif self.path.startswith("/slow"):
            import time; time.sleep(10); self.send_response(200)
            self.send_header("Content-Length","0"); self.end_headers()
        else:
            self.send_response(200)
            self.send_header("Content-Type","application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers(); self.wfile.write(out)
    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = _handle
    def log_message(self, *a): pass                          # 静音

HTTPServer(("127.0.0.1", 18080), H).serve_forever()
```

```bash
python3 echo.py &
curl -s http://127.0.0.1:18080/get
```

`protocol_version = "HTTP/1.1"` 那一行很关键：不写的话每个请求都新建连接，测不出复用。路径里的**首段数字会被当成状态码**（`/404` → 返回 404），后面用得到。

### 一、最小可用集：5 个参数够日常 90%

```bash
# 1. GET，直接看 body
curl https://example.com

# 2. 只要响应头（HEAD，请求不发 body）
curl -I https://postman-echo.com/get
# HTTP/2 200
# content-type: application/json; charset=utf-8
# content-length: 185
# x-envoy-upstream-service-time: 5      ← 服务端自己花的 5ms，排障很有用

# 3. 头 + body 都要
curl -i https://postman-echo.com/get

# 4. 只要状态码（探活、写脚本用）
curl -s -o /dev/null -w '%{http_code}\n' https://example.com

# 5. 安静模式：-s 去进度条，-S 保留错误信息
curl -sS https://example.com
```

**`-s` 和 `-S` 要一起写**。单独 `-s` 会把错误信息也吞掉——连接失败时屏幕上什么都不显示，脚本里尤其致命。`-sS` = 静默但保留报错。

### 二、发请求：方法、body、Content-Type 三件事

数据有两条路（`-d` 表单、`-F` multipart）加一个特例（JSON），**选错了 Content-Type 对端就会 400**：

> 这一节讲「用什么参数」。**参数具体怎么变成报文字节**（请求行、`Content-Length` 怎么算、multipart 的 boundary 长什么样、HTTP/2 里请求行为什么消失）见 [HTTP 报文结构与 curl 参数映射](./2026-09-29-HTTP-报文结构与curl-参数映射.md)。

```bash
# ① 表单：-d 自动补上 POST + application/x-www-form-urlencoded
curl -s http://127.0.0.1:18080/post -d 'name=gyc'
#   → Content-Type: application/x-www-form-urlencoded
#   → form: {"name": "gyc"}

# ② JSON：--json 一条顶三条（curl 8.82+ 才有，8.14 可用）
curl -s --json '{"user":{"id":1,"tags":["a","b"]}}' http://127.0.0.1:18080/post
#   → Content-Type: application/json
#   → Accept: application/json        ← --json 顺手也加了 Accept
#   → body 原样送出，换行也不会变形

# ③ 文件上传：-F 是 multipart，-T 是裸 body（PUT 语义）
curl -s -F 'file=@up.txt' -F 'label=说明' http://127.0.0.1:18080/post
#   → Content-Type: multipart/form-data; boundary=------------------------wgsKy8J...
curl -s -T up2.txt http://127.0.0.1:18080/put
#   → method: PUT, body: 'file-content\n'
```

**换方法：优先用 `-d` 的隐含 POST，其他方法才用 `-X`**

```bash
curl -s -X PUT -H 'Content-Type: text/plain' -d 'raw body' http://127.0.0.1:18080/put
```

`-X` 只是**改请求行上的方法字符串**，它不会帮你补 body、不会帮你补 Content-Type。所以「`curl -X POST url`」这种只改方法的写法很脆弱：服务端会收到一个**既没有 body 也没有 Content-Length** 的请求。实测对比：

```console
$ curl -s -X PATCH http://127.0.0.1:18080/p | ...
method: PATCH | cl: None | ct: None      ← 头都没有
$ curl -s --json '{}' -X PATCH http://127.0.0.1:18080/p | ...
method: PATCH | cl: 2  | ct: application/json   ← 完整
```

**二进制 / 保留换行要用 `--data-binary`**，`-d` 会把 `@` 当文件、把换行吃掉：

```console
$ printf 'line1\nline2' > b.txt
$ curl -s --data-binary @b.txt http://127.0.0.1:18080/post | ...
body: 'line1\nline2'      ← 换行保住了
```

**拼 query 参数用 `-G` + `--data-urlencode`**，不要手拼（手拼要自己处理 URL 编码，中文和空格必翻车）：

```console
$ curl -sG https://postman-echo.com/get --data-urlencode 'q=中文 test' --data-urlencode 'page=2' | ...
args: {'q': '中文 test', 'page': '2'}      ← 编码交给 curl
```

### 三、请求头：`-H` 加，`-A`/`-e` 有快捷方式

```console
$ curl -s -X PATCH -H 'X-Trace-Id: abc123' -H 'Authorization: Bearer TOKEN' \
       -A 'my-cli/1.0' -e 'https://ref.example/' -d '{"a":1}' http://127.0.0.1:18080/patch
"User-Agent": "my-cli/1.0",              ← -A
"Referer": "https://ref.example/",        ← -e
"X-Trace-Id": "abc123",
"Authorization": "Bearer TOKEN",
```

**认证**（`-u` 发的是 preemptive Basic，不用等 401 挑战）：

```console
$ curl -s -u 'alice:s3cret' http://127.0.0.1:18080/get | ...
Authorization: Basic YWxpY2U6czNjcmV0      ← base64("alice:s3cret")
```

**⚠️ 别把 `-u user:pass` 写进脚本或命令行**——会进 shell history，也会进 `ps` 的输出。改成 `-u "$USER"`（交互式提示输入）或从环境变量读。

Token 用 `-H` 送更直接：

```bash
curl -H "Authorization: Bearer $TOKEN" https://api.example.com/me
```

### 四、Cookie：`-b` 发、`-c` 存

```bash
# 一次性塞，不落盘
curl -s -b 'sid=abc; theme=dark' https://postman-echo.com/cookies
#   → {'sid': 'abc', 'theme': 'dark'}

# 存成 cookie 罐，再带着发（跨请求保持登录态的标准做法）
curl -s -c jar.txt https://postman-echo.com/get -o /dev/null
curl -s -b jar.txt https://postman-echo.com/cookies
#   → {'__cf_bm': '...', '_cfuvid': '...'}
```

**⚠️ 实测踩到的坑：cookie 罐里的 HttpOnly cookie 带 `#HttpOnly_` 前缀**

```console
$ cat jar.txt
# Netscape HTTP Cookie File
# https://curl.se/docs/http-cookies.html
# This file was generated by libcurl! Edit at your own risk.
#HttpOnly_.postman-echo.com	TRUE	/	TRUE	1790677067	__cf_bm	DaO_aLmGpEv...
#HttpOnly_.postman-echo.com	TRUE	/	TRUE	0	_cfuvid	o5Gobc.WrUAp4Pu...
#HttpOnly_postman-echo.com	FALSE	/	FALSE	0	sails.sid	s%3AnJsLeSuGNn...
```

写脚本解析这个文件时，**`grep -v '^#'` 会把所有 HttpOnly cookie 悄悄过滤掉**（我第一次就这么干的，输出是空的还以为服务端没发）。Netscape cookie-jar 格式的规范里，HttpOnly 是这样标记的：**用 `#` 开头的注释行不忽略，而是把 `#HttpOnly_` 替换成 `httpOnly_` 后当成一条正常记录**。所以：

- 解析 jar 的脚本要**先处理 `#HttpOnly_`** 再过滤其它注释
- 自己写的「只取 `域名<TAB>...`」的正则会漏掉登录态最关键的那个 cookie

顺带注意 `#HttpOnly_` 后面紧跟的就是 Netscape 格式的**第 1 字段域名**，带前导点的表示「含子域」（`_cfuvid`），不带点的表示精确匹配（`sails.sid`）。

### 五、重定向：不加 `-L` 就停在 302

```console
$ curl -s -o /dev/null -w 'code=%{http_code} redirects=%{num_redirects}\n' http://127.0.0.1:18080/redirect
code=302 redirects=0
$ curl -sL -o /dev/null -w 'code=%{http_code} redirects=%{num_redirects} final=%{url_effective}\n' http://127.0.0.1:18080/redirect
code=200 redirects=1 final=http://127.0.0.1:18080/get
```

**`-L` 会把 POST 降级成 GET**（除非加 `--post302/--post303` 明确指定行为），这是 301/302 的历史规定。涉及「登录后跳转拿到 token」的场景要留意。

### 六、输出控制

| 参数 | 作用 | 实测 |
|---|---|---|
| `-o 文件` | 存到文件 | 落盘 157B |
| `-O` | 用 URL 的最后一段当文件名 | |
| `-J` | 用**响应头** `Content-Disposition` 里的文件名 | 实测落盘成 `report-2026.csv`（URL 里根本没这个名） |
| `-D 头文件` | 响应头单独存一份 | |
| `-N` | 关掉缓冲，流式输出（SSE 用） | |

`-J` 那个实测值得记一下：服务器返回 `Content-Disposition: attachment; filename="report-2026.csv"`，URL 是 `/`，`curl -OJ` 照样**准确落盘成 `report-2026.csv`**。下载报表/导出文件时比猜文件名可靠。

**⚠️ 多 URL 时 `-o` 是「一个 URL 一个」，不是全局的**：

```console
$ curl -s -w 'conns=%{num_connects}\n' -o /dev/null http://127.0.0.1:18080/a http://127.0.0.1:18080/b http://127.0.0.1:18080/c
conns=1        ← 第一个响应进了 /dev/null
{ ...JSON... }  ← 第二个直接打到 stdout 了
conns=0
{ ...JSON... }  ← 第三个也是
conns=0
```

三个 URL 只写了一个 `-o /dev/null`，后两个的 body 混进了终端。**要静默就每个 URL 都配一个 `-o /dev/null`。**

顺带看懂了同一段输出里的另一件事：**`num_connects` 是 1、0、0**——一次 `curl` 命令里多个 URL **复用同一条 TCP 连接**（keep-alive），第二个请求没有新建连接。

### 七、`-w`：排障信息密度最高的参数

`-w`（`--write-out`）在传输结束后按格式串输出统计信息。**这是 curl 相对 Postman 最大的优势**：

```console
$ curl -s -o /dev/null -w 'dns=%{time_namelookup}s tcp=%{time_connect}s tls=%{time_appconnect}s ttfb=%{time_starttransfer}s total=%{time_total}s code=%{http_code} ip=%{remote_ip}\n' https://postman-echo.com/get
dns=0.002170s tcp=0.004512s tls=0.024235s ttfb=0.211352s total=0.211555s code=200 ip=162.159.142.41
```

这一行就能定位「慢在哪」：

```
0 ──────────── 2 ──── 4 ─────────── 24 ───────────────────── 211 ── 211
  DNS 解析     TCP握手   TLS 握手         服务端处理(TTFB)      总计
  0.0022s      0.0045s    0.0242s           0.187s            0.2116s
                └─ 网络 ──┘                                  └─ 服务端 ─┘
```

- `time_namelookup` 很大 → DNS 慢（对照 [DNS A 与 AAAA 记录详解](./2026-09-29-DNS-A与AAAA记录详解.md)）
- `time_connect` 大 → 网络/丢包/防火墙
- `time_appconnect` - `time_connect` 大 → **TLS 握手慢**（证书链、RSA vs ECDSA、MTU）
- `time_starttransfer` - `time_appconnect` 大 → **服务端慢**（后端查询、GC、慢查询）

常用变量（实测一次全量输出）：

```console
$ curl -s -o /dev/null -w '...' http://127.0.0.1:18080/get
code=200 ip=127.0.0.1 port=18080 proto=1.1
  dns=0.000019 tcp=0.000226 tls=0.000000 pretransfer=0.000271 ttfb=0.001315 total=0.001399
  down=157B speed=112223B/s up=0B conns=1 redirects=0 err=
```

| 变量 | 含义 |
|---|---|
| `http_code` | 状态码（`000` = 请求根本没完成，见退出码） |
| `remote_ip` / `remote_port` | 实际连上的 IP 和端口 |
| `http_version` | 实际用上的协议版本（**不是 `--http3` 请求的那个**） |
| `time_queue` | 请求在 curl 队列里等的时间（并发时才有意义） |
| `time_namelookup` / `time_connect` / `time_appconnect` / `time_pretransfer` / `time_starttransfer` / `time_total` | 上面那张时间线 |
| `size_download` / `speed_download` | 收了多少字节、多快 |
| `num_connects` / `num_redirects` / `num_retries` | 连接次数 / 跳了几次 / 重试了几次 |
| `url_effective` | 跟完重定向之后的**最终 URL** |
| `errormsg` | 错误描述（配合 `-f` 一起用很有用） |
| `ssl_verify_result` | 证书校验结果码，`0` = 通过 |

**`%{json}`：把整次请求导成结构化 JSON**（curl 8.10+）。这是最接近 Postman 响应面板的东西：

```console
$ curl -s -o /dev/null -w '%{json}' http://127.0.0.1:18080/get -H 'X-Demo: 1' -d 'a=1' | python3 -m json.tool
{
    "content_type": "application/json",
    "errormsg": null,
    "exitcode": 0,
    "filename_effective": "/dev/null",
    "http_code": 200,
    "http_version": "1.1",
    "local_ip": "127.0.0.1",
    "local_port": 60380,
    "method": "POST",          ← 印证了：-d 会把方法变成 POST
    "num_connects": 1,
    "num_redirects": 0,
    "num_retries": 0,
    "redirect_url": null,
    "remote_ip": "127.0.0.1",
    "remote_port": 18080,
    "response_code": 200,
    "size_download": 264,
    "size_header": 145,
    "size_request": 165,
    "size_upload": 3,
    "ssl_verify_result": 0,
    "time_connect": 0.000261,
    "time_namelookup": 4.4e-05,
    ... 共 40+ 个字段
}
```

**它连 `exitcode` 和 `errormsg` 都给你**——意味着一条命令就能同时拿到「HTTP 层的响应」和「传输层的结果」，正好是 Postman 缺的。

**⚠️ `-w` 是全局的，写多次只认最后一个**：

```console
$ curl -s -w 'FIRST\n' -o /dev/null http://127.0.0.1:18080/a -w 'SECOND\n' -o /dev/null http://127.0.0.1:18080/b
SECOND
SECOND
```

格式串不能「按 URL 分别设置」，它对每个 URL 都用同一份。想要每行不同，把 `%{url_effective}` 之类打进去区分。

### 八、`-w %{time_total}` 在有重试时会严重失真（实测）

这是本篇最值得单独拎出来的一个坑。构造一个「前 3 次 503、第 4 次成功」的服务端，`--retry 3 --retry-delay 1`：

```console
$ time curl -s --retry 3 --retry-delay 1 --retry-all-errors -o /dev/null \
       -w 'code=%{http_code} retries=%{num_retries} time_total=%{time_total}s\n' \
       http://127.0.0.1:18083/flaky
code=200 retries=3 time_total=0.000584s

real 0m3.019s                    ← 墙钟 3.019 秒
```

**`%{time_total}` 报 0.0006 秒，实际花了 3.019 秒，差了 5000 倍。**

原因：`time_total` 统计的是**最后一次传输**的耗时，不含前面几次失败尝试和重试间隔。`%{num_retries}` 告诉你重试了几次，`%{time_total}` 告诉你最后一次多快——**两个都得看**。

**写监控/压测脚本记录耗时时要注意**：只要命令里有 `--retry`，就用外部计时（`time`、bash 的 `SECONDS`、`date +%s%3N`）而不是 `-w`。

### 九、超时、重试、退出码

```bash
curl -m 2 ...                       # 整个请求最多 2 秒
curl --connect-timeout 1 --max-time 3 ...   # 连接 1 秒 / 总共 3 秒
curl --retry 3 --retry-delay 1 --retry-all-errors ...   # 最多重试 3 次
```

**⚠️ 不设超时时 curl 可能一直挂着**。默认没有总超时（`--max-time`），只有一个连接阶段的默认超时。生产脚本里**两个都设**。

实测：`/slow` 端点会睡 10 秒，

```console
$ curl -s -m 2 -o /dev/null -w 'code=%{http_code}\n' http://127.0.0.1:18080/slow
code=000
exit=28                                  # 28 = 超时
```

**退出码是脚本里判断成败的唯一可靠方式**（`http_code` 在失败时是 `000`，光看它分不清「服务端返回 0」和「压根没连上」）：

| 退出码 | 含义 | 实测复现 |
|---|---|---|
| 0 | 成功 | |
| 3 | URL 格式错误 | `curl 'http://host/404 -f'`（URL 里混进了空格和参数） |
| 6 | 主机名解析失败 | `curl https://nonexistent.invalid/` |
| 7 | 连接被拒（端口没人听） | `curl http://127.0.0.1:1/x` |
| 22 | HTTP 错误（**仅在加 `-f` 时**） | 见下 |
| 28 | 超时 | `-m 2` 打 `/slow` |
| 35 | TLS 握手失败 | |

**`-f` / `--fail` 改变退出码**：

```console
$ curl -s -o /dev/null http://127.0.0.1:18080/404 ; echo $?
0                    ← 默认：HTTP 404 仍算「成功」，body 照收
$ curl -sf -o /dev/null http://127.0.0.1:18080/404 ; echo $?
22                   ← 加 -f：非 2xx 直接以 22 退出，body 不输出
$ curl -sf -o /dev/null http://127.0.0.1:18080/500 ; echo $?
22
```

**脚本里写 `curl -sf` 就能拿到「请求成功且状态码 2xx」这一个判定**，这是 Postman 里要靠 Tests 脚本才能做到的事。

> `-f` 会吞掉 body，**想既判断状态码又保留错误响应体**，用 `--fail-with-body`（curl 7.76+）——它一样返回 22，但把 body 打出来。

### 十、排障三板斧

**① `-v`：看连接和 TLS 协商过程**

```console
$ curl -v https://example.com
* Host example.com:443 was resolved.
* IPv6: 2606:4700:10::6814:179a, 2606:4700:10::ac42:93f3
* IPv4: 172.66.147.243, 104.20.23.154
*   Trying [2606:4700:10::6814:179a]:443...
*   Trying 172.66.147.243:443...
* Connected to example.com (172.66.147.243) port 443
```

`>` 开头是**发出去的**，`<` 开头是**收到的**。这是 curl 唯一「现场」的视图。

**② `--resolve`：绕过 DNS，把域名钉到指定 IP**

```console
$ curl -s --resolve example.com:18080:127.0.0.1 http://example.com:18080/resolve-test | ...
Host: example.com:18080 | path: /resolve-test     ← 请求真的打到了本地
$ curl -s -o /dev/null -w '%{http_code}\n' http://example.com:18080/ --max-time 3
000                                              ← 不加 --resolve 就走真实 DNS，落到公网 IP，18080 上没人听
```

**这是排查 DNS 问题的唯一手段**。典型用法：

```bash
# 问：「A 记录是不是配错了？」——强制走新 IP，其他一切不变
curl --resolve api.example.com:443:203.0.113.10 https://api.example.com/health

# 问：「这个域名是 CDN 还是源站？」——分别指到两个 IP 对比
curl --resolve example.com:443:1.2.3.4 https://example.com/
```

**⚠️ 安全提醒**：`--resolve` + `-k` 的组合能把任意域名指向任意 IP，同时**关掉证书校验**。写一次 `--resolve example.com:443:127.0.0.1 -k`，会真的连上 127.0.0.1:443 上监听的服务并返回它的页面。**这两条永远不要同时出现在任何共享的脚本里**，否则等于给域名劫持开了个口子。

**③ `--trace-ascii`：看逐字节的真实报文**

```console
$ curl -s --trace-ascii trace.txt -o /dev/null http://127.0.0.1:18080/post -d 'a=1' -H 'X-Demo: 1'
== Info:   Trying 127.0.0.1:18080...
== Info: Connected to 127.0.0.1 (127.0.0.1) port 18080
== Info: using HTTP/1.x
=> Send header, 163 bytes (0xa3)
0000: POST /post HTTP/1.1
0015: Host: 127.0.0.1:18080
002c: User-Agent: curl/8.14.1
0045: Accept: */*
0052: X-Demo: 1
005d: Content-Length: 3
0070: Content-Type: application/x-www-form-urlencoded
00a1:
=> Send data, 3 bytes (0x3)
0000: a=1
== Info: upload completely sent off: 3 bytes
<= Recv header, 17 bytes (0x11)
0000: HTTP/1.1 200 OK
...
```

`--trace-ascii`（或 `--trace` 输出二进制）**不依赖 curl 的高层封装**，看到的就是 socket 上真正的字节。怀疑「服务端收到的和我发的不一样」（代理改写、网关注入头、chunked 编码问题）时，这是唯一的证据来源。

### 十一、传输层选项

```console
$ curl -s --http1.1 -o /dev/null -w 'version=%{http_version} total=%{time_total}s\n' https://example.com
version=1.1 total=0.039820s
$ curl -s --http2 -o /dev/null -w 'version=%{http_version} total=%{time_total}s\n' https://example.com
version=2   total=0.032073s
$ curl -s --http3 -o /dev/null -w 'version=%{http_version} total=%{time_total}s\n' https://example.com
version=2   total=0.068802s      ← 注意：不是 3
```

**`--http3` 是「请求」，不是「保证」**。`-v` 显示了回落过程：

```console
$ curl -s --http3 -o /dev/null -v https://example.com 2>&1 | grep -Ei 'quic|trying'
*   Trying [2606:4700:10::ac42:93f3]:443...
*   Trying [2606:4700:10::6814:179a]:443...
*   Trying 172.66.147.243:443...
* QUIC connection has been shut down
* QUIC connect to 172.66.147.243 port 443 failed: Could not connect to server
*   Trying 104.20.23.154:443...
```

**QUIC 走的是 UDP/443，这条网络把它挡了，curl 静默回落到 TCP 上的 HTTP/2。** 所以判断「是不是真的 HTTP/3」永远要看 `%{http_version}`，不能看你敲了什么参数。

> 顺带印证了 IPv6 的问题（没有全局 IPv6，见 A/AAAA 那篇）：`Trying` 里先试的两条都是 IPv6，全部立即失败后才落到 IPv4。

**压缩**：默认 curl **不发** `Accept-Encoding`；加了 `--compressed` 才会自动发、并在收到压缩响应时自动解压：

```console
$ curl -s --compressed http://127.0.0.1:18080/get | ...headers...
Accept-Encoding = deflate, gzip, br, zstd        ← zstd 取决于 curl 构建时有没有启用
```

不带 `--compressed` 时，如果服务端无视你缺失的 `Accept-Encoding` 硬发压缩，你会拿到一堆二进制乱码——`--compressed` 也顺带解决这个。

### 十二、两个特殊场景

**`--unix-socket`：直接够本地 socket，不用起 TCP 端口**

```console
$ curl -s --unix-socket /var/run/docker.sock http://localhost/version
$ curl -s --unix-socket /var/run/podman/podman.sock http://d/v1.41/info
```

查 Docker/Podman 状态、够本机服务而不开放端口，比 Postman 方便得多（可以用 `python -m http.server --bind` 之类起的 AF_UNIX 服务端验证，`hello via unix` 会原样返回）。

**`-K` 配置文件：把一条长命令固化**

```bash
cat > c.cfg <<'EOF'
url = "http://127.0.0.1:18080/get"
header = "X-From-Config: yes"
silent
EOF
curl -K c.cfg        # → X-From-Config = yes
```

配置文件是**一行一个 `长选项名 = 值`**，不带前导 `--`。等价写法 `curl -K -` 从 stdin 读。适合把一堆公共头（认证、追踪 ID、租户 ID）放一处复用。

### 十三、和 Postman 正面对比

| 需求 | curl | Postman |
|---|---|---|
| 发一次请求看响应 | ✅ 一条命令 | ✅ GUI 更直观 |
| **计时拆解**（DNS/TLS/TTFB） | ✅ `-w` | ❌ 只给总耗时 |
| **真实报文**（含被代理改写的情况） | ✅ `--trace-ascii` | ❌ 显示的是自己重构的请求 |
| **绕 DNS 钉 IP** | ✅ `--resolve` | ❌ |
| 断言 / 测试脚本 | ❌ 要自己 `jq` + `grep` | ✅ 内置 JS Tests |
| 环境变量 / 集合 / 分享团队 | ❌ 靠 `.env` + 脚本 | ✅ 核心功能 |
| Mock Server | ❌ 靠上面那个 echo server 顶 | ✅ |
| WebSocket / SSE 图形化 | ⚠️ 有 `wss://` 但要自己发帧 | ✅ |
| 请求历史 | ❌ 靠 shell history | ✅ |
| 跑在只有 SSH 的跳板机上 | ✅ 唯一选择 | ❌ |
| 塞进 CI / 定时任务 | ✅ | ❌ |
| 依赖 | 几乎所有机器自带 | 要装、要登录 |

**结论**：Postman 强在**管理**，curl 强在**现场**。实务里的分工通常是——

- 「这个接口长什么样，我要看看有哪些参数」→ Postman（或者直接看 OpenAPI 文档）
- 「这个接口在生产上慢，慢在哪一段」→ **curl**（`-w`）
- 「DNS 是不是配错了 / 要不要走 CDN」→ **curl**（`--resolve`）
- 「网关到底往我的请求里塞了什么」→ **curl**（`--trace-ascii`）
- 「这套断言每天跑一遍」→ **curl** 脚本（`curl -sf ... | jq -e '...'`）
- 「把这 20 个接口连同环境变量共享给同事」→ Postman

### 十四、从 Postman 迁移的命令速查

左边是 Postman 里的动作，右边是对应命令：

| Postman | curl |
|---|---|
| Method: GET | `curl <url>` |
| Method: POST + Body: form | `curl <url> -d 'k=v'` |
| Method: POST + Body: raw JSON | `curl <url> --json '{"k":"v"}'` |
| Body: form-data（文件） | `curl <url> -F 'file=@a.txt'` |
| Body: binary | `curl <url> --data-binary @a.bin` |
| Params（query） | `curl -G <url> --data-urlencode 'k=v'` |
| Header: 自定义 | `curl -H 'K: V' <url>` |
| Auth: Basic | `curl -u user:pass <url>` |
| Auth: Bearer | `curl -H "Authorization: Bearer $T" <url>` |
| Auth: No Auth（只发头） | `curl -I <url>` |
| 跟随 301/302 | `curl -L <url>` |
| 存响应到文件 | `curl -o out.json <url>` |
| 按响应头存文件名 | `curl -J -O <url>` |
| 只看状态码 | `curl -s -o /dev/null -w '%{http_code}\n' <url>` |
| 断言状态码 200 | `curl -sf <url> && echo OK` |
| 断言 JSON 字段 | `curl -s <url> \| jq -e '.id == 42'` |
| 看耗时 | `curl -s -o /dev/null -w '%{time_total}\n' <url>` |
| Tests 里写断言 | `curl -sf ... \| jq -e ...`（把 Tests 翻译成管道） |
| 关掉 SSL 校验（别常用） | `curl -k <url>` |

### 十五、安全注意

1. **`-k` / `--insecure` 会关掉证书校验**，只在自签名内网调试时用，别写进任何共享脚本
2. **token 不要写进命令行**（会进 shell history 和 `ps`），用 `-H "Authorization: Bearer $TOKEN"` 从环境变量读
3. **`-u user:pass` 同理**，用 `-u "$USER"` 交互输入
4. **`--trace-ascii` 会把 `Authorization` 头明文写进文件**，分享 trace 之前先脱敏
5. **`-K` 配置文件里会存认证信息**，别提交进 git
6. **`--resolve` + `-k` 不要同时出现在共享脚本里**（见第十节）

## 参考资料

- `curl --help all` / `man curl` —— 权威文档，`-w` 的全部变量见 `man curl` 的 `--write-out` 节
- <https://curl.se/docs/manpage.html> —— 官方 manpage
- <https://curl.se/docs/http-cookies.html> —— cookie 罐格式规范（`#HttpOnly_` 规则出处）
- <https://everything.curl.dev/> —— curl 作者 Daniel Stenberg 维护的示例大全
- 《Everything curl》书 —— 同一批内容的书版本
- Postman 侧对应能力：Postman 的 Collections / Environments / Tests / Mock Server
- 相关：本文的 `--resolve` 与 HTTP/3 部分承接 [DNS A 与 AAAA 记录详解](./2026-09-29-DNS-A与AAAA记录详解.md) 里的 IPv6 环境
