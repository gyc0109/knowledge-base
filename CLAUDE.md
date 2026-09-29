# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 这个仓库是什么

个人技术知识库，**不是软件项目**。内容是 Markdown 笔记（日常技术问题 + 查证结论），组织形态对齐技术博客（分类 / 标签 / 时间线），frontmatter 字段名对齐 VanBlog 以便日后直接导入发布。

没有构建、依赖安装和测试框架，全部逻辑就是 `scripts/build_index.py` 一个纯标准库脚本。已启用 git（分支 `main`）。

## 讲解约定

这个库的用途是回答用户的技术问题并把答案沉淀下来，所以**讲解方式本身就是产出物的一部分**：

- **按学习者视角讲透，不要只给一句结论或定义。** 用户是来学技术的，不是来查手册的。
- **结论先行**，之后展开原理、来龙去脉和边界——为什么是这样、什么情况下不成立。
- **配举例、对比、表格、命令片段**，把抽象概念落到可观察的具体场景。
- **排错类问题按四段走**：现象 → 排查步骤 → 修复命令 → 验证方案。这个骨架让半年后的自己（或你）能直接跳到需要的那一段，`TEMPLATE.md` 里有同样一份。
- 记笔记同理：「结论」一节是给索引和快速回看用的，可以很短；但「详细分析」要写到**半年后的自己能看懂**，包括当时踩的坑和排错路径。

## 常用命令

```bash
python3 scripts/build_index.py    # 重建全部索引产物（通常不必，Stop Hook 会自动跑）
python3 scripts/report.py         # 生成周报到 reports/（Stop Hook 不跑这个，需手动或按需）
python3 scripts/report.py --print # 同上，额外把 MD 打到终端
```

`.claude/settings.json` 里注册了**两个** Stop Hook，每轮会话结束时都跑：

- `hooks/rebuild-index.sh` — 重建索引。成功时完全静默，失败时以退出码 2 抛错。
- `hooks/archive-pending.sh` — 检查归档暂存区。`pending_archive.md` 非空就以退出码 2 把内容顶回对话，**只检测不归档**（语义判断只有模型能做）。靠 `.claude/.pending_hook_fired` 标记防循环：同一会话只升级一次，模型清空暂存区时须一并删掉这个标记文件。

`report.py` **不挂在 hook 上**——周报是回顾上周的产物，每轮会话都生成既没意义也会覆盖。需求触发时手动跑。

**若改了笔记但索引没自动更新**，说明 hook 没被加载（配置监听只在会话启动时就存在该文件的目录上生效）。打开一次 `/hooks` 菜单或重启会话即可加载；在此之前只能手工跑脚本。

## 架构

**两个脚本，一条依赖线**：`report.py` 从 `build_index.py` import `collect_notes` / `sort_notes` / `build_backlinks`（用 `sys.path.insert` 定位，因为两者是同级脚本而非包）。所以**改笔记字段结构时 `build_index.py` 是唯一源头**，`report.py` 自动跟随；反过来不成立。

- `scripts/build_index.py` — 扫描 frontmatter，渲染索引页 + 搜索页 + 订阅源 + 关系索引。全部生成物走 `write_if_changed()`，内容没变就不写文件（避免 Stop Hook 每轮刷新 mtime）。
- `scripts/report.py` — 周报。按 `date.today()` 推算**上一个自然周**（周一到周日），渲染 HTML 展示 + MD 留档到 `reports/<ISO周>.*`，同时写 JSON / CSV 导出。`reports/index.html` 始终是最新一周的副本。

没有数据库、没有服务、不联网。

**生成物（不要手工编辑，下次运行会被整个覆盖）**：

| 文件 | 由谁生成 | 内容 |
| --- | --- | --- |
| `INDEX.md` | build_index | 首页：待解决 + 最新 + 分类/标签概览 |
| `CATEGORIES.md` | build_index | 两级分类树 |
| `TAGS.md` | build_index | 标签 → 文章 |
| `TIMELINE.md` | build_index | 按年月倒序 |
| `search.html` | build_index | 自包含全文搜索页（内联 JSON + vanilla JS） |
| `feed.xml` | build_index | Atom 订阅源 |
| `related.json` | build_index | 标签共现算出的相关笔记 |
| `backlinks.json` | build_index | 解析正文 `[x](y.md)` 得到的反向链接 |
| `reports/*.html` `*.md` `*.json` `*.csv` | report | 周报及其导出 |

`report.py` 的写文件**没有**走 `write_if_changed()`，每轮都会重写——它不在 hook 链上，这是有意的。

手写文件：`README.md`、`ABOUT.md`、`TEMPLATE.md`、`CLAUDE.md`，以及各分类目录下的笔记。

脚本靠顶部的 `HANDWRITTEN` / `GENERATED` 两个集合，外加跳过 `scripts/` 目录、`reports/` 目录和点目录，来区分二者。**新增手写文件（如 `CHANGELOG.md`）必须加进 `HANDWRITTEN`**，否则会被当成笔记收进索引。

### 跨文件的不变量

1. **字段名集中在脚本顶部的 `F_*` 常量**。改字段名只动常量，不要在别处写字面量。同一个字段名同时出现在三处，需同步：脚本常量、`TEMPLATE.md`、`README.md` 的 frontmatter 说明。
2. **目录路径 == `category` 值**（两级，如 `tech/linux`）。脚本校验一致性，不符则标 ⚠️ 并把原因打到 stderr，但**仍按 frontmatter 归类**（frontmatter 是唯一事实来源）。
3. **分类是自动发现的**——新建目录不需要改代码，但要同步 `README.md` 的分类表。
4. **必填字段** `title` / `date` / `category` / `status`，缺任意一个标 ⚠️ 并在 stderr 提示。
5. **输出必须幂等**——同一天重复运行，所有生成物逐字节一致。改渲染逻辑后务必验证（见文末）。
6. **改 `GENERATED` 集合时要同步两处**：`build_index.py` 顶部的 `GENERATED`，和本文件的生成物表格。漏了任一处，下一次运行就会把该文件当笔记收进索引（或让本文件失真）。

## frontmatter 解析器的限制

`parse_frontmatter()` 是手写的极简解析器，**不依赖 PyYAML，也不支持完整 YAML**。只认 `key: value` 和 `key: [a, b]` 两种形式（列表拆分见 `as_list`）。因此：

- **不能用块状列表**。把 `tags:` 写成换行加 `- 磁盘`，那些行没有 `:` 会被**静默丢弃**——笔记照常进索引但标签为空，且**不会报 ⚠️**（`tags` 不是必填项，没有兜底检查）。2026-09-23 已实测确认。
- 不支持嵌套映射、多行字符串等其它 YAML 语法。
- `as_list()` 支持引号内含逗号（`["a,b", c]` 正确切成两项），但**不处理转义引号**——标签里别用引号。

渲染侧同理：XML 产物走 `xml_escape()`，搜索页在前端做 HTML 转义。**新增输出通道时记得配对应转义**，标题里出现 `<` `&` 是迟早的事。

改动解析器属于扩大语言子集，要同时更新本节和 `TEMPLATE.md` 的示例。

## 依赖约定

**脚本保持纯标准库，不要引入第三方包。** 尤其不要为了「更规范地解析 YAML」而引入 PyYAML——自研解析器就是这条约束下的产物，它的限制（见上节）是刻意接受的代价，换来的是零依赖、任何有 `python3` 的机器直接能跑。

要扩展解析能力前先想清楚是否值得；多数情况下「把 frontmatter 写简单点」比「让解析器更聪明」更划算。

## 字段名来源（已核实）

`F_*` 常量对齐 VanBlog 导入格式，2026-09-23 对照官方文档核实
（<https://vanblog.mereith.com/features/article.html> 的导入字段映射表）：

- 导入识别：`title` / `date` / `category` / `tags` / `top` / `hide` / `password`
- 别名：`category` 亦可写 `categories`，`hide` 亦可写 `hidden`；**多分类只取第一个**
- **`draft` 不在导入映射表里**（草稿是应用内状态），所以不要把它当成对齐字段加回来
- `status` 是知识库自有的，博客侧没有对应概念，导入时被忽略

注意：官方文档只给了字段名表，**没有给 frontmatter 示例**，所以「`tags` 用行内数组 `[a, b]` 能否被导入」
未经实测。本库用行内数组是因为自研解析器不支持块状列表（见上节）；VanBlog 用标准 YAML 解析，
理论上两种都吃，但真要导入时值得先拿一篇试。

## 记笔记与归档的约定

**归档策略（分情况）**：回答过程中产生的**纯技术知识点**（命令、报错、原理、配置）可以直接写进知识库，不必额外询问；涉及**用户自身情况、工作内容，或不确定是否值得长期留存**的内容，**先问一句**再归档。

**每轮都要重新判断，不要沿用上一轮的判断。** 归档不是「会话首轮做一次」的动作——一次会话里可能连着问五件事，每件都独立判断。判断标准见下面「什么时候必须问」，不要因为「刚才已经归档过了」就跳过。

**判断的落点**（三选一，必须落到某一个）：

1. **直接归档**——纯技术知识点。本轮就写进知识库，不必问。
2. **先问一句**——命中「什么时候必须问」里的任何一条。问过之后再按用户答复归档或不归档。
3. **写进暂存区**——想归档但本轮来不及做完（比如需要先确认分类、或者要先 grep 确认是不是已有笔记），把条目追加到 `.claude/pending_archive.md`，内容按该文件里的格式写。**只留在对话里等于没写**，对话结束内容就没了。

新建笔记放进对应分类目录，按 `YYYY-MM-DD-简短标题.md` 命名，格式照 `TEMPLATE.md`。

**归档前先补旧笔记**：动笔前先 `grep -ri 关键词 .` 搜一遍，或翻 `TAGS.md`。已经有相关笔记就**补充进去并加交叉链接**，不要另开一篇——同一主题裂成两篇各说一半，正好伤在这个库最在意的「下次 30 秒内找到」上。索引页的标签是自动的交叉链接，正文里的手写相对路径链接（如 `../tech/linux/xxx.md`）是补充。

**什么时候必须问**（命中任意一条就停下来问，不要自己判断）：

- 内容涉及**用户自身的环境、配置、账号、网络拓扑**（记下来半年后自己都认不出那是哪台机器）
- 内容涉及**用户的工作内容、项目安排、他人信息**
- 拿不准**是否值得长期留存**（一次性的排查过程、临时 workaround、对某个具体版本的适配）
- 拿不准**该归到哪个分类**（`category` 和目录不一致会被索引标 ⚠️）

**实测标注**：笔记里的命令如果**没有实际跑过**（照抄文档或凭记忆写的），要在文中显式写明「未实测，仅供参考」。这类命令最容易在半年后坑人。不为此新增 frontmatter 字段——保持与 VanBlog 字段对齐的干净。

**不要手工编辑生成物**：见架构章节的生成物表格，下次重建会被整个覆盖。

**提交**：改动完成后**先问用户**，不自动提交、不 `git push`。

## 验证

没有测试框架，改动后手工验证：

```bash
# 1. 跑通
python3 scripts/build_index.py; echo "exit=$?"
python3 scripts/report.py;      echo "exit=$?"

# 2. 幂等（同一天重复跑输出必须逐字节一致）
md5sum INDEX.md CATEGORIES.md TAGS.md TIMELINE.md search.html feed.xml \
       related.json backlinks.json > /tmp/index.md5
python3 scripts/build_index.py && md5sum -c /tmp/index.md5

# 3. 周报幂等
md5sum reports/*.html reports/*.md > /tmp/report.md5
python3 scripts/report.py && md5sum -c /tmp/report.md5

# 4. hook 三态：暂存区空应 exit 0，有内容应 exit 2，标记文件存在应 exit 0
bash .claude/hooks/archive-pending.sh; echo "exit=$?"

# 5. 边界：造临时笔记覆盖「无 frontmatter」「category 与目录不符」「空 tags」「单级 category」，
#    确认都能进索引、该标 ⚠️ 的标上、stderr 有说明，跑完删掉临时文件并重跑
```

**周报的时间敏感性**：`report.py` 内部用 `date.today()` 推算「上周」，没有 `--date` 参数。跨周边界（比如周日深夜调试）重跑会生成新的一周，旧的那份不会自动删——这是留档设计，不是 bug。

`scripts/__pycache__/` 是 `import` 脚本时产生的（直接执行不会），可以删。
