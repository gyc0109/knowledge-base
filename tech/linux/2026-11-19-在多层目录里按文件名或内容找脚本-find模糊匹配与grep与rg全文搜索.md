---
title: 在多层目录里按文件名或内容找脚本：find 通配匹配、fzf 模糊筛选、grep 与 ripgrep 全文搜索及 Windows 对应命令
date: 2026-11-19
category: tech/linux
tags: [find, grep, ripgrep, fd, fzf, locate, 文件搜索, 全文搜索, PowerShell, 脚本]
status: resolved
---

## 问题

一个工作目录下按项目分了几十层子目录，里面是各种语言的脚本和代码。两种找法：

- **记得文件名的某个片段**，但记不全（比如只记得叫 `deploy` 什么、或者 `sync` 开头），
  想列出所有可能的文件。
- **完全忘了文件名**，只记得文件里出现过某个函数名、变量名、命令或一句注释，
  想反过来定位是哪个脚本。

另外目录里混着 `node_modules`、`.git`、`venv`、构建产物，全量搜索又慢又吵。
需要一套「先缩小范围、再按名字/内容定位」的固定套路。

## 结论

**按文件名（片段即可）：**

```bash
find . -type f -iname '*关键词*'      # 通配符 + 忽略大小写
```

**按文件内容：**

```bash
grep -rn -F '关键词' .                # -r 递归，-n 行号，-F 按纯文本匹配
```

**有 `ripgrep` 就用 `rg`，同样两件事更快、默认还会跳过 `.gitignore` 里的目录：**

```bash
rg --files | rg 关键词                # 按名字
rg -n -F '关键词'                     # 按内容
```

按场景选：

| 你想干的 | 命令 |
|---|---|
| 名字记得一段，列出所有候选 | `find . -type f -iname '*片段*'` |
| 名字只记得大概，想边打字边模糊筛 | `fd \| fzf` 或 `find . -type f \| fzf` |
| 知道内容，要文件名和行号 | `grep -rn -F '内容' .` / `rg -n -F '内容'` |
| 知道内容，只要文件名列表 | `grep -rl -F '内容' .` / `rg -l -F '内容'` |
| 只搜脚本，不搜日志/数据 | 加 `--include='*.py'` 或 `rg -g '*.py'` |
| 文件多、目录大、要快 | `rg`（多线程 + 默认忽略噪音目录） |
| 路径索引已建好，只查文件名 | `locate -i -b 片段` |
| Windows 原生 | `Get-ChildItem -Recurse` + `Select-String` |

**一句话记法：找名字用 `find`（或 `fd`），找内容用 `grep`（或 `rg`）；
`-i` 忽略大小写，`-F` 关掉正则，`-l` 只要文件名。**

## 详细分析

### 一、按文件名找：`find` 的匹配规则和目录剪枝

`find` 的基本形状是「在哪个目录下 → 什么条件 → 做什么动作」：

```bash
find 起点 [条件...] [动作]
```

不写动作时默认 `-print`，也就是打印路径。最常用的条件：

| 条件 | 作用 |
|---|---|
| `-name '模式'` | 文件名匹配（**区分大小写**，模式要加引号防止 shell 先展开） |
| `-iname '模式'` | 同上，**忽略大小写** |
| `-type f` | 只要普通文件（排除目录、软链、设备） |
| `-type d` | 只要目录 |
| `-maxdepth N` | 最多向下 N 层 |
| `-path '模式'` | 匹配**完整路径**，不只是文件名 |
| `-size +100M` | 大于 100 MB |
| `-mtime -1` | 最近 24 小时内修改过 |

#### 1.1 只记得片段：`*` 就是「任意字符」

```bash
find . -type f -iname '*deploy*'
```

```
./projA/src/deploy-all.sh
./projA/src/deploy_test.go
./projB/.hidden-deploy.sh
```

- `*deploy*` 表示名字里**任意位置**出现 deploy，前后都可以有别的字符。
- `deploy*` 只匹配「以 deploy 开头」，`*deploy` 只匹配「以 deploy 结尾」。
- **引号不能省**：不写引号时 shell 会先把 `*deploy*` 展开成当前目录的匹配项，
  再传给 `find`，结果完全不对。

#### 1.2 多个候选模式

`-o` 是 OR，但**必须用 `\( \)` 把 OR 组包起来**，否则 `-o` 会把后面的条件和动作一起吞掉：

```bash
find . -type f \( -iname '*deploy*' -o -iname '*release*' -o -iname '*publish*' \) -print
```

⚠️ 这里显式写了 `-print`。**一旦表达式里出现动作类参数，默认打印就被取消**，
不写 `-print` 会一条结果都没有。

#### 1.3 剪掉噪音目录：`-prune`

`find` 不会自动跳过 `node_modules`、`.git`、`venv`，要手动剪：

```bash
find . \( -name node_modules -o -name .git -o -name venv -o -name .venv \) -prune \
       -o -type f -iname '*deploy*' -print
```

读法：命中目录名就 `-prune`（不再往下走）；否则（`-o`）进入后半段做文件匹配。
可以把 `-prune` 理解成「这个目录到此为止，别递归」。

如果真的只想搜一层或两层，用 `-maxdepth` 更简单：

```bash
find . -maxdepth 2 -type f -iname '*deploy*'
```

#### 1.4 文件名里有空格、换行、横杠

- 文件名以横杠开头时，`-name '-*'` 是安全的（`find` 的模式不会当成选项），
  但后续 `rm` 要加 `--`，见文末的相关笔记。
- 把结果交给 `xargs` 时用 NUL 分隔，避免空格把路径拆断：

```bash
find . -type f -iname '*deploy*' -print0 | xargs -0 ls -l
```

GNU 的 `-print0` / `xargs -0` 在 macOS/BSD 上也有；但 `find -printf` 只有 GNU 有，
macOS 上不要用。

### 二、名字只记得个大概：`fzf`、`fd`、`locate` 三种模糊方式

`find -iname` 要求你能写出一段**确定的子串**。如果只记得「好像有 sync 和 deploy 两个词」
就写不出来，这时候换工具。

#### 2.1 `fzf`：交互式模糊筛选

`fzf` 把「文件列表」当输入，边输入边用模糊匹配过滤：

```bash
find . -type f | fzf
# 或
fd | fzf
```

输入 `syde` 就能匹配到 `sync_deploy.sh`——**fzf 的匹配是子序列式的**：
只要字符按顺序出现即可，不要求连续。这正好对付「记不全、顺序大概对」的场景。

常用增强：

```bash
fd | fzf --height 40% --preview 'head -40 {}'
```

回车后 fzf 输出选中的路径，可以继续接命令：

```bash
vim "$(fd | fzf)"
rg -l -F 'old_api' | fzf | xargs -r vim
```

如果 shell 里装了 fzf 的键绑定，`Ctrl-T` 可以直接在当前命令行插入模糊选中的路径，
不用手打上面的管道。

#### 2.2 `fd`：比 `find` 快的文件名搜索

```bash
fd deploy                 # 文件名包含 deploy（子串，默认智能大小写）
fd -e sh deploy           # 只看 .sh
fd -t f deploy            # 只看普通文件
fd -t d src               # 只看目录
```

`fd` 的默认行为和 `find` 有几个实质差异：

| 行为 | `find` | `fd` |
|---|---|---|
| 隐藏文件 | 会搜 | **默认跳过** |
| `.gitignore` 里的文件 | 会搜 | **默认跳过** |
| 大小写 | `-name` 区分 | 默认智能大小写（全小写即忽略大小写） |
| 模式 | 通配符 | 正则（`deploy` 这种普通词等价于子串） |
| 速度 | 一般 | 快（并行遍历） |

⚠️ **Debian/Ubuntu 上包名是 `fd-find`，安装后的命令叫 `fdfind`**，
不是 `fd`。要么用 `fdfind`，要么自己建个 `fd` 的软链/别名。

⚠️ **被忽略的文件用 `-I`（忽略 ignore 规则）和 `-H`（包含隐藏文件）找回来**：

```bash
fd -I deploy              # 连 .gitignore 里的也搜
fd -H deploy              # 连 . 开头的也搜
fd -u deploy              # = --no-ignore --hidden，两个都放开
```

#### 2.3 `locate`：查预先建好的路径索引

`locate` 不遍历目录，而是查一个数据库，所以**瞬间返回**，适合「全盘范围、只记得名字」：

```bash
locate -i -b deploy          # -i 忽略大小写，-b 只匹配文件名部分
sudo updatedb                # 手动更新索引
```

代价：

- **索引是过期的**。刚创建或刚改名的文件，`updatedb` 没跑之前 `locate` 找不到。
- 只搜**路径**，不搜内容。
- 数据库通常只索引一部分目录（取决于配置），网络盘、临时目录可能不在内。

Debian 上包名是 `plocate`（`sudo apt install plocate`），装完自带定时 `updatedb`。
macOS 没有 `locate` 的默认索引，用 Spotlight 的 `mdfind -name 关键词` 等价。

#### 2.4 shell 自带的 `**` 与 `tree`

zsh 默认开启递归通配，bash 要 `shopt -s globstar`：

```bash
ls **/*deploy*               # 只适合候选很少的情况
```

目录结构想先看一眼再找：

```bash
tree -P '*deploy*' -f --prune
```

`tree` 的 `-P` 支持通配，`--prune` 把不匹配的目录整枝剪掉。

### 三、按内容找：`grep` 的六个开关就够用

最小可用：

```bash
grep -rn -F '关键词' .
```

- `-r`：递归子目录；
- `-n`：输出行号；
- `-F`：把模式当**纯文本**，不解释 `.` `*` `[` `\` 这些正则元字符。

如果关键词里有 `.`（比如 `app.config`）或 `()`（比如 `foo()`），**不加 `-F` 会匹配到
一堆不该匹配的东西**，或者直接报正则错误。

#### 3.1 常用参数

| 参数 | 作用 |
|---|---|
| `-r` / `-R` | 递归；`-r` 只跟随命令行上明确给出的软链，`-R` 跟随所有软链 |
| `-n` | 显示行号 |
| `-i` | 忽略大小写 |
| `-l` | **只输出匹配的文件名**，不输出行 |
| `-L` | 反过来，输出**没有**匹配的文件名 |
| `-w` | 全词匹配（`foo` 不会命中 `foobar`） |
| `-F` | 纯文本匹配，关闭正则 |
| `-C 3` | 输出匹配行前后各 3 行上下文 |
| `-A 5` / `-B 2` | 只输出后 5 行 / 前 2 行 |
| `-I` | 跳过二进制文件 |
| `-m 1` | 每个文件最多报 1 条匹配就停 |
| `-e 模式` | 多个模式 OR（`-e foo -e bar`） |

#### 3.2 缩小范围：按扩展名和目录过滤

```bash
# 只搜 Python 和 shell
grep -rn -F 'deploy' . --include='*.py' --include='*.sh'

# 排除噪音目录（花括号展开需要 bash/zsh）
grep -rn -F 'deploy' . \
  --exclude-dir={.git,node_modules,.venv,venv,dist,build,__pycache__}

# 排除压缩/生成的文件
grep -rn -F 'deploy' . --exclude='*.min.js' --exclude='*.map'
```

⚠️ **`--include` 和 `--exclude` 只在递归模式（`-r`/`-R`）下生效**，
单独用 `grep 模式 文件列表` 时不生效。

#### 3.3 只要文件名：`-l` 是定位脚本的关键

```bash
grep -rl -F 'sync_data' .
```

```
./projB/scripts/sync.py
```

这条命令回答的就是「哪个脚本里有这个内容」。接下来可以直接打开：

```bash
vim "$(grep -rl -F 'sync_data' . | head -1)"
```

或者交给 fzf 选：

```bash
grep -rl -F 'sync_data' . | fzf
```

#### 3.4 权限报错和二进制提示

大目录里总有几个读不了的文件，`grep` 会把 `Permission denied` 刷满终端。
把 stderr 丢掉即可：

```bash
grep -rn -F '关键词' . --exclude-dir=.git 2>/dev/null
```

如果输出 `Binary file xxx matches`，说明命中的是二进制文件，加 `-I` 跳过它们。

### 四、`ripgrep`（`rg`）：更快，但默认「看不见」被忽略的文件

`rg` 是 grep 的现代替代品，默认递归、多线程、自动跳过 `.git`、`node_modules`
这类噪音，速度快一个数量级。日常最常用的三条：

```bash
rg -n -F '关键词'              # 带行号搜索当前目录
rg -l -F '关键词'              # 只要文件名
rg --files | rg '关键词'       # 先列文件，再按名字筛
```

#### 4.1 和 `grep` 的默认行为差异

| 行为 | `grep -r` | `rg` |
|---|---|---|
| 递归 | 要写 `-r` | 默认递归 |
| 跳过隐藏文件 | 不跳 | **默认跳** |
| 读取 `.gitignore` | 不读 | **默认读**（在 git 仓库内） |
| 跳过二进制 | 不跳（会提示） | **默认跳** |
| 多线程 | 无 | 有 |
| 大小写 | 区分 | 智能大小写（全小写模式即忽略大小写） |

⚠️ **「默认读 `.gitignore`」是省事也是坑。** 如果目标文件恰好在一个被忽略的目录里
（`node_modules`、`vendor`、`dist`、`third_party`），`rg` 会**静默地搜不到**，
而 `grep` 反而能搜到。先确认文件是不是被 ignore 了：

```bash
rg -uu -n -F '关键词'          # 连 ignored + hidden 一起搜
```

`-u` 可以叠加，每多一次放宽一层：

| 写法 | 效果 |
|---|---|
| `rg -u` | 不遵守 ignore 规则（`.gitignore` 等） |
| `rg -uu` | 再加隐藏文件 |
| `rg -uuu` | 再加二进制文件（等于「搜目录里每一个文件」） |

`grep` 的等价写法是手动排除：

```bash
grep -rn -F '关键词' . --exclude-dir=.git --exclude-dir=node_modules
```

#### 4.2 按扩展名和目录过滤

```bash
# 只搜脚本类文件
rg -n -F '关键词' -g '*.{sh,py,pl,rb,js,ts}'

# 排除多个目录（! 开头表示排除）
rg -n -F '关键词' -g '!**/{node_modules,.venv,venv,dist,build}/**'

# 按 ripgrep 内置类型
rg -n -F '关键词' -tpy          # --type=py
rg -n -F '关键词' -Tpy          # 排除 Python 类型
rg --type-list | grep shell     # 看有哪些内置类型
```

#### 4.3 每个项目都是独立 git 仓库时

`rg` 会读取各级目录下的 `.gitignore`，所以放在顶层搜索即可。
如果只想搜**被 git 跟踪**的文件（天然排除构建产物和本地配置），用 `git grep`：

```bash
git -C projA grep -n -F '关键词'
git -C projA grep --untracked -n -F '关键词'    # 连未跟踪的新文件一起
```

`git grep` 只能在仓库内跑；跨多个仓库时套一层循环：

```bash
for d in */; do git -C "$d" grep -n -F '关键词' 2>/dev/null; done
```

### 五、只搜脚本，不搜日志、数据和配置

三种判据，按可靠性从高到低：

**1. 按扩展名**（最省事，前提是知道项目用什么语言）：

```bash
grep -rn -F '关键词' . --include='*.sh' --include='*.py' --include='*.pl'
rg -n -F '关键词' -g '*.{sh,py,pl,rb}'
```

**2. 按 shebang**（没有扩展名也能认出来）：

```bash
rg -l '^#!' -g '!*.md'
```

**3. 按可执行位**（只对 Unix 有意义）：

```bash
find . -type f -perm -u+x -not -path '*/.git/*'
```

想确认某个文件到底是不是脚本，用 `file`：

```bash
find . -type f -exec file {} + | grep -E 'script|executable'
```

⚠️ Windows 上的 `.py`、`.ps1` 没有可执行位，这一条不适用，按扩展名判断。

### 六、Windows 上怎么找

**PowerShell 原生（不装任何东西）：**

```powershell
# 按文件名，片段用通配。 -Filter 在枚举阶段过滤，最快
Get-ChildItem -Path C:\work -Recurse -File -Filter '*deploy*'

# -Filter 只支持一个模式；多个扩展名用 -Include
Get-ChildItem -Path C:\work -Recurse -File -Include *.ps1,*.py

# 按内容：列出匹配的文件路径（去重）
Get-ChildItem -Path C:\work -Recurse -File |
  Select-String -Pattern '关键词' -SimpleMatch |
  Select-Object -ExpandProperty Path -Unique

# 带行号和上下文
Get-ChildItem -Path C:\work -Recurse -File -Include *.ps1,*.py |
  Select-String -Pattern '关键词' -SimpleMatch -Context 2,2
```

关键参数：

| 参数 | 作用 |
|---|---|
| `-Recurse` | 递归子目录 |
| `-File` / `-Directory` | 只要文件 / 只要目录 |
| `-Filter` | 提供程序层过滤，快，但**只接受一个模式** |
| `-Include` | 多个模式，但必须配合 `-Recurse` 或路径里的通配 |
| `Select-String -SimpleMatch` | 纯文本匹配，等价于 `grep -F` |
| `Select-String -List` | 每个文件只返回第一条匹配 |
| `Select-String -CaseSensitive` | 区分大小写 |

**cmd.exe 里的两个老命令：**

```cmd
where /r . *deploy*
findstr /s /i /n /c:"关键词" *.py *.ps1
```

`findstr` 默认按正则解释，`/c:"..."` 才是**字面量**（尤其关键词里有空格时）；
`/s` 递归，`/i` 忽略大小写，`/n` 行号。

**跨平台首选：在 Windows 上也装 `rg`。**

```powershell
winget install BurntSushi.ripgrep.MSVC
# 或者 scoop install ripgrep / choco install ripgrep
```

装完后 `rg` 的用法和 Linux 完全一样。⚠️ **不要假设 Git Bash 里一定有 `grep`/`find`**，
Windows 的 Git for Windows 精简安装可能没带这些工具，PowerShell 原生命令或 `rg` 更可靠。

### 七、找到之后：直接打开或批量处理

```bash
# 从多个候选里交互选一个打开
rg -l -F '关键词' | fzf | xargs -r vim

# 文件名可能有空格：用 NUL 分隔
grep -rlZ -F '关键词' . | xargs -0 -r vim

# 确认无误后再批量替换（先 -l 看清单，再动手）
grep -rl -F 'old_api' . --include='*.py'
grep -rl -F 'old_api' . --include='*.py' | xargs -r sed -i 's/old_api/new_api/g'
```

⚠️ **批量替换前先跑一遍只列文件名的命令**。`grep -rl` 的清单就是即将被改动的内容范围，
范围不对说明模式写宽了。改完用 `git diff` 复核。

### 八、常见坑与边界

- **`rg`/`fd` 找不到，先想「是不是被忽略了」**：加 `-uu` / `-u` 再试一次。
- **`grep -r` 不跟随软链目录**：项目目录如果是软链，`-r` 不会进去，换 `-R` 或直接在
  真实路径上搜。
- **`-F` 不是可选项**：关键词里出现 `.` `*` `[` `]` `(` `)` `\` 时，不加 `-F` 要么误匹配，
  要么报 `Invalid regular expression`。
- **`locate` 的索引会过期**：新建的文件搜不到时先 `sudo updatedb`，别怀疑文件名。
- **macOS 的 grep/find 是 BSD 版**：`grep -P` 不可用（用 `-E` 或 `-F`），
  `find -printf` 不可用（用 `-exec stat` 代替）。
- **编码不一致会漏搜**：Windows 上生成的 GBK 脚本，按 UTF-8 搜中文可能匹配不上。
  `rg` 支持指定编码：`rg --encoding gbk -n -F '中文关键词'`。
- **目录特别大时先缩小范围**：先 `find . -maxdepth 2 -type d` 看清项目结构，
  再进到具体项目目录里搜，比在几十万文件上全量 `grep -r` 快得多。
- **`grep -r` 的 `2>/dev/null` 会藏掉真实错误**：调试权限问题时先别丢 stderr。

## 实测记录

测试树（`projB` 是 git 仓库，`.gitignore` 里写了 `node_modules/`）：

```
.
├── projA/src/deploy-all.sh        # 内容含 deploy
├── projA/src/deploy_test.go
├── projB/.hidden.sh               # 隐藏文件，内容含 deploy
├── projB/.hidden-deploy.sh
├── projB/node_modules/lib/x.py    # 被 .gitignore 忽略，内容含 deploy
├── projB/node_modules/lib/deploy-ignored.py
└── projB/scripts/sync.py          # 内容含 deploy
```

```bash
$ find . -type f -iname '*deploy*'
./projA/src/deploy-all.sh
./projA/src/deploy_test.go
./projB/.hidden-deploy.sh

$ grep -rn -F 'deploy' . --exclude-dir=node_modules
projA/src/deploy-all.sh:2:echo "deploy"
projB/.hidden.sh:1:deploy hidden
projB/scripts/sync.py:2:    return "deploy"

$ rg -n -F 'deploy'                 # 默认跳过 .gitignore 和隐藏文件
projA/src/deploy-all.sh:2:echo "deploy"
projB/scripts/sync.py:2:    return "deploy"

$ rg -uu -n -F 'deploy'             # 放开 ignore + hidden
projA/src/deploy-all.sh:2:echo "deploy"
projB/.hidden.sh:1:deploy hidden
projB/node_modules/lib/x.py:1:deploy ignored
projB/scripts/sync.py:2:    return "deploy"

$ fd deploy                         # 默认跳过 hidden + ignored
projA/src/deploy-all.sh
projA/src/deploy_test.go

$ fd -u deploy
projA/src/deploy-all.sh
projA/src/deploy_test.go
projB/.hidden-deploy.sh
projB/node_modules/lib/deploy-ignored.py

$ rg -l -F 'deploy'
projA/src/deploy-all.sh
projB/scripts/sync.py

$ rg -n -F deploy -g '*.sh'
projA/src/deploy-all.sh:2:echo "deploy"
projB/.hidden.sh:1:deploy hidden
```

版本：ripgrep 14.1.1、fd 10.2.0（Debian 包名 `fd-find`）。该环境的 `find`/`grep`
分别是 bfs 4.1.1 / ugrep 7.8.4，上表的 `-iname`、`-r`、`--exclude-dir` 行为与 GNU 版本一致。

## 参考资料

- `man find`、`man grep` —— 条件表达式与参数语义
- [ripgrep GUIDE](https://github.com/BurntSushi/ripgrep/blob/master/GUIDE.md) —— `rg` 的过滤规则和 `.gitignore` 行为
- [sharkdp/fd](https://github.com/sharkdp/fd) —— 默认忽略规则与 `-u` 的层级
- [junegunn/fzf](https://github.com/junegunn/fzf) —— 模糊匹配语法与键绑定
- [plocate](https://plocate.sesse.net/) —— `locate` 数据库的更新机制
- [Select-String 文档](https://learn.microsoft.com/powershell/module/microsoft.powershell.utility/select-string)
- [文件名以横杠开头导致 rm 报错](2026-09-25-文件名以横杠开头导致-rm-报错.md) —— `find -name '-*'` 与 `--` 的配合
- [查看磁盘使用量和可用空间](2026-10-01-查看磁盘使用量和可用空间.md) —— `find -printf` 统计文件数的用法
- [TEMPLATE.md](../../TEMPLATE.md) —— 本库笔记格式

## 一句话总结

找文件名的核心是「用 `*片段*` 让 `find` 替你补全」，找内容的核心是「用 `grep -rnF` 拿
文件名和行号」；而 `rg`/`fd` 更快的前提是它们默认藏起了 ignored 和隐藏文件，
搜不到时先加 `-uu` 再下结论。
