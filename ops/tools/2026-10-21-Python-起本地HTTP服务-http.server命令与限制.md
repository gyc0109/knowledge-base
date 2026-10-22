---
title: Python 起本地 HTTP 服务：http.server 的命令参数、默认行为与限制
date: 2026-10-21
category: ops/tools
tags: [Python, http.server, HTTP, 静态文件, 本地服务, 局域网]
status: open
---

## 问题

想临时起一个 HTTP 服务：把当前目录的文件通过浏览器访问、给同事传个压缩包、或者本地调一个接口。手边只有 Python，不想装 nginx / Apache。

`python3 -m http.server` 怎么用？参数有哪些？默认行为是什么？哪些事它干不了？

## 结论

最短的用法：

```bash
python3 -m http.server 8000
```

**默认绑定 `0.0.0.0`（所有网卡，局域网可访问）**，以当前目录为根目录，目录没有 `index.html` 时自动生成文件列表页。

只给本机用一定要加 `-b 127.0.0.1`：

```bash
python3 -m http.server 8000 -b 127.0.0.1
```

它适合**临时**用途。没有认证、没有 TLS、不处理 Range 请求，暴露到公网前务必想清楚。

## 详细分析

### 一、命令行参数

```text
usage: server.py [-h] [--cgi] [-b ADDRESS] [-d DIRECTORY] [-p VERSION] [port]

port                  端口，默认 8000
-b, --bind ADDRESS    绑定地址，默认所有网卡（0.0.0.0 / ::）
-d, --directory DIR   服务哪个目录，默认当前目录
-p, --protocol VER    HTTP 版本，默认 HTTP/1.0
--cgi                 启用 CGI（已弃用，新项目不要用）
```

几个要点：

- **端口是位置参数**，写 `python3 -m http.server 8080`，不是 `--port 8080`。写成 `--port` 会报错。
- `-d` 可以在任意目录启动，不必先 `cd` 过去：`python3 -m http.server -d /srv/files 8000`。
- `-b ::` 只监听 IPv6；不写时由 `_get_best_family()` 选一个地址，常见结果是 IPv4 的 `0.0.0.0`。

### 二、默认行为

| 行为 | 说明 |
|---|---|
| 根目录 | 当前工作目录（或用 `-d` 指定） |
| 首页 | 目录下有 `index.html` 就返回它，否则生成目录列表页 |
| 监听地址 | 所有网卡；`ss -ltnp` 里看到的是 `0.0.0.0:端口` |
| 并发 | Python 3.7+ 用 `ThreadingHTTPServer`，每个请求一个线程 |
| 协议 | 默认 HTTP/1.0，每次请求后断开；加 `-p HTTP/1.1` 可保持连接 |
| MIME 类型 | 按扩展名推断，未知类型按 `application/octet-stream` |
| 隐藏文件 | **会照常提供**，`.env`、`.git/` 这类文件也能被下载 |

最后一条是最容易踩的坑：从项目根目录起服务，`.git/config`、`.env` 都在可访问范围内。要做到「只分享一个文件」，应该把文件单独放进空目录，再用 `-d` 指过去。

### 三、常见场景

#### 1. 本地静态页面预览

```bash
cd dist/
python3 -m http.server 8000 -b 127.0.0.1
# 浏览器打开 http://127.0.0.1:8000/
```

前端构建产物、纯静态 HTML 都适用。用 `127.0.0.1` 而不是默认的 `0.0.0.0`，避免同网段其他人顺手访问。

#### 2. 局域网传文件

```bash
# 只把要传的文件放进一个空目录
mkdir -p /tmp/share && cp report.pdf /tmp/share/
python3 -m http.server 8000 -d /tmp/share
```

对方访问 `http://<本机 IP>:8000/report.pdf`。需要放行防火墙：

```bash
# firewalld
sudo firewall-cmd --add-port=8000/tcp

# ufw
sudo ufw allow 8000/tcp
```

#### 3. 快速 mock 一个 JSON 接口

`http.server` 的 CLI 只能发静态文件，要处理 POST 得自己写 Handler：

```python
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json

class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        data = json.loads(self.rfile.read(length) or b"{}")
        out = json.dumps({"received": data}, ensure_ascii=False).encode()

        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

ThreadingHTTPServer(("127.0.0.1", 18092), Handler).serve_forever()
```

```bash
curl -X POST http://127.0.0.1:18092/ -d '{"name":"张三","n":1}'
# {"received": {"name": "张三", "n": 1}}
```

要「静态文件 + 自定义接口」混合，可以继承 `SimpleHTTPRequestHandler`，用 `functools.partial` 传目录：

```python
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

Handler = partial(SimpleHTTPRequestHandler, directory="/srv/www")
ThreadingHTTPServer(("127.0.0.1", 8000), Handler).serve_forever()
```

#### 4. HTTPS

CLI 不支持 HTTPS。需要自己用 `ssl` 包一层：

```python
import ssl
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler

httpd = ThreadingHTTPServer(("127.0.0.1", 8443), SimpleHTTPRequestHandler)
ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
ctx.load_cert_chain("cert.pem", "key.pem")
httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
httpd.serve_forever()
```

临时自测够用；正经用途换 nginx / Caddy。

### 四、限制：它不是什么

| 限制 | 表现 | 替代方案 |
|---|---|---|
| 无认证 | 任何人可访问 | nginx basic auth、应用层登录 |
| 无 TLS | 只有 HTTP | `ssl` 包装、Caddy |
| 不支持 Range | `Range: bytes=2-5` 仍返回 200 和完整内容，断点续传/视频拖动失效 | nginx、`miniserve` |
| 无缓存控制、压缩、自定义头 | 只有基础头 | 反向代理 |
| 默认 HTTP/1.0 | 每请求新建连接，并发高时开销大 | `-p HTTP/1.1` |
| 会暴露隐藏文件 | `.env`、`.git/` 可下载 | 换目录或换工具 |
| 单进程多线程、无连接数控制 | 不适合生产流量 | gunicorn / uvicorn / nginx |

路径穿越已被处理：`GET /../../etc/passwd` 和 URL 编码后的 `%2e%2e` 都返回 404，不会读到根目录之外的文件。但**隐藏文件不在过滤范围内**，这两件事别混为一谈。

### 五、Python 2 的写法

老教程里的命令是：

```bash
python -m SimpleHTTPServer 8000
```

模块名和参数都不一样（`SimpleHTTPServer`、没有 `-b`/`-d`）。Python 2 已停止维护，新环境直接用 `python3 -m http.server`。

### 六、什么时候该换工具

- 需要 HTTPS、认证、Range、缓存 → **Caddy / nginx**
- 需要单二进制、带目录列表和上传 → **miniserve / dufs**
- 需要真实接口、路由、中间件 → **Flask / FastAPI**
- 只是本机临时看几个 HTML → `http.server` 足够

## 实测记录

Python 3.13.5，服务目录含 `index.html`、`sub/a.txt`、`.hidden`：

```text
$ curl -si http://127.0.0.1:18090/
HTTP/1.0 200 OK
Server: SimpleHTTP/0.6 Python/3.13.5
Content-type: text/html
Content-Length: 15
```

```text
$ ss -ltnp | grep 18090
LISTEN 0 5 0.0.0.0:18090 0.0.0.0:*
```

默认确实绑定所有网卡，backlog 为 5。

```text
$ curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:18090/.hidden
200
```

隐藏文件可直接下载。

```text
$ curl -si -H 'Range: bytes=2-5' http://127.0.0.1:18090/range.txt
HTTP/1.0 200 OK
Content-Length: 20
```

Range 头被忽略，返回完整 20 字节，不是 206。

```text
$ python3 -m http.server 18090   # 端口已被占用
OSError: [Errno 98] Address already in use
```

端口冲突直接抛异常退出，不会自动换端口。

## 参考资料

- [http.server — HTTP servers（Python 官方文档）](https://docs.python.org/3/library/http.server.html)
- [SimpleHTTPRequestHandler 源码行为说明](https://docs.python.org/3/library/http.server.html#http.server.SimpleHTTPRequestHandler)
