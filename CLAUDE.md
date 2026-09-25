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
python3 scripts/build_index.py    # 手动重建四个索引页（通常不必，Stop Hook 会自动跑）
```

`.claude/hooks/rebuild-index.sh` 是 Stop Hook（配置在 `.claude/settings.json`），每轮会话结束时自动重建索引。它**成功时完全静默、失败时以退出码 2 抛错**，所以正常情况你看不到它。手工跑脚本仍用于验证和排错。

**若改了笔记但索引没自动更新**，说明 hook 没被加载（settings.json 是在某个会话中途创建的，配置监听只在会话启动时就存在该文件的目录上生效）。打开一次 `/hooks` 菜单或重启会话即可加载；在此之前只能手工跑脚本。

## 架构

**唯一的机制**：`scripts/build_index.py` 扫描所有笔记的 frontmatter，渲染出四个页面。没有数据库、没有服务、不联网。

生成物（**不要手工编辑**，下次运行会被整个覆盖）：
`INDEX.md`（首页）、`CATEGORIES.md`、`TAGS.md`、`TIMELINE.md`

手写文件：`README.md`、`ABOUT.md`、`TEMPLATE.md`，以及各分类目录下的笔记。

脚本靠顶部的 `HANDWRITTEN` / `GENERATED` 两个集合，外加跳过 `scripts/` 目录和点目录，来区分二者。**新增手写文件（如 `CHANGELOG.md`）必须加进 `HANDWRITTEN`**，否则会被当成笔记收进索引。

### 跨文件的不变量

1. **字段名集中在脚本顶部的 `F_*` 常量**。改字段名只动常量，不要在别处写字面量。同一个字段名同时出现在三处，需同步：脚本常量、`TEMPLATE.md`、`README.md` 的 frontmatter 说明。
2. **目录路径 == `category` 值**（两级，如 `tech/linux`）。脚本校验一致性，不符则标 ⚠️ 并把原因打到 stderr，但**仍按 frontmatter 归类**（frontmatter 是唯一事实来源）。
3. **分类是自动发现的**——新建目录不需要改代码，但要同步 `README.md` 的分类表。
4. **必填字段** `title` / `date` / `category` / `status`，缺任意一个标 ⚠️ 并在 stderr 提示。
5. **输出必须幂等**——同一天重复运行，四个文件逐字节一致。改渲染逻辑后务必验证（见文末）。

## frontmatter 解析器的限制

`parse_frontmatter()` 是手写的极简解析器，**不依赖 PyYAML，也不支持完整 YAML**。只认 `key: value` 和 `key: [a, b]` 两种形式（列表拆分见 `as_list`）。因此：

- **不能用块状列表**。把 `tags:` 写成换行加 `- 磁盘`，那些行没有 `:` 会被**静默丢弃**——笔记照常进索引但标签为空，且**不会报 ⚠️**（`tags` 不是必填项，没有兜底检查）。2026-09-23 已实测确认。
- 不支持嵌套映射、多行字符串等其它 YAML 语法。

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

新建笔记放进对应分类目录，按 `YYYY-MM-DD-简短标题.md` 命名，格式照 `TEMPLATE.md`。

**归档前先补旧笔记**：动笔前先 `grep -ri 关键词 .` 搜一遍，或翻 `TAGS.md`。已经有相关笔记就**补充进去并加交叉链接**，不要另开一篇——同一主题裂成两篇各说一半，正好伤在这个库最在意的「下次 30 秒内找到」上。索引页的标签是自动的交叉链接，正文里的手写相对路径链接（如 `../tech/linux/xxx.md`）是补充。

**实测标注**：笔记里的命令如果**没有实际跑过**（照抄文档或凭记忆写的），要在文中显式写明「未实测，仅供参考」。这类命令最容易在半年后坑人。不为此新增 frontmatter 字段——保持与 VanBlog 字段对齐的干净。

**不要手工编辑生成物**：`INDEX.md` / `CATEGORIES.md` / `TAGS.md` / `TIMELINE.md` 会在下次重建时被整个覆盖。

**提交**：改动完成后**先问用户**，不自动提交、不 `git push`。

## 验证

没有测试框架，改动后手工验证：

```bash
# 1. 跑通
python3 scripts/build_index.py; echo "exit=$?"

# 2. 幂等（同一天重复跑输出必须逐字节一致）
md5sum INDEX.md CATEGORIES.md TAGS.md TIMELINE.md > /tmp/index.md5
python3 scripts/build_index.py && md5sum -c /tmp/index.md5

# 3. 边界：造临时笔记覆盖「无 frontmatter」「category 与目录不符」「空 tags」「单级 category」，
#    确认都能进索引、该标 ⚠️ 的标上、stderr 有说明，跑完删掉临时文件并重跑
```

`scripts/__pycache__/` 是 `import` 脚本时产生的（直接执行不会），可以删。
