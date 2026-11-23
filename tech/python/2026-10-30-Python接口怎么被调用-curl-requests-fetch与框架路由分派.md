---
title: Python 接口怎么被调用：curl/requests/fetch 三种客户端与框架内部的路由分派
date: 2026-10-30
category: tech/python
tags: [Python, Flask, Django, HTTP, requests, fetch, curl, WSGI]
status: resolved
---

## 问题

接口已经写好了（原生 WSGI / Flask / Django，见同目录的构建笔记），接下来：

- 从命令行、Python 脚本、浏览器分别怎么调用它？
- 请求发出去之后，服务端是怎么找到并调用我写的那个函数的？
- 为什么有时候返回 404、405、403、415？这些状态码分别说明调用方哪里写错了？
- 「参数传不进去」「前端跨域调不通」这类问题，应该从哪一端排查？

## 结论

**调用接口就是发一个 HTTP 请求：方法 + URL + 请求头 + body，然后读状态码和响应体。** 谁来发都一样——curl、`requests`、浏览器 `fetch`、另一个微服务，字节层面没有区别。

服务端那一侧，**你写的视图函数不是被「直接调用」的，而是被路由表 dispatch 的**：WSGI 服务器把请求解析成 `environ`，框架按「方法 + 路径」查表，命中后执行 `view(**kwargs)`，再把返回值序列化成 HTTP 响应。

两端连起来就是一条链：

```text
客户端                         服务端
curl / requests / fetch
      │  HTTP 请求
      ▼
                    WSGI server（wsgiref / Werkzeug / gunicorn）
                              │  app(environ, start_response)
                              ▼
                    路由匹配：method + path 查表
                              │  命中
                              ▼
                    你的视图函数 view(request, **kwargs)
                              │  返回 dict / JsonResponse / 元组
                              ▼
                    序列化成状态行 + 头 + body
      ◀───────────────────────┘  HTTP 响应
```

## 详细分析

### 一、调用链：从 curl 到你的函数

以 Flask 的 `/api/users/<int:uid>` 为例，一次 `GET /api/users/1` 完整经过：

1. 客户端建立 TCP 连接，写出 `GET /api/users/1 HTTP/1.1` 和请求头
2. WSGI server 解析请求，构造 `environ`（`REQUEST_METHOD="GET"`、`PATH_INFO="/api/users/1"`、`QUERY_STRING=""`……）
3. 调用 `app(environ, start_response)`
4. Flask 用 Werkzeug 的 `MapAdapter.match()` 在 `app.url_map` 里匹配规则，得到 endpoint（函数名）和 `view_args={"uid": 1}`（转换器已经把 `"1"` 转成 `int`）
5. `dispatch_request()` 执行 `view_functions["get_user"](uid=1)`
6. 函数返回 `jsonify(...)`，Flask 把它变成 `200 OK` + `Content-Type: application/json` + body
7. server 把响应写回 socket，客户端读到状态码和 JSON

第 4、5 步就是「调用」发生的全部——本质是一次字典查找加一次普通的 Python 函数调用。HTTP 报文长什么样（请求行、头、body 的字节布局）见 [HTTP 报文结构与 curl 参数映射](../network/2026-09-29-HTTP-报文结构与curl-参数映射.md)。

### 二、命令行调用：curl 的最小集合

```bash
# GET，-i 连响应头一起看
curl -i http://127.0.0.1:8000/api/users

# POST JSON：-X 指定方法，-H 指定 Content-Type，-d 是 body
curl -i -X POST http://127.0.0.1:8000/api/users \
     -H 'Content-Type: application/json' \
     -d '{"name":"bob"}'

# 只看状态码
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8000/api/users/99
```

最容易错的一处：**`-d` 默认把 `Content-Type` 设成 `application/x-www-form-urlencoded`**。不带 `-H 'Content-Type: application/json'` 时，Flask 的 `request.get_json()` 会直接返回 415，body 根本没被当成 JSON 解析。curl 的其它参数（认证、上传、跟随跳转、超时）见 [curl 常用参数与替代 Postman](../network/2026-09-29-curl-常用参数与替代Postman.md)。

### 三、Python 里调用：requests 与标准库 urllib

`requests` 是最常用的客户端，语法几乎是 HTTP 的直译：

```python
import requests

BASE = "http://127.0.0.1:8000"

# GET
r = requests.get(f"{BASE}/api/users", timeout=5)
r.raise_for_status()            # 4xx/5xx 抛 HTTPError；不调用则不会抛
users = r.json()                # 按 Content-Type 解析 JSON

# POST JSON：json= 会自动序列化并设置 Content-Type
r = requests.post(f"{BASE}/api/users", json={"name": "carol"}, timeout=5)
print(r.status_code, r.json())  # 201 {'id': 2, 'name': 'carol'}

# 4xx 不是异常，是响应
r = requests.get(f"{BASE}/api/users/99", timeout=5)
if r.status_code == 404:
    print(r.json())             # {'error': 'not found'}
```

几个必须记住的点：

- **`json=` 和 `data=` 不是一回事**。`json={"name": "bob"}` 会序列化并带上 `Content-Type: application/json`；`data='{"name":"bob"}'` 只发原始字符串，头还是表单类型——服务端多半回 415。
- **默认不抛异常**。4xx/5xx 只是 `r.status_code`，需要 `r.raise_for_status()` 或自己判断。
- **一定写 `timeout`**。默认无限等，对端不响应时脚本会一直挂着。
- **连接被拒是 `requests.exceptions.ConnectionError`**，不是 HTTP 状态码——服务没起、端口写错、防火墙拦了，都在这一层失败。
- **批量调用用 `Session`**，复用 TCP 连接和公共头：

```python
with requests.Session() as s:
    s.headers.update({"Authorization": "Bearer <token>"})
    r = s.get(f"{BASE}/api/users", timeout=5)
    r.raise_for_status()
```

不想装第三方包时，标准库 `urllib.request` 也能调：

```python
import json
import urllib.request

with urllib.request.urlopen("http://127.0.0.1:8000/api/users", timeout=5) as resp:
    print(resp.status, json.loads(resp.read()))
```

代价是 POST、自定义头、错误体都要手写，超过两三个请求就不如 `requests` 顺手。异步场景用 `httpx`：

```python
import httpx

async with httpx.AsyncClient(base_url="http://127.0.0.1:8000") as client:
    r = await client.get("/api/users", timeout=5)
    r.raise_for_status()
```

### 四、浏览器里调用：fetch

浏览器里没有 `requests`，用 `fetch`（或 axios）：

```js
async function createUser(name) {
  const res = await fetch("/api/users", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name }),
  });

  // fetch 只在网络层失败时 reject；4xx/5xx 仍然是 resolved
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(`HTTP ${res.status}: ${err.error ?? res.statusText}`);
  }
  return res.json();
}
```

- **`fetch` 不会因 404/500 抛异常**，必须看 `res.ok` 或 `res.status`，这点和 `requests` 默认行为一样。
- 上面的 URL 是相对路径，适合前后端同源（同域名同端口，或开发时用 Vite/webpack 代理转发到后端）。跨源调用会撞上 CORS，见第六节。
- `fetch` 默认不带 cookie（`credentials: "same-origin"` 是默认值），跨域要显式设置 `credentials: "include"`，服务端也要回 `Access-Control-Allow-Credentials`。

### 五、服务端：框架是怎么找到并调用你的函数的

#### Flask：url_map 查表 + 一次函数调用

`@app.route` 把「规则 + endpoint + 方法集合」注册进 `app.url_map`（Werkzeug 的 `Map`），endpoint 默认就是函数名。请求进来后，核心就这几行（Flask 源码的简化版）：

```python
def dispatch_request(self):
    req = request_ctx.request
    rule = req.url_rule                      # 匹配到的规则
    return self.ensure_sync(self.view_functions[rule.endpoint])(**req.view_args)
```

`view_functions` 是 `{"get_user": <function get_user>, ...}`，`view_args` 是 `{"uid": 1}`。**没有反射、没有字符串 eval，就是查 dict 再调用。**

路径匹配成功但方法不在 `methods` 里时，Werkzeug 抛 `MethodNotAllowed`，Flask 转成 405，并自动填 `Allow` 头（实测返回 `Allow: HEAD, POST, GET, OPTIONS`——`HEAD` 和 `OPTIONS` 是自动补的）。

#### Django：URLconf 正则匹配 → ResolverMatch → 调用视图

Django 没有 `url_map`，而是一棵 `URLResolver` 树。`path("api/users/<int:uid>", views.user_detail)` 会被编译成正则 `^api/users/(?P<uid>[0-9]+)$`。请求进来后：

```python
match = resolve("/api/users/1")     # django.urls.resolve
# match.func   == views.user_detail
# match.kwargs == {"uid": 1}
response = match.func(request, **match.kwargs)
```

`WSGIHandler.__call__` 构造 `WSGIRequest`，中间件一层层包住 `get_response`，最后在 `BaseHandler` 里完成上面这次调用。

注意：**Django 的函数视图不会自动产生 405**。`path()` 只按路径匹配，方法判断全在视图体内；不写 `request.method` 分支，`PUT` 也会进函数。需要自动 405 就用 DRF 的 `APIView`/`ViewSet`，或者 `require_http_methods` 装饰器。

#### DRF：router 把「方法 → 动作」映射好

`DefaultRouter.register("api/users", UserViewSet)` 生成 URL 时，会把动作表塞给视图：

```python
UserViewSet.as_view({"get": "list", "post": "create"})
```

`ViewSetMixin` 收到这个 dict 后，把 `self.get = self.list`、`self.post = self.create`；`APIView.dispatch` 再按 `request.method.lower()` 取同名方法执行。所以 `GET /api/users/` 最终调用的是 `UserViewSet.list()`，`POST` 调用 `create()`——**方法到函数名的映射是显式配置出来的**，不是魔法。

把三层抽象掉，dispatch 的本质就是：

```python
ROUTES = {
    ("GET", "/api/users"): list_users,
    ("POST", "/api/users"): create_user,
}

def dispatch(method, path):
    handler = ROUTES.get((method, path))
    if handler is not None:
        return handler()
    if any(p == path for _, p in ROUTES):   # 路径对、方法不对
        return "405 Method Not Allowed"
    return "404 Not Found"
```

### 六、调用时的四类错误，分别是谁的问题

| 状态码 | 含义 | 常见原因 | 该改哪端 |
|---|---|---|---|
| 404 | 路径不存在 | URL 拼错；多了/少了结尾斜杠；方法对但路径前缀漏了 | 调用方 |
| 405 | 路径存在、方法不允许 | 用 GET 调了只收 POST 的接口 | 调用方（或服务端补方法） |
| 415 | 媒体类型不支持 | POST 了 JSON 但没带 `Content-Type: application/json` | 调用方 |
| 403 | 拒绝访问 | Django CSRF 校验失败；权限不足 | 看具体原因 |
| 401 | 未认证 | 没带或带错 `Authorization` / Token | 调用方 |
| 400 / 422 | 参数不合法 | body 字段缺失、类型不对 | 调用方 |
| 5xx | 服务端异常 | 视图里抛异常、数据库挂了 | 服务端 |
| 连接被拒 | 根本没连上 | 服务没启动、端口错、防火墙 | 服务端/网络 |

实测到的几个具体现象（Python 3.13.5、Flask 3.1.3、Django 6.1.2）：

- **Flask 缺 `Content-Type` 的 POST → 415**，因为 `request.get_json()` 拒绝解析非 JSON 类型。
- **Flask 用 PUT 调只注册了 GET/POST 的路径 → 405**，响应带 `Allow: HEAD, POST, GET, OPTIONS`。
- **Flask 请求 `/api/users/`（路由没带斜杠）→ 404**；路由和 URL 的结尾斜杠必须完全一致。
- **Django 缺 `Content-Type` 的 POST 仍然 201**——它不看头，直接 `json.loads(request.body)`。同一个客户端行为，两个框架反应不同，所以「能不能调通」不能只拿一个框架试。
- **Django 对非 `csrf_exempt` 的视图发 PUT/POST → 403**，即使路径和方法都对；这是 CSRF 中间件，不是路由问题。
- **Django 请求 `/admin` → 301 到 `/admin/`**，这是 `APPEND_SLASH` 在补斜杠；只补不加，反过来的 `/api/users/` 不会自动去掉斜杠，仍然 404。
- **原生 WSGI 例子对未知方法返回 404 而不是 405**——手写路由没有「方法不匹配」的概念，要自己区分。

### 七、跨域：为什么浏览器调不通，curl 却没事

CORS 是**浏览器**的安全策略，只约束网页里的 `fetch`/XHR：

- `curl`、`requests`、服务间调用**完全不受 CORS 影响**。所以「Postman 能通、网页不行」几乎一定是 CORS，不是接口坏了。
- 跨源发 `Content-Type: application/json` 的 POST 时，浏览器会先发一个 `OPTIONS` 预检请求，服务端要回 `Access-Control-Allow-Origin`、`Access-Control-Allow-Methods`、`Access-Control-Allow-Headers`，否则真正的请求不会发出。
- Flask 用 `flask-cors`，Django 用 `django-cors-headers`，DRF 配合前者；同源部署（前端和后端同一个域名）则不需要。

### 八、给别人调之前，把契约固定下来

接口一旦有人调用，就不再是你一个人改代码的事了。至少要定：

1. **URL 和方法语义**：`GET` 查询、`POST` 创建、`PUT/PATCH` 更新、`DELETE` 删除；资源用复数名词。
2. **状态码**：创建返回 201，删除无内容返回 204，参数错误 400/422，未认证 401，无权限 403。
3. **错误体格式**：统一成 `{"error": {"code": "...", "message": "..."}}`，别有时返回 HTML 有时返回 JSON。
4. **Content-Type**：请求和响应都写死 `application/json`。
5. **认证方式**：`Authorization: Bearer <token>` 之类的标准头，别自定义。
6. **版本**：路径里带 `/api/v1/`，避免上线后改字段把调用方打挂。
7. **文档**：手写 Markdown 或 OpenAPI（FastAPI 自动生成，DRF 可用 drf-spectacular）。

## 实测记录

服务端用同一个「用户列表 / 新增 / 详情」接口，分别跑原生 WSGI、Flask 3.1.3、Django 6.1.2；客户端用 curl、`requests` 2.34.2、`urllib.request`。

- `requests.get(..., timeout=5).json()` 正常拿到 `[{"id": 1, "name": "alice"}]`；`raise_for_status()` 在 404 时抛 `HTTPError`。
- `requests.post(url, json={"name": "carol"})` 返回 201 并自动带 `Content-Type`；改成 `data='{"name":"dave"}'` 且不加头，Flask 返回 415。
- 服务没启动时，`requests` 抛 `ConnectionError`（不是状态码）。
- curl 对 Flask 的 PUT 返回 `405` + `Allow: HEAD, POST, GET, OPTIONS`；对 Django 的 `/admin` 返回 `301 Location: /admin/`。
- Django 的 `PUT /api/users/1` 返回 403（CSRF），`PUT /api/users`（视图带 `@csrf_exempt`）返回 405（视图自己判断的方法）。
- 原生 WSGI 服务对 `PUT /api/users` 返回 404，没有 405。

## 参考资料

- [requests 官方文档](https://requests.readthedocs.io/)
- [MDN：Fetch API](https://developer.mozilla.org/zh-CN/docs/Web/API/Fetch_API/Using_Fetch)
- [MDN：CORS](https://developer.mozilla.org/zh-CN/docs/Web/HTTP/CORS)
- [Flask：URL 规则与变量转换器](https://flask.palletsprojects.com/en/stable/quickstart/#variable-rules)
- [Django：URL dispatcher](https://docs.djangoproject.com/en/stable/topics/http/urls/)
- [DRF：Routers](https://www.django-rest-framework.org/api-guide/routers/)

## 一句话总结

调用端只需要记住「方法 + URL + Content-Type + body」四件事，服务端只需要记住「路由查表再调用函数」，剩下的 404/405/415/403 都是这两句话某一半没对上；跨域则只发生在浏览器里，别拿 curl 能通去证明网页也能通。

