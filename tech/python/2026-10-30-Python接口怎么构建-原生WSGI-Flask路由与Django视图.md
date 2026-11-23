---
title: Python 接口怎么构建：原生 WSGI、Flask 路由与 Django 视图/DRF 的对照
date: 2026-10-30
category: tech/python
tags: [Python, Flask, Django, DRF, WSGI, Web API, HTTP]
status: resolved
---

## 问题

用 Python 对外提供一个 HTTP 接口，代码从哪里写起？

- 只用标准库（「原生」）能写到什么程度，和框架差在哪？
- Flask 里一个接口怎么写，`@app.get` 背后做了什么？
- Django 的项目/应用/URLconf/视图是怎么分工的，DRF 又补了什么？
- 同一个「查询用户 / 新增用户」的接口，三种写法各长什么样，什么场景选哪个？

## 结论

**一个接口 = 一条「HTTP 方法 + 路径 → 处理函数」的映射，加一次「请求字节 → Python 对象」的解析，加一次「Python 对象 → 响应字节」的序列化。**

三种写法只是把这三件事交给不同层：

| 方式 | 路由怎么来 | 请求怎么拿 | 项目形态 | 适合 |
|---|---|---|---|---|
| 原生（`wsgiref` / `http.server`） | 自己在 `environ["PATH_INFO"]` 上写 `if` | 自己读 `environ` 和 `wsgi.input` | 一个函数 | 理解原理、一次性小工具 |
| Flask | `@app.get("/api/users/<int:uid>")` 装饰器 | `request.args` / `request.get_json()` | 一个 `app` 对象，组件按需装 | 小到中型服务、想自由选组件 |
| Django | `urls.py` 里的 `path()` 表 + 视图函数 | `request.GET` / `request.body`（DRF 用 `request.data`） | 项目 + 应用分层，自带 ORM/admin/迁移 | 有数据库、后台、权限的完整业务 |

三者最终都落到 **WSGI**（或 ASGI）这个统一契约上：Django 的 `runserver` 底层就是 `wsgiref`，Flask 的开发服务器是 Werkzeug 实现的 WSGI server。所以「原生」那一段不是玩具，它就是框架底下那一层。

接口写好后怎么从 curl / `requests` / 浏览器调用、服务端又是怎么把请求分派到视图函数的，见 [Python 接口怎么被调用：curl/requests/fetch 三种客户端与框架内部的路由分派](2026-10-30-Python接口怎么被调用-curl-requests-fetch与框架路由分派.md)。

## 详细分析

### 一、先拆开：一次请求在框架里经过哪几步

```text
TCP 连接
  → HTTP 解析（方法、路径、头、body）
  → 路由匹配（method + path → 处理函数）
  → 参数提取（路径参数 / 查询串 / JSON body / 表单）
  → 业务处理（查库、鉴权、算逻辑）
  → 构造响应（状态码 + 头 + body）
  → 序列化成字节写回 socket
```

框架替你做的、也只是这五件事：

1. **路由表**：URL → 函数，含路径参数提取
2. **请求对象**：把字节变成好用的 dict / 对象
3. **响应对象**：把返回值变成状态码 + 头 + JSON
4. **中间件 / 钩子**：认证、CORS、日志、异常兜底
5. **服务器**：把 WSGI / ASGI 应用跑起来

写接口时先对号入座这五步，再查框架文档就不会迷路。协议层细节（请求行、头、body 长什么样）见 [HTTP 报文结构与 curl 参数映射](../network/2026-09-29-HTTP-报文结构与curl-参数映射.md)。

### 二、原生：只用标准库，手写一个 WSGI 应用

WSGI 的契约只有一句话：**应用是一个可调用对象 `app(environ, start_response)`，返回一个产生 bytes 的可迭代对象。**

- `environ`：一个 dict，CGI 风格的环境变量，外加 `wsgi.input`（body 的类文件对象）
- `start_response(status, headers)`：先声明状态行和响应头
- 返回值：body 的内容，**必须是 bytes**

最小可运行例子（GET 列表 + POST 新增 + 兜底 404）：

```python
import json
from wsgiref.simple_server import make_server

USERS = {1: {"id": 1, "name": "alice"}}


def app(environ, start_response):
    method = environ["REQUEST_METHOD"]
    path = environ["PATH_INFO"]

    if path == "/api/users" and method == "GET":
        return json_response(start_response, list(USERS.values()))

    if path == "/api/users" and method == "POST":
        length = int(environ.get("CONTENT_LENGTH") or 0)
        data = json.loads(environ["wsgi.input"].read(length) or b"{}")
        uid = max(USERS) + 1
        USERS[uid] = {"id": uid, "name": data["name"]}
        return json_response(start_response, USERS[uid], status="201 Created")

    return json_response(start_response, {"error": "not found"}, status="404 Not Found")


def json_response(start_response, payload, status="200 OK"):
    body = json.dumps(payload).encode("utf-8")
    start_response(status, [
        ("Content-Type", "application/json; charset=utf-8"),
        ("Content-Length", str(len(body))),
    ])
    return [body]


if __name__ == "__main__":
    with make_server("127.0.0.1", 8000, app) as httpd:
        httpd.serve_forever()
```

```bash
python3 wsgi_app.py        # Windows 上写 py -3 wsgi_app.py
curl -s http://127.0.0.1:8000/api/users
curl -s -X POST -H 'Content-Type: application/json' \
     -d '{"name":"bob"}' http://127.0.0.1:8000/api/users
```

这段代码有几个容易踩的点：

- **body 必须按 `CONTENT_LENGTH` 精确读**。`wsgi.input.read()` 不带长度会一直等连接关闭；读 `CONTENT_LENGTH` 个字节才是标准做法。
- **返回 `str` 会报错**，WSGI 要的是 bytes；`json.dumps(...).encode()` 这一步不能省。
- **`PATH_INFO` 已经去掉了查询串**，`?a=1` 在 `environ["QUERY_STRING"]` 里，自己 `parse_qs` 解析。
- **路由就是手写 `if`**。加第三个接口就要继续加分支，路径参数 `/api/users/1` 还得自己 split——框架帮你省的正是这部分。

它的定位很明确：`wsgiref` 官方文档自己写着只用于开发和测试。没有参数校验、没有错误页、没有并发模型（`make_server` 单线程，同步处理），也没有 TLS。

如果只是想**把目录里的文件通过 HTTP 发出去**、临时给同事传个包，不用写 WSGI，`python3 -m http.server` 就够，见 [Python 起本地 HTTP 服务：http.server 的命令参数、默认行为与限制](../../ops/tools/2026-10-21-Python-起本地HTTP服务-http.server命令与限制.md)。

### 三、Flask：装饰器把路由表写在函数上方

```python
from flask import Flask, jsonify, request

app = Flask(__name__)

USERS = {1: {"id": 1, "name": "alice"}}


@app.get("/api/users")
def list_users():
    return jsonify(list(USERS.values()))


@app.get("/api/users/<int:uid>")
def get_user(uid):
    user = USERS.get(uid)
    if user is None:
        return jsonify({"error": "not found"}), 404
    return jsonify(user)


@app.post("/api/users")
def create_user():
    data = request.get_json()
    uid = max(USERS) + 1
    USERS[uid] = {"id": uid, "name": data["name"]}
    return jsonify(USERS[uid]), 201


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8000)
```

```bash
pip install flask
python3 app.py                              # 或 flask --app app run --debug
curl -s http://127.0.0.1:8000/api/users
curl -s -X POST -H 'Content-Type: application/json' \
     -d '{"name":"bob"}' http://127.0.0.1:8000/api/users
```

要点：

- **`@app.get` / `@app.post` 是 `@app.route(..., methods=["GET"])` 的简写**，Flask 2.0 起才有。
- **`<int:uid>` 是路径转换器**，自动把字符串转成 `int` 再传进函数；转换失败直接 404，不会进函数体。常见的还有 `<string:x>`（默认）、`<float:x>`、`<path:x>`（可含 `/`）。
- **返回值的三种形态**：

  | 返回 | 效果 |
  |---|---|
  | `"ok"` | `text/html`，200 |
  | `dict` / `list` / `jsonify(...)` | 自动转 JSON，`application/json` |
  | `(body, 201)` 或 `(body, 201, {"X-Foo": "1"})` | 顺带指定状态码和响应头 |

- **请求数据从哪拿**：

  | 来源 | 取法 |
  |---|---|
  | 路径参数 | 函数形参（`<int:uid>` → `uid`） |
  | 查询串 `?page=2` | `request.args.get("page", type=int)` |
  | JSON body | `request.get_json()`（或 `request.json`） |
  | 表单 | `request.form["name"]` |
  | 上传文件 | `request.files["f"]` |
  | 请求头 | `request.headers.get("Authorization")` |

- **`app` 本身就是 WSGI callable**。`gunicorn app:app` 里的 `app` 就是上面那个对象，和第二节手写的 `app(environ, start_response)` 是同一个协议接口——Flask 只是把路由、解析、序列化包进去了。
- **Flask 不附带 ORM**。数据库用 SQLAlchemy、请求校验用 Pydantic 之类自己配；这就是「微框架」的含义：核心小，其余自选。

接口多了以后用 **Blueprint** 拆文件：

```python
# users.py
from flask import Blueprint
bp = Blueprint("users", __name__, url_prefix="/api/users")

@bp.get("")
def list_users(): ...

# app.py
from users import bp
app.register_blueprint(bp)
```

部署：`app.run()` 是开发服务器，不要上生产。生产用 WSGI server：

```bash
gunicorn -w 4 -b 127.0.0.1:8000 app:app
```

Windows 上没有 gunicorn（它依赖 fork），可用 `waitress-serve --port=8000 app:app`。

### 四、Django：URLconf 与视图分离，DRF 补齐 REST

Django 的约定是「项目（project）装配置，应用（app）装功能」，接口代码分在 `urls.py` 和 `views.py` 两处。

```bash
pip install django
django-admin startproject mysite
cd mysite
python manage.py startapp api
```

目录大致长这样：

```text
mysite/
├── manage.py
├── mysite/            # 项目配置
│   ├── settings.py
│   ├── urls.py        # 根路由表
│   └── wsgi.py        # 暴露 application，给 gunicorn 用
└── api/               # 业务应用
    ├── models.py      # ORM 模型
    ├── views.py       # 处理函数
    └── urls.py        # 应用内路由
```

**第一步，写视图**（`api/views.py`）：

```python
import json

from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt

USERS = {1: {"id": 1, "name": "alice"}}


@csrf_exempt
def user_list(request):
    if request.method == "GET":
        return JsonResponse(list(USERS.values()), safe=False)
    if request.method == "POST":
        data = json.loads(request.body or b"{}")
        uid = max(USERS) + 1
        USERS[uid] = {"id": uid, "name": data["name"]}
        return JsonResponse(USERS[uid], status=201)
    return JsonResponse({"error": "method not allowed"}, status=405)


def user_detail(request, uid):
    user = USERS.get(uid)
    if user is None:
        return JsonResponse({"error": "not found"}, status=404)
    return JsonResponse(user)
```

**第二步，应用内路由**（`api/urls.py`）：

```python
from django.urls import path
from . import views

urlpatterns = [
    path("api/users", views.user_list),
    path("api/users/<int:uid>", views.user_detail),
]
```

**第三步，挂到根路由**（`mysite/urls.py`）：

```python
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("api.urls")),
]
```

```bash
python manage.py runserver 127.0.0.1:8000
```

几个和 Flask 不一样的地方：

- **路径参数靠 `<int:uid>` 声明在 `urls.py`**，不是写在函数装饰器上；同一个路径要支持多种方法，就在视图里判断 `request.method`，或者一个方法一个 `path()`。
- **`JsonResponse` 默认只接受 dict**，返回 list 要 `safe=False`，否则抛 `TypeError`。
- **CSRF 中间件会拦 POST**。Django 默认启用 `CsrfViewMiddleware`，纯 JSON API 没有 session/表单令牌时会被 403，所以上面用了 `@csrf_exempt`；正经做法是走 DRF 或 Token/JWT 认证。
- **`request.body` 只能读一次**，且是 bytes，需要自己 `json.loads`；查询串用 `request.GET`，路径参数就是函数形参。
- **数据库和其他全家桶是内置的**。定义模型后跑迁移即可：

```python
# api/models.py
from django.db import models

class User(models.Model):
    name = models.CharField(max_length=50)
```

```bash
python manage.py makemigrations
python manage.py migrate
```

**DRF：把上面的手写逻辑收成声明式**

```bash
pip install djangorestframework
# settings.py 的 INSTALLED_APPS 加 "rest_framework"
```

```python
# api/serializers.py
from rest_framework import serializers
from .models import User

class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "name"]


# api/views.py
from rest_framework import viewsets
from .models import User
from .serializers import UserSerializer

class UserViewSet(viewsets.ModelViewSet):
    queryset = User.objects.all()
    serializer_class = UserSerializer


# mysite/urls.py
from django.urls import include, path
from rest_framework.routers import DefaultRouter
from api.views import UserViewSet

router = DefaultRouter()
router.register("api/users", UserViewSet)

urlpatterns = [path("", include(router.urls))]
```

`ModelViewSet` + `DefaultRouter` 一次生成五个接口：

| 方法 | 路径 | 动作 |
|---|---|---|
| GET | `/api/users/` | 列表 |
| POST | `/api/users/` | 新增 |
| GET | `/api/users/<id>/` | 详情 |
| PUT / PATCH | `/api/users/<id>/` | 整体 / 部分更新 |
| DELETE | `/api/users/<id>/` | 删除 |

序列化、反序列化、校验、分页、权限、认证都交给 DRF。这也是「什么时候该上 DRF」的答案：接口一多、开始有 CRUD 规律时，手写 `JsonResponse` 就不划算了。完整的 CRUD 三种写法（ORM、通用类视图、DRF ModelViewSet）与状态码对照见 [Django CRUD 是怎么实现的：Model/ORM、通用类视图与 DRF ModelViewSet 的三层分工](2026-11-03-Django-CRUD-是怎么实现的-Model-ORM-通用视图与DRF-ModelViewSet.md)。

### 五、同一个接口，三种写法的逐项对照

| 维度 | 原生 `wsgiref` | Flask | Django 函数视图 | Django + DRF |
|---|---|---|---|---|
| 路由声明 | 手写 `if path == ...` | 装饰器 | `urls.py` 的 `path()` | `router.register()` |
| 路径参数 | 自己 split | `<int:uid>` → 形参 | `<int:uid>` → 形参 | 视图集自动处理 pk |
| 查询参数 | `parse_qs(environ["QUERY_STRING"])` | `request.args` | `request.GET` | `request.query_params` |
| JSON body | 读 `wsgi.input` + `json.loads` | `request.get_json()` | `json.loads(request.body)` | `request.data` |
| 返回 JSON | 自己 dumps + 头 | `jsonify` / 返回 dict | `JsonResponse` | 返回对象，序列化器接管 |
| 状态码 | `start_response("201 Created", ...)` | `(body, 201)` | `JsonResponse(..., status=201)` | 异常或 `Response(status=...)` |
| 自动 CRUD | 无 | 无 | 无 | 有 |
| ORM / 迁移 | 无 | 自选（SQLAlchemy 等） | 内置 | 内置 |
| 后台管理 | 无 | 无 | 内置 admin | 内置 admin |
| 输入校验 | 无 | 自己写 / Pydantic | 表单或自己写 | Serializer |
| 开发服务器 | `make_server` | `app.run()` / `flask run` | `manage.py runserver` | 同左 |
| 生产部署 | 换 gunicorn（应用签名不变） | `gunicorn app:app` | `gunicorn mysite.wsgi:application` | 同左 |
| 异步支持 | 无（WSGI 同步） | 有限（Flask 2.x 起可跑异步视图，但仍受 WSGI 限制） | 有限（ASGI 部署需换 async 视图） | 同左 |

### 六、怎么选

- **原生**：学原理、内网一次性小工具、不能装依赖的环境。别拿它当生产 API。
- **Flask**：接口不多、想自己挑组件（ORM、校验、异步），或者已有项目只想加几个接口。心智负担小，但每个能力都要自己接。
- **Django**：业务要落库、要后台管理、要登录权限、要数据迁移——这些它全自带，约定多但省事。对外提供 REST API 时加 DRF。
- **FastAPI**：如果目标就是纯 JSON API，还想要异步、自动 OpenAPI 文档、Pydantic 校验，它比 Django 轻、比 Flask 现代。它走 ASGI 而不是 WSGI，属于另一个体系。

如果接口是服务间 RPC、要用 HTTP/2 + Protobuf 而不是 JSON，那是另一条路，见 [gRPC 是什么：HTTP/2 上的 Protobuf RPC 与四种流式调用](../network/2026-10-23-gRPC-是什么-HTTP2上的Protobuf-RPC与四种流式调用.md)。

### 七、接口上生产前要补的几件事

框架的开发服务器都只用于开发：单进程、无超时保护、出错直接打堆栈。上线前至少补这些：

1. **WSGI/ASGI server**：gunicorn / uwsgi / uvicorn，多 worker
2. **反向代理**：nginx 挡在前面做 TLS、静态文件、超时和限流
3. **认证**：Session / Token / JWT / OAuth，别裸奔
4. **CORS**：浏览器跨域时配 `Access-Control-Allow-Origin`，Flask 用 flask-cors，Django 用 django-cors-headers
5. **输入校验**：Pydantic / DRF Serializer，别信客户端
6. **统一错误格式 + 日志 + 健康检查**（`/healthz`）
7. **耗时任务别留在请求里**：发邮件、生成报表这类操作丢给任务队列，见 [Celery 是什么：broker/worker/beat 的任务队列原理与 Django/Flask 集成](2026-10-30-Celery-是什么-任务队列原理与Django-Flask集成.md)

## 实测记录

Python 3.13.5；Flask 3.1.3（Werkzeug 3.1.9）；Django 6.1.2。三个例子都用 curl 打过 GET / POST / 不存在路径。

- **原生 wsgiref**：响应头 `Server: WSGIServer/0.2 CPython/3.13.5`；GET 返回 200 + `[{"id": 1, "name": "alice"}]`，POST 返回 201 + 新记录，未知路径返回 404 + `{"error": "not found"}`。
- **Flask**：响应头 `Server: Werkzeug/3.1.9 Python/3.13.5`；GET 200、POST 201、`/api/users/99` 404，JSON 紧凑无空格（`[{"id":1,"name":"alice"}]`）。
- **Django runserver**：响应头同样是 `Server: WSGIServer/0.2 CPython/3.13.5`，印证了 `runserver` 底层就是 wsgiref；另外多出 `X-Frame-Options: DENY`、`X-Content-Type-Options: nosniff`、`Referrer-Policy: same-origin`、`Cross-Origin-Opener-Policy: same-origin` 四个头，来自 Django 默认启用的安全中间件。

## 参考资料

- [PEP 3333 – WSGI 规范](https://peps.python.org/pep-3333/)
- [Python 文档：wsgiref](https://docs.python.org/3/library/wsgiref.html)
- [Flask Quickstart](https://flask.palletsprojects.com/en/stable/quickstart/)
- [Django 官方教程](https://docs.djangoproject.com/en/stable/intro/tutorial01/)
- [Django REST framework Quickstart](https://www.django-rest-framework.org/tutorial/quickstart/)
- [Gunicorn 文档](https://docs.gunicorn.org/)

## 一句话总结

原生那三十行 WSGI 就是 Flask 和 Django 的地基，框架做的无非是把「路由、请求解析、响应序列化」从手写 `if` 变成声明式配置；选型时真正要比的是你要不要它附带的那套 ORM、后台和约定。
