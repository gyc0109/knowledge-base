---
title: Celery 是什么：broker/worker/beat 的任务队列原理、最小示例与 Django/Flask 集成
date: 2026-10-30
category: tech/python
tags: [Celery, Python, 任务队列, 异步任务, Redis, Django, Flask, 定时任务]
status: resolved
---

## 问题

接口里遇到耗时操作——发邮件、生成报表、调外部 API、跑图片处理——不能让 HTTP 请求干等；另外还需要定时任务、失败重试、任务积压时横向加机器。

- Celery 到底是什么，和线程池、`BackgroundTasks` 有什么区别？
- `broker`、`worker`、`result backend`、`beat` 各管什么？
- Django 和 Flask 里怎么接，任务函数写在哪？
- 为什么任务会重复执行、为什么会「发出去没反应」、为什么不能传 ORM 对象？
- 什么规模才值得上 Celery，什么时候用更轻的方案？

## 结论

**Celery 是 Python 的分布式任务队列框架：Web 进程只把「任务名 + 参数」序列化后丢进 broker，独立的 worker 进程从 broker 取出执行，结果可选地写进 result backend。**

```text
Django/Flask 视图 ──delay()──▶ broker（Redis / RabbitMQ）──▶ worker 进程 ──▶ 执行任务
       │                                                        │
       └────────── AsyncResult(id) ◀── result backend ◀─────────┘
```

它解决的不是「开个线程」的问题，而是**跨进程、跨机器、可重试、可监控**地执行任务。代价是要多部署 broker 和 worker 两类进程，并且接受「至少一次投递」——同一个任务可能跑两遍，业务必须幂等。

## 详细分析

### 一、它解决什么问题：把「等」从请求里拿出去

一个注册接口如果同步发邮件：

```text
接收请求 → 校验 → 写库 → 调 SMTP（3 秒）→ 返回
```

用户等 3 秒，并发一高请求线程全被占住。改成异步：

```text
接收请求 → 校验 → 写库 → 把「发邮件」丢进队列（2 毫秒）→ 立即返回 202
                                        │
                                        ▼
                              worker 慢慢发，失败还能重试
```

实测同一个 Celery 任务：第一次 `delay()` 约 183 ms（含建立 Redis 连接），之后约 2 ms；任务本身睡 2 秒，`delay()` 仍然 2 ms 返回，`.get()` 才等 2.01 秒。**「投递」和「执行」是两件独立的事**，这是理解 Celery 的起点。

典型场景：

| 场景 | 例子 |
|---|---|
| 耗时异步 | 发邮件/短信、生成 PDF、图片转码、调 LLM、批量导入 |
| 定时任务 | 每日对账、清理过期数据、定时爬取 |
| 失败重试 | 调第三方接口偶发超时，自动退避重试 |
| 削峰 | 秒杀下单后异步落库、异步通知 |
| 分布式 | 任务多到一台机器跑不完，加 worker 即可 |

### 二、四个角色：producer / broker / worker / backend

下图把一次任务从投递到取结果在四个角色之间的流转按时间顺序串起来。

```mermaid
sequenceDiagram
    participant P as Web 进程 Producer
    participant B as broker Redis 或 RabbitMQ
    participant W as worker 进程
    participant R as result backend
    P->>B: delay 投递任务名与参数
    B-->>W: worker 从队列取出消息 例如 Redis 用 BRPOP
    W->>W: 按 task 字段找到并执行任务函数
    W->>R: 写入任务状态与返回值 配置了 backend 时
    P->>R: .get 阻塞轮询 或 AsyncResult.state 查状态
    R-->>P: 返回结果或当前状态
```

| 角色 | 是什么 | 常见实现 |
|---|---|---|
| Producer（生产者） | 你的 Web 进程，调用 `.delay()` / `.apply_async()` | Django/Flask 应用 |
| Broker（消息中间件） | 存消息的队列，生产者和 worker 的解耦点 | Redis、RabbitMQ |
| Worker（消费者） | 独立进程，从 broker 取消息、执行任务函数 | `celery -A proj worker` |
| Result backend（结果后端） | 存任务状态和返回值，**可选** | Redis、数据库、RPC |

**Celery 本身不是队列**，队列是 broker 提供的；Celery 负责的是任务注册、消息协议、重试、定时、并发模型这一整套。

投递到 broker 的消息大致是这样一条 JSON（任务名就是函数路径）：

```json
{
  "task": "tasks.add",
  "id": "a1b3a4bb-bb95-4af2-89d1-c05918d9342c",
  "args": [2, 3],
  "kwargs": {},
  "retries": 0,
  "eta": null,
  "expires": null
}
```

worker 靠 `task` 字段在自己的任务注册表里找函数——所以**生产者和 worker 必须加载同一份任务代码**，改了任务名，队列里的旧消息就找不到处理函数。

Redis 作为 broker 时，消息放在 list（默认队列名 `celery`），worker 用 `BRPOP` 取；执行中的消息会进 unacked 结构，等 ack 后才删除。

### 三、最小可用示例（实测跑通）

```python
# tasks.py
import time

from celery import Celery

app = Celery(
    "demo",
    broker="redis://127.0.0.1:6379/0",
    backend="redis://127.0.0.1:6379/1",
)
app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="Asia/Shanghai",
)


@app.task
def add(x, y):
    return x + y


@app.task
def slow(seconds):
    time.sleep(seconds)
    return f"slept {seconds}s"
```

启动 worker（另一个终端）：

```bash
celery -A tasks worker --loglevel=info
```

调用：

```python
from tasks import add, slow

r = add.delay(2, 3)          # 投递，立即返回 AsyncResult
print(r.id)                  # 任务 id（UUID）
print(r.get(timeout=10))     # 5，阻塞等结果

r = slow.delay(2)
print(r.get(timeout=10))     # slept 2s
```

几个要点：

- **`.delay(*args)` 等价于 `.apply_async(args=args)`**，只是写法短；需要 `countdown`、`eta`、`queue`、`expires` 时用 `apply_async`。
- **`.get()` 是阻塞轮询后端**，不要在 Web 请求里调它——那就退化回同步了。要查状态用 `AsyncResult(id).state`。
- **broker 和 backend 用不同的 Redis db**（上面是 `/0` 和 `/1`），避免键冲突和误清。
- **worker 以 root 运行会打安全警告**（容器里常见），可用 `C_FORCE_ROOT=1` 环境变量或 `--uid` 指定普通用户。
- **Windows 没有 prefork**，worker 要加 `--pool=solo`（或 eventlet）。

### 四、任务状态与失败处理

下图把一次任务从投递到终态的分支走一遍，重点是自动重试与最终失败的区别。

```mermaid
flowchart TD
    A["调用 delay 把任务投递到 broker"] --> B["状态 PENDING 可能还在队列或后端暂无记录"]
    B --> C["worker 取出并执行任务"]
    C --> D{"执行是否抛异常?"}
    D -->|"否"| E["状态 SUCCESS 结果写入 backend"]
    D -->|"是"| F{"是 self.retry 且未达到 max_retries?"}
    F -->|"是"| G["状态 RETRY 重新投递并累加 retries"]
    G --> C
    F -->|"否"| H["状态 FAILURE 默认 .get 会重新抛出异常"]
```

状态机（`AsyncResult.state`）：

| 状态 | 含义 |
|---|---|
| `PENDING` | 未知：可能还没投递、还在队列、worker 没收到、或结果已过期 |
| `STARTED` | 开始执行（需开 `task_track_started=True`） |
| `SUCCESS` | 成功，结果在后端 |
| `FAILURE` | 抛了未捕获异常，`.get()` 会重新抛出 |
| `RETRY` | 正在重试 |
| `REVOKED` | 被取消 |

**`PENDING` 不等于「没执行」**，它只是「后端里没有终态记录」。消息丢了、worker 没起、结果过期，看到的都是 PENDING。

自动重试：

```python
@app.task(bind=True, max_retries=3, default_retry_delay=1)
def flaky(self):
    attempt = self.request.retries + 1
    if attempt < 3:
        raise self.retry(exc=RuntimeError(f"fail #{attempt}"))
    return f"ok after {attempt} attempts"
```

`bind=True` 让第一个参数是任务实例 `self`，`self.retry()` 会重新投递并累加 `retries`。实测第三次成功，返回 `ok after 3 attempts`。

失败的任务：

```python
@app.task
def boom():
    raise ValueError("boom")
```

实测 `r.get()` 抛 `ValueError: boom`，`r.state == "FAILURE"`，`r.traceback` 里有完整堆栈。不想让 `.get()` 抛异常就传 `propagate=False`，改看 `r.result`。

### 五、接进 Django

标准结构是「项目级 `celery.py` + 每个 app 的 `tasks.py`」：

```python
# mysite/celery.py
import os
from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "mysite.settings")
app = Celery("mysite")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()
```

```python
# mysite/__init__.py
from .celery import app as celery_app

__all__ = ("celery_app",)
```

```python
# mysite/settings.py
CELERY_BROKER_URL = "redis://127.0.0.1:6379/0"
CELERY_RESULT_BACKEND = "redis://127.0.0.1:6379/1"
```

```python
# api/tasks.py
from celery import shared_task

@shared_task
def send_welcome_email(user_id):
    ...
```

```python
# api/views.py
from .tasks import send_welcome_email

def register(request):
    user = User.objects.create(...)
    send_welcome_email.delay(user.pk)      # 传主键，不传对象
    return JsonResponse({"id": user.pk}, status=201)
```

要点：

- **`namespace="CELERY"`** 让 Django 配置里的 `CELERY_BROKER_URL` 映射成 Celery 的 `broker_url`。
- **`autodiscover_tasks()`** 自动导入每个 app 的 `tasks.py`，不用手写 import。
- **`shared_task`** 不绑定具体 app，可复用；独立 Celery 项目里也可以用 `app.task`。
- **worker 启动命令在项目根目录**：`celery -A mysite worker -l info`。
- **别传模型实例**，传 `pk`，任务里重新查库——实例序列化不了，查出来的也可能是旧数据。

**事务陷阱**：`transaction.on_commit` 之前投递，worker 可能在事务提交前查库，查不到刚创建的行。

```python
from django.db import transaction

transaction.on_commit(lambda: send_welcome_email.delay(user.pk))
```

### 六、接进 Flask

Flask 没有 `autodiscover`，常见做法是工厂函数把 app 包一层，让任务运行在应用上下文里：

```python
# celery_app.py
from celery import Celery

def make_celery(app):
    celery = Celery(
        app.import_name,
        broker=app.config["CELERY_BROKER_URL"],
        backend=app.config.get("CELERY_RESULT_BACKEND"),
    )
    celery.conf.update(app.config)

    class ContextTask(celery.Task):
        def __call__(self, *args, **kwargs):
            with app.app_context():
                return self.run(*args, **kwargs)

    celery.Task = ContextTask
    return celery
```

```python
# app.py
from flask import Flask
from celery_app import make_celery

app = Flask(__name__)
app.config["CELERY_BROKER_URL"] = "redis://127.0.0.1:6379/0"
celery = make_celery(app)

@celery.task
def send_email(to):
    ...

@app.post("/register")
def register():
    send_email.delay("a@example.com")
    return {"status": "queued"}, 202
```

`ContextTask` 的作用是让任务里能用 `current_app`、数据库连接等依赖 Flask app 的东西；不用 Flask 上下文的话，连 `Celery(broker=...)` 直接定义任务也行。

### 七、定时任务：beat

Celery 的定时不是 worker 自己做的，而是 **beat 进程**按计划往 broker 投递，worker 照常消费：

```python
from celery.schedules import crontab

app.conf.beat_schedule = {
    "cleanup-every-night": {
        "task": "tasks.cleanup",
        "schedule": crontab(hour=2, minute=0),
    },
    "ping-every-30s": {
        "task": "tasks.ping",
        "schedule": 30.0,
    },
}
app.conf.timezone = "Asia/Shanghai"
```

```bash
celery -A tasks beat --loglevel=info
```

要点：

- **beat 必须单实例**。起两个 beat 会把同一个定时任务投递两遍。
- 生产上 beat 和 worker 分开部署，beat 挂了定时任务就停（不报错，只是不再投递）。
- 简单定时也可以直接用 cron 调一个管理命令，不一定要 beat；beat 的优势是配置在代码里、与任务共用一套监控。

### 八、可靠性：至少一次，不是恰好一次

Celery 默认的投递语义是 **at-least-once**：正常情况一次，异常情况可能重复。要做到「尽量不丢」：

```python
app.conf.task_acks_late = True                 # 执行完才 ack
app.conf.task_reject_on_worker_lost = True     # worker 被杀时重新入队
```

代价是重复概率上升，**任务必须幂等**：用业务唯一键去重、用数据库唯一约束兜底、或者先查状态再执行。

几个容易踩的可靠性问题：

| 问题 | 原因 | 处理 |
|---|---|---|
| 任务执行两遍 | `acks_late` + worker 崩溃重投 | 幂等设计，别依赖「只跑一次」 |
| 长任务被重复投递 | Redis broker 的 `visibility_timeout` 默认 1 小时，超时未 ack 的消息会被重新可见 | 设 `broker_transport_options={"visibility_timeout": 长于最长任务}` |
| worker 崩溃丢任务 | 默认先 ack 后执行 | 开 `acks_late` |
| 结果后端无限增长 | 每个任务结果都存 | 设 `result_expires`，不需要结果的任务加 `ignore_result=True` |
| 消息没持久化 | Redis 没开 AOF/RDB，重启丢队列 | 开持久化；RabbitMQ 用 durable queue |
| 任务找不到 | worker 没导入对应模块 / 任务名改了 | 检查 `autodiscover` 与部署版本一致性 |

### 九、并发、队列与部署

- **默认 prefork**：worker 按 CPU 数起子进程，`--concurrency=4` 调整。CPU 密集任务调大；IO 密集可考虑 eventlet/gevent，但更推荐把 IO 交给异步框架。
- **快慢任务分队列**，避免长任务堵住短任务：

```python
app.conf.task_routes = {
    "tasks.send_email": {"queue": "mail"},
    "tasks.generate_report": {"queue": "heavy"},
}
```

```bash
celery -A proj worker -Q mail -c 8
celery -A proj worker -Q heavy -c 2
```

- **生产用 systemd/supervisor 托管**，不要前台 `nohup`；`celery -A proj worker -l info --pidfile=/run/celery.pid`。
- **优雅停机**：`SIGTERM` 是 warm shutdown，等当前任务跑完；`SIGQUIT`/强杀会中断任务。
- **监控用 Flower**：`celery -A proj flower`，看队列长度、任务耗时、失败率；生产至少监控队列积压和失败率。

### 十、踩坑清单

1. **传了不可序列化的参数**：自定义对象在 `delay()` 当场抛 `EncodeError`；`datetime` 会被 kombu 的 JSON 编码器转成字符串，任务里拿到的不是原对象（实测 `datetime + str` 直接 TypeError）。**参数只传基本类型，复杂数据传主键/ID。**
2. **事务未提交就投递**：worker 查不到数据，用 `transaction.on_commit`。
3. **在请求里 `.get()`**：等于同步等待，白用 Celery。
4. **把 Celery 当「定时器」用但没起 beat**：任务永远不执行。
5. **beat 多实例**：定时任务重复触发。
6. **worker 和 Web 代码版本不一致**：任务签名对不上，消息解析失败。
7. **Redis 当 broker 没设密码又暴露公网**：等于把任务队列送人。
8. **结果后端存了敏感数据**：任务返回值别塞密码、Token。
9. **Windows 用默认 prefork**：起不来，用 `--pool=solo`。
10. **root 跑 worker**：Celery 会警告，容器里设 `C_FORCE_ROOT=1` 或换用户。

### 十一、什么时候不该用 Celery

| 需求 | 更轻的选择 |
|---|---|
| 请求结束后顺手跑一下（几秒内） | FastAPI `BackgroundTasks`、线程池 |
| 只是定时跑脚本 | cron / systemd timer / K8s CronJob |
| 任务量小、只要个队列 | RQ（基于 Redis，API 极简）、Dramatiq |
| 全异步项目 | arq（asyncio + Redis） |
| 云上、不想运维 broker | AWS SQS + Celery / 云任务队列 |

Celery 的复杂度主要不在写任务，而在**运维**：broker 高可用、worker 扩缩容、beat 单点、结果清理、监控告警。任务量没到「多进程跑不完、需要重试和定时」的程度，先别上。

### 十二、同类方案对照

| 方案 | broker | 定时 | 重试 | 结果 | 复杂度 | 适合 |
|---|---|---|---|---|---|---|
| Celery | Redis / RabbitMQ 等 | 有（beat） | 内置 | 有 | 高 | 中大型、需要完整能力 |
| RQ | Redis | 需 rq-scheduler | 有限 | 有 | 低 | 小项目、简单队列 |
| Dramatiq | Redis / RabbitMQ | 有 | 内置 | 有 | 中 | 想要 Celery 能力但更简单 |
| arq | Redis | 有 | 有 | 有 | 低 | asyncio 项目 |
| BackgroundTasks | 无（进程内） | 无 | 无 | 无 | 极低 | 请求后小任务 |
| cron / K8s CronJob | 无 | 有 | 无 | 无 | 低 | 纯定时脚本 |

## 实测记录

Python 3.13.5、Celery 5.6.3、redis-py 8.1.0，broker 与 backend 分别用 Redis 的 db 0 和 db 1，worker 用 `--pool=solo`。

- `add.delay(2, 3)` 首次返回约 183 ms（含连接建立），第二次约 2 ms；`.get(timeout=10)` 返回 `5`。
- `slow.delay(2)` 投递耗时约 2 ms，`.get()` 在约 2.01 s 后返回 `slept 2s`，状态 `SUCCESS`。
- `flaky` 任务前两次 `self.retry()`，第三次成功，返回 `ok after 3 attempts`。
- `boom` 任务抛 `ValueError`：`.get()` 重新抛出 `ValueError: boom`，`state` 为 `FAILURE`，`traceback` 含完整堆栈。
- 传自定义对象给 `delay()`，当场抛 `kombu.exceptions.EncodeError: Object of type ... is not JSON serializable`；传 `datetime` 不报错，但被编码成字符串，任务里参与加法时抛 `TypeError`。
- worker 以 root 启动时打印安全警告，但能正常就绪并消费任务。
- Redis broker 上的默认队列名为 `celery`，消息体是 JSON，任务名形如 `tasks.add`。

## 参考资料

- [Celery 官方文档](https://docs.celeryq.dev/)
- [Celery + Django 官方指南](https://docs.celeryq.dev/en/stable/django/first-steps-with-django.html)
- [Celery + Flask 官方指南](https://docs.celeryq.dev/en/stable/userguide/first-steps-with-celery.html)
- [Celery 任务重试](https://docs.celeryq.dev/en/stable/userguide/tasks.html#retrying)
- [Celery 定时任务 beat](https://docs.celeryq.dev/en/stable/userguide/periodic-tasks.html)
- [Redis broker 的 visibility_timeout](https://docs.celeryq.dev/en/stable/getting-started/backends-and-brokers/redis.html#visibility-timeout)
- [Flower 监控](https://flower.readthedocs.io/)

## 一句话总结

Celery 把「执行」搬到 HTTP 请求之外，用 broker 解耦生产者和 worker，换来异步、重试、定时和横向扩容；代价是至少一次投递要求业务幂等，以及 broker、worker、beat 三套进程的部署与监控。
