# 实验配置区（lab）

放学习过程中用到的 mihomo 配置，全部是**可提交**的最小实验，不含任何订阅或节点信息。

| 文件 | 用途 |
| --- | --- |
| `config.yaml` | 最小可跑配置：mixed 入站 + DIRECT 出站 + fake-ip DNS，用于验证编译产物 |
| `bad/*.yaml` | 阶段 1 的故意写坏配置（规则引用不存在的节点、YAML 语法错、`default-nameserver` 用域名），用 `-t` 复现报错 |

约定：

- 配置里只写 `DIRECT` / `REJECT` 出站，需要真实节点时用本地临时文件，别提交；
- 启动指定数据目录和配置：内核在 `-d` 指定的目录写 `cache.db`（已进 `.gitignore`），日志走 stdout；
- 源码在 `../mihomo/`（`.gitignore` 已忽略，浅克隆 v1.19.33）。
