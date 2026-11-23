---
title: Django CRUD 是怎么实现的：Model/ORM、通用类视图与 DRF ModelViewSet 的三层分工
date: 2026-11-03
category: tech/python
tags: [Django, DRF, CRUD, ORM, ModelViewSet, 通用视图, Python]
status: resolved
---

## 问题

Django 里「增删改查」到底写在哪、怎么写？

- CRUD 的四个动作分别落在 Model、View、URL 的哪一层？
- 传统页面（服务端渲染）和 JSON API 两套写法，各自的代码长什么样？
- `ModelViewSet` 凭什么一次生成五个接口，Router 生成了哪些 URL？
- 为什么 `QuerySet.update()` 不更新 `auto_now` 字段？`PUT` 和 `PATCH` 有什么区别？
- 状态码 201 / 204 / 400 / 404 分别在什么情况下返回？

## 结论

**Django 的 CRUD 是三层分工：ORM 负责数据怎么动，视图负责 HTTP 方法怎么映射到数据动作，URLconf 负责路径怎么找到视图。**

```text
URL + HTTP 方法 ──路由──▶ 视图 ──调用──▶ ORM ──SQL──▶ 数据库
```

同一套 Model 之上有两种视图写法：

| 写法 | 产物 | 一个 CRUD 要写什么 |
|---|---|---|
| 通用类视图（`ListView` / `DetailView` / `CreateView` / `UpdateView` / `DeleteView`） | HTML 页面，服务端渲染 | 5 个视图类 + 5 个模板 + 路由 |
| DRF `ModelViewSet` + Router | JSON API | 1 个 Serializer + 1 个 ViewSet + 1 行 `router.register()` |

最短的 API CRUD：

```python
class ProductViewSet(viewsets.ModelViewSet):
    queryset = Product.objects.all()
    serializer_class = ProductSerializer

router.register("products", ProductViewSet)
```

Router 自动生成 `GET/POST /api/products/` 和 `GET/PUT/PATCH/DELETE /api/products/{pk}/`，五个动作对应 `list / create / retrieve / update / partial_update / destroy`。

## 详细分析

### 一、数据层：Model 与迁移

CRUD 的地基是模型。一个商品表：

```python
# catalog/models.py
from django.db import models


class Product(models.Model):
    name = models.CharField(max_length=100)
    price = models.DecimalField(max_digits=8, decimal_places=2)
    stock = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return self.name
```

建表不是手写 SQL，而是生成迁移再执行：

```bash
python manage.py makemigrations catalog   # 根据模型差异生成迁移文件
python manage.py migrate                  # 把迁移应用到数据库
```

`makemigrations` 产出 `catalog/migrations/0001_initial.py`，里面是 `CreateModel` 操作；`migrate` 执行它，并在 `django_migrations` 表里记一笔，下次不会重复执行。改字段就再生成一个迁移，**不要手改数据库表结构**——模型和迁移是唯一事实来源。

### 二、ORM 的 CRUD：五个动作的写法

| 动作 | 写法 | 实际 SQL | 说明 |
|---|---|---|---|
| Create | `Product.objects.create(name=..., price=...)` | `INSERT` | 一步创建并保存 |
| Create | `p = Product(...); p.save()` | `INSERT` | 先构造后保存，可先改字段 |
| Read 单条 | `Product.objects.get(pk=1)` | `SELECT ... WHERE id=1` | 找不到抛 `DoesNotExist` |
| Read 列表 | `Product.objects.filter(stock__gt=0)` | `SELECT ... WHERE stock > 0` | 返回 QuerySet，惰性执行 |
| Read 全部 | `Product.objects.all()` | `SELECT ...` | 同上 |
| Update 单条 | `p.stock = 5; p.save()` | `UPDATE ... WHERE id=?` | 触发 `save()`、`auto_now`、信号 |
| Update 批量 | `Product.objects.filter(...).update(stock=5)` | 一条 `UPDATE` | **不触发 `save()` / `auto_now` / 信号** |
| Delete 单条 | `p.delete()` | `DELETE ... WHERE id=?` | 返回 `(删除条数, {表名: 条数})` |
| Delete 批量 | `Product.objects.filter(...).delete()` | 一条 `DELETE` | 同上 |
| 有则更新、无则创建 | `Product.objects.update_or_create(...)` | `SELECT` + `INSERT/UPDATE` | 常用于幂等导入 |
| 有则取、无则建 | `Product.objects.get_or_create(...)` | `SELECT` + `INSERT` | 返回 `(对象, 是否新建)` |

实测几个容易误解的行为：

```python
Product.objects.filter(pk=999).exists()   # False，不抛异常
Product.objects.get(pk=999)               # 抛 Product.DoesNotExist

before = p.updated_at
Product.objects.filter(pk=p.pk).update(stock=9)
p.refresh_from_db()
p.updated_at == before                    # True：update() 绕过了 save()

p.stock = 5
p.save()
p.refresh_from_db()
p.updated_at != before                    # True：save() 触发了 auto_now

p.delete()                                # (1, {'catalog.Product': 1})
```

**`get()` 和 `filter()` 的区别**是 Django 新手第一个坑：`get()` 期望恰好一条，找不到抛异常、多于一条也抛 `MultipleObjectsReturned`；`filter()` 永远返回 QuerySet，没有就是空集，适合「列表页」和「存在性判断」。

QuerySet 是**惰性**的：`qs = Product.objects.filter(...)` 这时不查库，直到 `for`、`list()`、`len()`、切片、序列化才执行。所以链式调用可以随便拼条件，不会产生多次查询。

### 三、URL 与方法：REST 的对应关系

CRUD 落到 HTTP 上，就是方法 + 路径：

| 动作 | 方法 | 路径 | 成功状态码 |
|---|---|---|---|
| 列表 | GET | `/api/products/` | 200 |
| 新增 | POST | `/api/products/` | 201 |
| 详情 | GET | `/api/products/{pk}/` | 200 |
| 全量更新 | PUT | `/api/products/{pk}/` | 200 |
| 局部更新 | PATCH | `/api/products/{pk}/` | 200 |
| 删除 | DELETE | `/api/products/{pk}/` | 204 |

DRF 的 Router 就是按这张表生成 URL 的；传统通用视图则把每个动作拆成独立路径（`/products/new/`、`/products/1/edit/`、`/products/1/delete/`），用 HTML 表单的 POST 代替 PUT/DELETE。

### 四、方式一：DRF ModelViewSet（JSON API）

```python
# catalog/serializers.py
from rest_framework import serializers
from .models import Product


class ProductSerializer(serializers.ModelSerializer):
    class Meta:
        model = Product
        fields = ["id", "name", "price", "stock", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]
```

```python
# catalog/views.py
from rest_framework import viewsets
from .models import Product
from .serializers import ProductSerializer


class ProductViewSet(viewsets.ModelViewSet):
    queryset = Product.objects.all()
    serializer_class = ProductSerializer
```

```python
# catalog/urls.py
from django.urls import include, path
from rest_framework.routers import DefaultRouter
from . import views

router = DefaultRouter()
router.register("products", views.ProductViewSet, basename="product")

urlpatterns = [
    path("api/", include(router.urls)),
]
```

三部分各管什么：

- **Serializer**：把模型实例 ↔ JSON 互转；入站时做字段校验（必填、类型、长度），出站时决定暴露哪些字段；`create()` / `update()` 最终调用 ORM。
- **ViewSet**：把五个 mixin 组合起来——`ListModelMixin`（list）、`CreateModelMixin`（create）、`RetrieveModelMixin`（retrieve）、`UpdateModelMixin`（update / partial_update）、`DestroyModelMixin`（destroy）。它本身不处理 URL，只提供方法。
- **Router**：把 ViewSet 的方法绑定到 URL 和 HTTP 方法上，生成上表那六个端点。

实测结果（SQLite，Django 6.1.2 + DRF 3.18.3）：

```text
POST /api/products/           201  {"id":1,"name":"键盘","price":"199.00",...}
POST /api/products/ (缺 name) 400  {"name":["This field is required."]}
GET  /api/products/           200  [{"id":1,...}]
GET  /api/products/1/         200  {...}
PUT  /api/products/1/         200  全量替换
PATCH /api/products/1/        200  只改传入字段
DELETE /api/products/1/       204  无响应体
GET  /api/products/1/ (已删)  404
PATCH /api/products/999/      404
```

两个细节：

- **`DecimalField` 序列化成字符串** `"199.00"`，不是数字。这是有意为之：浮点会丢精度，金额用字符串传输，客户端自己决定怎么解析。
- **PUT 是全量更新，PATCH 是局部更新**。PUT 缺必填字段返回 400；PATCH 只校验传入的字段。

### 五、方式二：通用类视图（服务端渲染）

传统页面不需要 JSON，用 Django 自带的五个通用视图：

```python
# catalog/views.py
from django.urls import reverse_lazy
from django.views.generic import (
    CreateView, DeleteView, DetailView, ListView, UpdateView,
)
from .models import Product


class ProductListView(ListView):
    model = Product
    template_name = "catalog/product_list.html"
    context_object_name = "products"


class ProductDetailView(DetailView):
    model = Product
    template_name = "catalog/product_detail.html"


class ProductCreateView(CreateView):
    model = Product
    fields = ["name", "price", "stock"]
    template_name = "catalog/product_form.html"
    success_url = reverse_lazy("product-list")


class ProductUpdateView(UpdateView):
    model = Product
    fields = ["name", "price", "stock"]
    template_name = "catalog/product_form.html"
    success_url = reverse_lazy("product-list")


class ProductDeleteView(DeleteView):
    model = Product
    template_name = "catalog/product_confirm_delete.html"
    success_url = reverse_lazy("product-list")
```

```python
# catalog/urls.py
urlpatterns = [
    path("products/", views.ProductListView.as_view(), name="product-list"),
    path("products/new/", views.ProductCreateView.as_view(), name="product-create"),
    path("products/<int:pk>/", views.ProductDetailView.as_view(), name="product-detail"),
    path("products/<int:pk>/edit/", views.ProductUpdateView.as_view(), name="product-update"),
    path("products/<int:pk>/delete/", views.ProductDeleteView.as_view(), name="product-delete"),
]
```

模板里表单必须带 CSRF token：

```html
<form method="post">
  {% csrf_token %}
  {{ form.as_p }}
  <button type="submit">保存</button>
</form>
```

`CreateView` / `UpdateView` 会自动根据 `fields` 生成 `ModelForm`，校验、保存、重定向一条龙；不写 `form_valid()` 也能用。

实测行为：

```text
GET  /products/            200  列表页
GET  /products/4/          200  详情页
GET  /products/999/        404
GET  /products/new/        200  带 csrf token 的表单
POST /products/new/（无 token） 403
POST /products/new/（有 token） 302 重定向到 /products/
POST /products/4/edit/     302  更新成功
POST /products/4/delete/   302  删除成功，再访问详情 404
```

**403 不是 bug**：Django 的 `CsrfViewMiddleware` 对 POST/PUT/PATCH/DELETE 强制校验 token。浏览器表单靠 `{% csrf_token %}` 生成的隐藏字段 + cookie；用 curl/requests 调这类视图，要么先 GET 表单拿 token，要么给 API 用 `@csrf_exempt`（仅限无 session 认证的纯 JSON API），要么直接用 DRF。

### 六、方式三：函数视图手写

不想用类视图、逻辑又很定制时，函数视图最直白：

```python
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
import json

from .models import Product


def product_list(request):
    if request.method == "GET":
        data = list(Product.objects.values("id", "name", "price", "stock"))
        return JsonResponse(data, safe=False)
    if request.method == "POST":
        payload = json.loads(request.body or b"{}")
        product = Product.objects.create(**payload)
        return JsonResponse({"id": product.pk}, status=201)
    return JsonResponse({"error": "method not allowed"}, status=405)


def product_detail(request, pk):
    product = get_object_or_404(Product, pk=pk)
    if request.method == "GET":
        return JsonResponse({"id": product.pk, "name": product.name})
    if request.method == "DELETE":
        product.delete()
        return JsonResponse({}, status=204)
    return JsonResponse({"error": "method not allowed"}, status=405)
```

`get_object_or_404` 是 Django 提供的快捷方式，查不到直接返回 404，省掉 try/except。这种方式适合接口少、逻辑特殊的场景；接口一多，手写的方法判断和字段校验很快会失控，就该换 DRF。

### 七、Admin：不用写代码的 CRUD

```python
# catalog/admin.py
from django.contrib import admin
from .models import Product


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "price", "stock", "created_at")
    search_fields = ("name",)
```

`/admin/` 立刻拥有列表、搜索、新增、编辑、删除、批量操作和权限控制。它适合内部运营和排查数据，**不适合当对外 API**：没有版本、没有稳定的 JSON 契约、权限模型也绑在 Django 的 user/group 上。

### 八、常见坑

1. **`get()` vs `filter()`**：查不到时前者抛 `DoesNotExist`，后者返回空 QuerySet。列表页用 `filter`，取单条用 `get_object_or_404`。
2. **`QuerySet.update()` 不触发 `save()`**：`auto_now` 不更新、信号不触发、`save()` 里的自定义逻辑不执行。需要这些副作用就逐条 `save()`，或者手动写 `updated_at=timezone.now()`。
3. **PUT 和 PATCH 混用**：PUT 是全量替换，缺字段 400；只想改一个字段用 PATCH。
4. **404 和 400 别搞反**：资源不存在是 404，参数不合法是 400；DRF 自动区分，手写视图要自己判断。
5. **CSRF**：模板表单必须 `{% csrf_token %}`；JSON API 用 DRF 或显式 `@csrf_exempt`，不要为了省事关掉整个中间件。
6. **N+1 查询**：列表里访问外键属性会每行查一次，用 `select_related()`（一对一/多对一）或 `prefetch_related()`（多对多/一对多）。
7. **列表没分页**：DRF 默认不分页，数据一多就全量返回；在 settings 里配 `DEFAULT_PAGINATION_CLASS` 和 `PAGE_SIZE`。
8. **删除是硬删除**：`delete()` 直接从表里删；需要保留历史就加 `is_deleted` 字段做软删除，或在模型里重写 `delete()`。
9. **并发扣库存**：`product.stock -= 1; save()` 在并发下会超卖，用 `transaction.atomic()` + `select_for_update()`，或者用 `F("stock") - 1` 原子更新。
10. **Serializer 暴露敏感字段**：`fields = "__all__"` 会把 password、token 一起吐出去，明确列字段并设 `read_only_fields`。

### 九、从零到能用的顺序

```bash
python manage.py startapp catalog          # 1. 建应用
# 2. 写 models.py
python manage.py makemigrations catalog    # 3. 生成迁移
python manage.py migrate                   # 4. 建表
# 5. 写 serializers.py / views.py / urls.py
python manage.py runserver                 # 6. 起服务
```

页面 CRUD 再加模板和通用视图；API CRUD 用 Serializer + ViewSet + Router；内部管理直接注册 admin。

## 实测记录

Django 6.1.2、DRF 3.18.3、Python 3.13.5、SQLite。

DRF 接口：

- `POST /api/products/` 返回 201，响应体含 `id`、`created_at`、`updated_at`；`price` 是字符串 `"199.00"`。
- 缺 `name` 的 POST 返回 400，响应体 `{"name":["This field is required."]}`。
- `GET` 列表/详情 200；`PUT` 缺必填字段 400；`PATCH` 只改传入字段 200。
- `DELETE` 返回 204（无 body）；删除后再 GET 返回 404；`PATCH` 不存在的 id 返回 404。

通用类视图：

- 列表、详情、新增、编辑、删除页面均 200；不存在的 id 返回 404。
- 不带 CSRF token 的 POST 返回 403；带 token 的新增/编辑/删除均返回 302 重定向到列表页，删除后详情 404。

ORM：

- `get(pk=999)` 抛 `DoesNotExist`，`filter(pk=999).exists()` 返回 `False`。
- `QuerySet.update()` 后 `updated_at` 不变；`save()` 后 `updated_at` 变化。
- `delete()` 返回 `(1, {'catalog.Product': 1})`。

## 参考资料

- [Django 模型与数据库查询](https://docs.djangoproject.com/zh-hans/stable/topics/db/queries/)
- [Django 迁移](https://docs.djangoproject.com/zh-hans/stable/topics/migrations/)
- [Django 基于类的视图](https://docs.djangoproject.com/zh-hans/stable/topics/class-based-views/)
- [Django 通用编辑视图](https://docs.djangoproject.com/zh-hans/stable/ref/class-based-views/generic-editing/)
- [DRF Serializers](https://www.django-rest-framework.org/api-guide/serializers/)
- [DRF ViewSets](https://www.django-rest-framework.org/api-guide/viewsets/)
- [DRF Routers](https://www.django-rest-framework.org/api-guide/routers/)

## 一句话总结

Django 的 CRUD 是「ORM 管数据、视图管 HTTP、路由管映射」的三层分工，通用视图和 DRF 只是把重复部分封装掉；选 DRF 就是选 JSON 和自动生成五个接口，选通用视图就是选模板渲染，两者底下是同一套 Model 和 QuerySet。
