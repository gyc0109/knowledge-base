---
title: DeepSeek Harness 的指令文件是什么——兼容 CLAUDE.md 与 AGENTS.md、项目根到 cwd 的加载顺序、.local.md 覆盖层、用户全局目录、去重与字节预算
date: 2026-12-17
category: tech/ai
tags: [DeepSeek, Harness, AGENTS.md, CLAUDE.md, Agent指令文件, 上下文工程]
status: resolved
---

## 问题

Claude Code 用 `CLAUDE.md` 放项目约定。DeepSeek Harness（DSH）有没有对应的机制？给 Claude Code 写的 `CLAUDE.md` 能不能直接给它用？

## 结论

**有，而且 DSH 默认同时认 `AGENTS.md` 和 `CLAUDE.md`**——`CLAUDE.md` 不用改名就能被加载。

DSH 的指令加载器是 `@deepseek-ai/dsh-agent-instructions`，默认候选文件名：

| 层级 | 文件 | 说明 |
| --- | --- | --- |
| 项目基础文件 | `AGENTS.md`、`CLAUDE.md` | 同一目录里两个都读，`AGENTS.md` 在前 |
| 项目本地覆盖层 | `AGENTS.local.md`、`CLAUDE.local.md` | 基础文件之后加载，用于个人本地覆盖 |
| 用户全局 | `$DSH_HOME/AGENTS.md`（默认 `~/.dsh/AGENTS.md`）、`$DSH_AGENTS_HOME/AGENTS.md`（默认 `~/.agents/AGENTS.md`） | 先于项目指令链加载，对所有项目生效 |

它和 Claude Code 不是 100% 等价：`CLAUDE.md` 认，但 **`.claude/rules/`、`@path` import、小写文件名不认**；用户全局文件也不读 `~/.claude/CLAUDE.md`，要放到 `~/.dsh/AGENTS.md` 或 `~/.agents/AGENTS.md`。

## 详细分析

### 一、加载顺序：项目根到 cwd，从宽泛到具体

```mermaid
flowchart TD
  A["启动/首次请求"] --> B["用户全局链（先加载）"]
  B --> B1["$DSH_HOME/AGENTS.md<br/>默认 ~/.dsh/AGENTS.md"]
  B1 --> B2["$DSH_AGENTS_HOME/AGENTS.md<br/>默认 ~/.agents/AGENTS.md"]
  B2 --> C["项目根 = 向上找最近的 .git"]
  C --> D["项目链：项目根 → 会话 cwd<br/>每一级目录收集候选文件"]
  D --> D1["每级目录内顺序：<br/>AGENTS.md → CLAUDE.md → AGENTS.local.md → CLAUDE.local.md"]
  D1 --> E{"同一候选组内 trim 后<br/>内容完全相同？"}
  E -- 是 --> E1["只渲染一次（去重）"]
  E -- 否 --> E2["全部渲染，更具体的优先"]
```

规则拆开看：

- **项目根怎么定**：从会话 cwd 向上找第一个含 `.git`（`projectRootMarkers` 默认 `['.git']`）的目录；找不到就以 cwd 为根。
- **哪些目录参与**：从项目根到会话 cwd 的每一级目录都收集，顺序从宽泛到具体。
- **覆盖关系**：模板里写的是 *More specific instructions take precedence over broader ones*——子目录的指令优先于父目录，项目指令优先于用户全局。但它不覆盖 system、developer 或用户当前直接下达的指令。
- **嵌套文件的延迟发现**：只有第一方文件系统工具（`read` / `write` / `edit`）到达更深目录后，下一次请求才会把新适用的指令文件加进上下文；`bash` 里 `cd` 不算（官方 README 的已知限制）。

### 二、去重：复制一份 CLAUDE.md 不会双倍占上下文

同一候选组内，**去除首尾空白后内容完全一致**的文件只渲染一次。所以：

- `AGENTS.md` 和 `CLAUDE.md` 内容相同 → 只加载一份；
- `~/.dsh/AGENTS.md` 和 `~/.agents/AGENTS.md` 内容相同 → 折叠在 harness home 文件之后；
- 内容不一样的独立副本 → 两份都完整加载。

注意它是**内容比较**，不是按文件名。把 `CLAUDE.md` 复制成 `AGENTS.md` 省不了 token；两个文件写了不同内容反而会叠加。

### 三、字节预算：每条链独立一份

| 配置 | 默认值 | 含义 |
| --- | --- | --- |
| `maxBytes` | 必填；`dsh-base` 配 65536，`deepseek-acp` 覆盖为 40000 | 每条链（用户全局链、项目链）各自的上限，两条都有时单条消息最多两倍 |
| `maxSourceBytes` | 1048576 | 渲染前单个源文件的上限 |
| `projectRootMarkers` | `['.git']` | 标记项目根的目录名列表 |
| `instructionFileCandidates` | `['AGENTS.md', 'CLAUDE.md']` | 每个项目目录的基础候选 |
| `localInstructionFileCandidates` | `['AGENTS.local.md', 'CLAUDE.local.md']` | 基础文件之后加载的本地覆盖层 |

超预算时的取舍顺序：**先丢整份较宽泛的文件，再截断最具体的那个文件**，最后退化成只有预算通知。超预算被省略的文件不会定期重试，只有基线重建后才可能重新可见。项目链和用户全局链的预算**互不借用**。

### 四、和 Claude Code 的差异清单

| 项目 | Claude Code | DeepSeek Harness |
| --- | --- | --- |
| 项目指令文件 | `CLAUDE.md` | `AGENTS.md` + `CLAUDE.md` 都读 |
| 本地覆盖层 | `CLAUDE.local.md` | `AGENTS.local.md` + `CLAUDE.local.md` |
| 用户全局 | `~/.claude/CLAUDE.md` | `~/.dsh/AGENTS.md`、`~/.agents/AGENTS.md` |
| 规则目录 `.claude/rules/` | 支持 | **不解析** |
| `@path` 导入 | 支持 | **不解析** |
| 子目录嵌套文件 | 读取 | 读取，但只在 read/write/edit 到达后触发 |
| 配置/技能目录 | `.claude/`、`.claude/skills/` | `.dsh/skills/`、`.agents/skills/`、`$DSH_HOME/skills/`、`$DSH_AGENTS_HOME/skills/` |

### 五、迁移时的实用建议

1. **项目级**：已有的 `CLAUDE.md` 直接放着即可，DSH 会加载。想同时兼容其他工具（Codex、Cursor、OpenCode 等普遍认 `AGENTS.md`），可以保留内容在 `AGENTS.md`，`CLAUDE.md` 留空或做成同上内容（内容一致会去重，不额外占 token）。
2. **用户全局**：把 `~/.claude/CLAUDE.md` 里的通用约定复制到 `~/.dsh/AGENTS.md` 或 `~/.agents/AGENTS.md`；后者是和别的 agent 工具共用的目录，注意里面已有的内容也会被 DSH 读进上下文。
3. **用 `@path` 或 `.claude/rules/` 拆分的文件**：DSH 不会解析导入，需要把实际要生效的内容直接写进 `AGENTS.md`/`CLAUDE.md` 或对应的 `.local.md`。
4. **预算敏感时**：明确 `deepseek-acp` 下每条链是 40000 字节，`dsh-base` 默认是 65536；超长时更具体的文件优先保留。

### 六、验证过的事实

- `@deepseek-ai/dsh-agent-instructions` 的 `src/config.ts` 定义了默认候选：
  `DEFAULT_INSTRUCTION_FILE_CANDIDATES = ['AGENTS.md', 'CLAUDE.md']`，
  `DEFAULT_LOCAL_INSTRUCTION_FILE_CANDIDATES = ['AGENTS.local.md', 'CLAUDE.local.md']`，
  `DEFAULT_PROJECT_ROOT_MARKERS = ['.git']`。
- 该包 README 明确写着：项目根到 cwd 每一级目录的 `AGENTS.md`、`CLAUDE.md` 及 `.local.md` 覆盖层进上下文；两份用户级文件各有一条链。
- `deepseek-acp` 的 `src/launcher/boot.ts` 里 `INSTRUCTIONS_MAX_BYTES = 40_000`，注释说明按链算。

## 参考资料

- 本仓库 `CLAUDE.md` 的 Harness 工程背景：[驾驭工程（Harness Engineering）是什么](2026-11-19-驾驭工程是什么-Harness-Engineering模型外面那层环境与反馈回路.md)
- `@deepseek-ai/dsh-agent-instructions` 的 `README.zh.md`（安装目录：`/usr/lib/node_modules/deepseek-acp/node_modules/@deepseek-ai/dsh-agent-instructions/`）
- `deepseek-acp` 的 `README.zh-CN.md`（安装目录：`/usr/lib/node_modules/deepseek-acp/`）
- [AGENTS.md 约定](https://agents.md/)

## 一句话总结

DSH 不是另起一套指令文件名，而是把 `CLAUDE.md` 和 `AGENTS.md` 都收进同一条从用户全局到子目录的指令链里，靠内容去重和字节预算控制上下文成本——从 Claude Code 迁过来，项目级 `CLAUDE.md` 基本零改动，需要补的是用户全局文件和那些它不解析的 `.claude/rules/`、`@path` 导入。
