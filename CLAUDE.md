# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 这个仓库是什么

个人技术知识库，**不是软件项目**。内容是 Markdown 笔记（日常技术问题 + 查证结论），组织形态对齐技术博客（分类 / 标签 / 时间线），frontmatter 字段名对齐 VanBlog 以便日后直接导入发布。

没有构建、依赖安装和测试框架，全部逻辑就是 `scripts/build_index.py` 一个纯标准库脚本。不是 git 仓库。

## 常用命令

```bash
python3 scripts/build_index.py    # 增删改任何笔记后都要跑，重建四个索引页
```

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

## 待办：字段名尚未核实

`F_*` 常量（`category` / `tags` / `top` / `hide` / `password` / `draft`）是照 VanBlog 的导入格式写的，但**尚未查证官方文档**。若发现拼写不同（如 `categories` / `hidden`），改脚本常量 + `TEMPLATE.md` + `README.md` 三处即可，其余逻辑不受影响。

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
