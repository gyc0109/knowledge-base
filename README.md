# 知识库

存放日常提出的问题，以及查证后的结论。目标不是"记笔记"，而是**下次遇到同样的问题能 30 秒内找到答案**。

组织形态对齐技术博客：首页 / 分类 / 标签 / 时间线四个导航页 + 「一篇文章一个分类、多个标签」。
frontmatter 的字段名也对齐了 [VanBlog](https://github.com/Mereithhh/vanblog) 的导入格式，
以后想把内容发成博客，直接导入即可，不用重排字段。

## 导航

| 页面 | 内容 |
| --- | --- |
| [INDEX.md](INDEX.md) | 首页：待解决 + 最新文章 + 分类/标签概览 |
| [CATEGORIES.md](CATEGORIES.md) | 分类页：分类树（默认两级，专项目录可再深一层） |
| [TAGS.md](TAGS.md) | 标签页：标签 → 文章 |
| [TIMELINE.md](TIMELINE.md) | 时间线：按年月倒序 |
| [ABOUT.md](ABOUT.md) | 关于：这个库为什么这么组织 |

四个索引页**都是自动生成的**，不要手工编辑：

```bash
python3 scripts/build_index.py
```

## 目录结构

```
knowledge-base/
├── README.md / ABOUT.md / TEMPLATE.md   手写
├── SPEC.md                              这套库的规范（换机器重建照它做）
├── INDEX.md / CATEGORIES.md / TAGS.md / TIMELINE.md   自动生成
├── scripts/build_index.py               生成脚本
├── tech/                                大类
│   ├── linux/  python/  java/  frontend/
│   ├── database/  network/  ai/
│   └── proxy/clash/  proxy/sing-box/    代理专项：笔记 + 实验区 + 源码副本
├── ops/
│   └── deploy/  tools/
└── misc/                                归不了类的
```

分类默认两级，目录路径就是分类名。`category` 字段写成完整路径（`tech/linux`）——脚本会校验
它和文件所在目录是否一致，不一致标 ⚠️。

某个方向内容多到需要自带示例代码、抓包记录、草稿时，允许在大类下再分一层建**专项目录**。
典型是代理工具：`tech/proxy/` 做总目录，下面按工具分 `clash/`、`sing-box/`，笔记的
`category` 写全路径（`tech/proxy/clash`），索引里按 `proxy/clash` 显示。往下分层的前提是
**中间那层有清晰的归类意义**（这里是「代理工具」），普通笔记仍然只用两级——层次一多，
分类树就失去了导航作用。

## 怎么记一条问题

1. **先翻旧笔记**：`grep -ri 关键词 .`，或翻 [TAGS.md](TAGS.md)。命中已有笔记就把内容补进去
   （加 `##` / `###` 小节），只有主题确实不同才新开一篇。

2. 确实要新开，复制模板到对应分类目录，文件命名 `YYYY-MM-DD-简短标题.md`（日期前缀保证同目录内按时间排序）：

   ```bash
   cd /root/Labs/knowledge-base
   cp TEMPLATE.md tech/linux/2026-09-23-磁盘满了怎么排查.md
   ```

3. **先写「问题」和「结论」**——这两块是重点。详细分析可以后补，甚至可以留空。

4. 重建索引：`python3 scripts/build_index.py`

5. 分类不够用时直接 `mkdir`（如 `tech/rust`），并在下面的大类表里补一行。

## 大类

| 大类 | 放什么 | 现有子类 |
| --- | --- | --- |
| `tech/` | 技术本身：语言、系统、数据 | linux、python、java、frontend、database、network、ai、proxy（下分 clash、sing-box） |
| `ops/` | 部署运维与工具链 | deploy、tools |
| `misc/` | 暂时归不了类的 | —（单级） |

## frontmatter

```yaml
---
title: 磁盘满了怎么排查
date: 2026-09-23
category: tech/linux        # 单值，层级用 / 分隔
tags: [磁盘, 排查]           # 多值
status: open                # 知识库自有：open 未解决 / resolved 有结论
---
```

可选字段（平时不写，需要时再加）：`top` 置顶、`hide` 隐藏、`password` 加密。

字段名已对照 [VanBlog 官方文档](https://vanblog.mereith.com/features/article.html) 核实（2026-09-23）：导入时识别
`title` / `date` / `category` / `tags` / `top` / `hide` / `password`，其中 `category` 亦可写 `categories`、
`hide` 亦可写 `hidden`（多分类只取第一个）。`draft` 不在导入映射表里——草稿是应用内状态，不从 frontmatter 导入。

约定：

- **必填** `title`、`date`、`category`、`status`，缺了会在索引里标 ⚠️。
- `status` 是知识库自有的——博客侧没有对应概念，表示"还没搞清楚"，挂在首页待解决区当待办用。
  允许长期挂 `open`，那正是它的意义。
- `tags` 自由填，用来串起跨分类的相关笔记。
- **同一主题写进同一篇**，用 `##` / `###` 小节拆开各个侧面。只有主题确实不同才新开一篇——
  既不要把无关问题塞进同一篇，也不要把同一主题拆成好几篇（同一大类 ≠ 同一主题）。
- `title` 和各级小节标题都要能概括住对应内容：`INDEX.md` / `TAGS.md` / `search.html` 里
  露出来的就是它们，读者全靠标题判断这篇有没有自己要的东西。
