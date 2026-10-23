# 代理客户端学习区（proxy）

汇总「代理客户端 / 内核」相关的学习文档与实验代码，**一个工具一个子目录**。

## 现有子目录

| 目录 | 放什么 | 状态 |
| --- | --- | --- |
| [`clash/`](clash/README.md) | Clash 系：mihomo 内核源码导读、ShellCrash 排错记录、可运行教学示例 | 有内容 |
| `v2ray/` | V2Ray 系：v2ray-core / Xray 的配置结构、协议实现、路由规则 | 预留 |
| [`sing-box/`](sing-box/README.md) | sing-box：配置模型、inbounds/outbounds/route 与 DNS | 工作区已建，笔记待补 |

预留目录等有笔记时再 `mkdir`——空的分类目录不会出现在索引里，提前建反而让人以为漏了文件。`sing-box/` 先建是因为它的目录约定、`.gitignore` 和对照表要先定下来，笔记随学习进度补。

## 为什么按工具分，不按协议分

同一个协议往往被多个客户端支持：VMess / VLESS 出自 V2Ray 系，trojan、shadowsocks、hysteria2、anytls 在 mihomo 和 sing-box 里都能跑。按协议分，同一份「trojan 怎么工作」的笔记放哪个工具目录都不合适；按工具分，出问题的人先知道自己装的是哪个软件，查找路径最短。

协议本身、TLS 握手、DNS 这些**跨工具**的知识仍放在 `tech/network/` 的常规两级目录里，各工具目录只写「这个软件怎么把它实现出来」。

## 三层结构怎么区分

初学容易把这几层混在一起：

| 层 | 作用 | 例子 |
| --- | --- | --- |
| 内核 | 真正解析配置、匹配规则、建立连接 | mihomo、v2ray-core / Xray、sing-box |
| 壳 / 面板 | 下载内核、生成配置、管启停与订阅 | ShellCrash、OpenClash、v2rayA |
| 订阅 | 服务商下发的节点清单或整份配置 | base64 节点列表、`config.yaml` |

排错时先确认问题在哪一层：壳生成的配置错了，换内核也没用；内核版本不支持某个协议字段，改壳的选项同样无效。

## 新增一个工具目录

```bash
mkdir -p tech/proxy/v2ray/examples
```

1. 笔记的 `category` 写全路径（`tech/proxy/v2ray`），必须和目录一致，否则索引标 ⚠️；
2. 目录说明写 `README.md`——这个文件名全局跳过索引，可以放心描述结构；
3. `examples/` 里的代码不受索引影响（`build_index.py` 只扫 `.md`）；
4. 要 clone 源码或放抓包文件，在新目录的 `.gitignore` 里忽略掉，参考 [`clash/.gitignore`](clash/.gitignore)。

## 建议的学习顺序

1. 先建立整体模型：[mihomo 内核源码导读](clash/2026-10-22-mihomo内核源码导读-从启动到一条连接走完.md) 把「入站 → 元数据 → 规则 → 出站 → 转发」这条链路讲全了，换成 V2Ray 或 sing-box，骨架是同一套；
2. 再动手跑 [`clash/examples/toy_proxy.py`](clash/examples/toy_proxy.py)，一百行看完主干；
3. 然后对照具体工具的配置格式：Clash 是 YAML 的 `proxies` / `proxy-groups` / `rules`，V2Ray 系是 JSON 的 `inbounds` / `outbounds` / `routing`——结构不同，但都在描述同一件事。
