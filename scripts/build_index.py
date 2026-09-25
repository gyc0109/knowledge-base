#!/usr/bin/env python3
"""扫描知识库里的笔记，重新生成四个索引页。

    INDEX.md       首页：待解决 + 最新文章 + 分类/标签概览
    CATEGORIES.md  分类页：两级分类树
    TAGS.md        标签页：标签 -> 文章
    TIMELINE.md    时间线：按年月倒序

用法：
    python3 scripts/build_index.py

只读取每篇笔记开头 `---` 之间的 frontmatter，不解析正文，不依赖第三方库。
"""

from __future__ import annotations

import re
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent

# ---------------------------------------------------------------- 字段名
# 与 VanBlog 的导入格式对齐，这样以后要把内容发成博客时不用重排字段。
# 已对照官方文档核实（2026-09-23，https://vanblog.mereith.com/features/article.html）：
#   导入时识别的键：title / date / category / tags / top / hide / password
#   别名：category 亦可写 categories，hide 亦可写 hidden；多分类只取第一个
#   不在导入映射表里的：draft（草稿是应用内状态，不从 frontmatter 导入）
F_TITLE = "title"
F_DATE = "date"
F_CATEGORY = "category"
F_TAGS = "tags"
F_TOP = "top"
F_HIDE = "hide"
F_PASSWORD = "password"

# 知识库自有，博客侧没有对应概念（导入时会被忽略）
F_STATUS = "status"

REQUIRED = (F_TITLE, F_DATE, F_CATEGORY, F_STATUS)

# 手写的文件，不参与索引
HANDWRITTEN = {"README.md", "TEMPLATE.md", "ABOUT.md", "CLAUDE.md"}
# 本脚本的生成物，不当作笔记
GENERATED = {"INDEX.md", "CATEGORIES.md", "TAGS.md", "TIMELINE.md"}

# 首页「最新文章」列几篇
LATEST_COUNT = 10

FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.DOTALL)


# ---------------------------------------------------------------- 解析
def parse_frontmatter(text: str) -> dict[str, str]:
    """极简 YAML 解析：只认 `key: value`，值原样保留（含 [] 和逗号）。"""
    match = FRONTMATTER_RE.match(text)
    if not match:
        return {}

    fields: dict[str, str] = {}
    for line in match.group(1).splitlines():
        line = line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip().strip('"').strip("'")
    return fields


def as_list(value: str) -> list[str]:
    """`[a, b]` / `a, b` / `a` -> ['a', 'b'] / ['a'] / []"""
    if not value:
        return []
    value = value.strip()
    if value.startswith("[") and value.endswith("]"):
        value = value[1:-1]
    return [part.strip() for part in value.split(",") if part.strip()]


def collect_notes() -> list[dict]:
    notes = []
    for path in sorted(ROOT.rglob("*.md")):
        rel = path.relative_to(ROOT)
        if path.name in HANDWRITTEN or path.name in GENERATED:
            continue
        if SCRIPTS_DIR in path.parents:
            continue
        if any(part.startswith(".") for part in rel.parts):
            continue

        meta = parse_frontmatter(path.read_text(encoding="utf-8"))
        rel_dir = rel.parent.as_posix()
        rel_dir = "" if rel_dir == "." else rel_dir
        category = meta.get(F_CATEGORY, "")

        notes.append(
            {
                "title": meta.get(F_TITLE) or path.stem,
                "date": meta.get(F_DATE, ""),
                "category": category,
                "tags": as_list(meta.get(F_TAGS, "")),
                "status": meta.get(F_STATUS, ""),
                "path": rel.as_posix(),
                "dir": rel_dir,
                "missing": [f for f in REQUIRED if not meta.get(f)],
                # category 与所在目录不一致：同一件事写在了两个地方，会漂移
                "mismatch": bool(rel_dir) and bool(category) and rel_dir != category,
            }
        )
    return notes


def sort_notes(notes: list[dict]) -> list[dict]:
    """日期倒序（新的在前），无日期的沉底；同日期按标题升序。"""
    ordered = sorted(notes, key=lambda n: n["title"])
    ordered.sort(key=lambda n: n["date"], reverse=True)
    return ordered


def group_key(category: str) -> str:
    """取一级分类。`tech/linux` -> `tech`；`misc` -> `misc`。"""
    return category.split("/")[0] if category else "(未分类)"


def warn(note: dict) -> str:
    """标题后面的告警标记。"""
    if note["missing"] or note["mismatch"]:
        return " ⚠️"
    return ""


# ---------------------------------------------------------------- 渲染
def header(title: str, notes: list[dict], extra: str = "") -> list[str]:
    return [
        f"# {title}",
        "",
        f"> 由 `python3 scripts/build_index.py` 自动生成，最后更新 {date.today().isoformat()}，"
        f"共 {len(notes)} 篇。**不要手工编辑本文件。**",
        "",
    ] + ([extra] if extra else [])


def render_home(notes: list[dict]) -> str:
    unresolved = [n for n in notes if n["status"] != "resolved"]
    lines = header("首页", notes)

    lines += [f"## 待解决：{len(unresolved)} 篇", ""]
    if unresolved:
        lines += ["_没搞清楚的都挂在这，相当于一份自动维护的待办。_", ""]
        for note in sort_notes(unresolved):
            lines.append(f"- [{note['title']}]({note['path']}) — `{note['category'] or '—'}`")
    else:
        lines.append("_全部有结论了。_")
    lines.append("")

    lines += ["## 最新", ""]
    latest = sort_notes([n for n in notes if n["date"]])[:LATEST_COUNT]
    if latest:
        for note in latest:
            tags = f" · {' '.join('`' + t + '`' for t in note['tags'])}" if note["tags"] else ""
            lines.append(
                f"- **{note['date']}** [{note['title']}]({note['path']}){warn(note)}"
                f" — `{note['category'] or '—'}`{tags}"
            )
    else:
        lines.append("_还没有带日期的笔记。_")
    lines.append("")

    lines += ["## 分类", ""]
    groups: dict[str, list[dict]] = defaultdict(list)
    for note in notes:
        groups[group_key(note["category"])].append(note)
    if groups:
        lines += ["| 大类 | 篇数 | 子类 |", "| --- | --- | --- |"]
        for name in sorted(groups, key=lambda g: (-len(groups[g]), g)):
            subs = Counter(n["category"] or "(未分类)" for n in groups[name])
            if len(subs) == 1 and next(iter(subs)) == name:
                sub_text = "—（单级）"
            else:
                sub_text = "、".join(f"{s} ({c})" for s, c in sorted(subs.items()))
            lines.append(f"| **{name}** | {len(groups[name])} | {sub_text} |")
    else:
        lines.append("_还没有笔记。_")
    lines.append("")

    lines += ["## 标签", ""]
    tag_counts = Counter(t for n in notes for t in n["tags"])
    if tag_counts:
        lines.append(
            " ".join(f"`{t}`({c})" for t, c in sorted(tag_counts.items(), key=lambda kv: (-kv[1], kv[0])))
        )
    else:
        lines.append("_还没有标签。_")
    lines.append("")

    return "\n".join(lines)


def render_categories(notes: list[dict]) -> str:
    lines = header("分类", notes)
    groups: dict[str, list[dict]] = defaultdict(list)
    for note in notes:
        groups[group_key(note["category"])].append(note)

    if not groups:
        lines += ["_还没有笔记。从 `cp TEMPLATE.md tech/linux/2026-09-23-标题.md` 开始。_", ""]
        return "\n".join(lines)

    for name in sorted(groups, key=lambda g: (-len(groups[g]), g)):
        group = groups[name]
        lines += [f"## {name} ({len(group)})", ""]

        subs: dict[str, list[dict]] = defaultdict(list)
        for note in group:
            subs[note["category"] or "(未分类)"].append(note)

        # 单级分类（category 就是大类名）不再套一层多余的子标题
        flat = len(subs) == 1 and next(iter(subs)) == name

        for sub in sorted(subs, key=lambda s: (-len(subs[s]), s)):
            if not flat:
                lines += [f"### {sub} ({len(subs[sub])})", ""]
            lines += ["| 日期 | 标题 | 状态 | 标签 |", "| --- | --- | --- | --- |"]
            for note in sort_notes(subs[sub]):
                lines.append(
                    f"| {note['date'] or '—'} | [{note['title']}]({note['path']}){warn(note)} "
                    f"| {note['status'] or '—'} | {' '.join(note['tags']) or '—'} |"
                )
            lines.append("")

    return "\n".join(lines)


def render_tags(notes: list[dict]) -> str:
    lines = header("标签", notes)
    by_tag: dict[str, list[dict]] = defaultdict(list)
    for note in notes:
        for tag in note["tags"]:
            by_tag[tag].append(note)

    if not by_tag:
        lines += ["_还没有标签。_", ""]
        return "\n".join(lines)

    for tag in sorted(by_tag, key=lambda t: (-len(by_tag[t]), t)):
        tagged = by_tag[tag]
        lines += [f"## {tag} ({len(tagged)})", ""]
        for note in sort_notes(tagged):
            lines.append(
                f"- **{note['date'] or '—'}** [{note['title']}]({note['path']}){warn(note)}"
                f" — `{note['category'] or '—'}`"
            )
        lines.append("")

    return "\n".join(lines)


def render_timeline(notes: list[dict]) -> str:
    lines = header("时间线", notes)
    dated = [n for n in notes if n["date"]]
    if not dated:
        lines += ["_还没有带日期的笔记。_", ""]
        return "\n".join(lines)

    by_month: dict[str, list[dict]] = defaultdict(list)
    for note in dated:
        by_month[note["date"][:7]].append(note)

    for month in sorted(by_month, reverse=True):
        lines += [f"## {month} ({len(by_month[month])})", ""]
        for note in sort_notes(by_month[month]):
            day = note["date"][8:10] or note["date"]
            lines.append(
                f"- **{day}日** [{note['title']}]({note['path']}){warn(note)}"
                f" — `{note['category'] or '—'}` · {note['status'] or '—'}"
            )
        lines.append("")

    return "\n".join(lines)


# ---------------------------------------------------------------- 主流程
PAGES = {
    "INDEX.md": render_home,
    "CATEGORIES.md": render_categories,
    "TAGS.md": render_tags,
    "TIMELINE.md": render_timeline,
}


def write_if_changed(path: Path, content: str) -> bool:
    """内容没变就不写。避免无谓刷新 mtime——Stop Hook 每轮都会跑本脚本。"""
    if path.exists() and path.read_text(encoding="utf-8") == content:
        return False
    path.write_text(content, encoding="utf-8")
    return True


def main() -> int:
    notes = collect_notes()
    changed = [name for name, render in PAGES.items() if write_if_changed(ROOT / name, render(notes))]
    if changed:
        print(f"已更新 {'、'.join(changed)}（{len(notes)} 篇笔记）")
    else:
        print(f"索引无变化（{len(notes)} 篇笔记）")

    flagged = [n for n in notes if n["missing"] or n["mismatch"]]
    if flagged:
        print("以下笔记有问题（索引中已标 ⚠️）：", file=sys.stderr)
        for note in flagged:
            reasons = []
            if note["missing"]:
                reasons.append("缺少 " + "、".join(note["missing"]))
            if note["mismatch"]:
                reasons.append(f"category `{note['category']}` 与目录 `{note['dir']}/` 不符")
            print(f"  - {note['path']}：{'；'.join(reasons)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
