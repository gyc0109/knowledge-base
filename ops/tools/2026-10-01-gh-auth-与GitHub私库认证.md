---
title: gh auth login 与 GitHub 私库认证：credential helper 让 git clone 不再手贴 token
date: 2026-10-01
category: ops/tools
tags: [gh, GitHub, 认证, credential-helper, git, SSH, token, 私有仓库, 排错, CI]
status: open
---

## 问题

要 clone / pull 一个 GitHub **私有仓库**，每次都被要求输入用户名密码。不想每次手动往命令行里贴 token（会进 shell history、会在 `ps` 里裸奔），听说 GitHub 官方 CLI（`gh`）有认证机制能一劳永逸。

`gh auth login` 到底做了什么？配完之后还需要自己处理 token 吗？`gh` 和 `git` 是怎么接上的？如果真的不想用 token，该走哪条路？

## 结论

**`gh` 提供了两条路线，性质完全不同，别混为一谈**：

| 路线 | 命令 | 你还要碰 token 吗 | 底层 |
|---|---|---|---|
| **A. credential helper** | `gh auth login` + `gh auth setup-git` | **不碰**（但 token 仍然存在，只是由 gh 保管、git 自动去取） | HTTPS + token |
| **B. SSH 密钥** | `ssh-keygen` + `gh ssh-key add` | **完全不碰**（没有 token 这个东西） | SSH |

**路线 A 是「token 仍然在，只是不再由你保管」**：git 需要凭据时自动问 `gh`，`gh` 从自己的凭据库里取。**从你的操作视角看确实等于「不用 token」。**

**路线 B 是真的没有 token**，适合想彻底不碰凭证的人。

**最关键的一条机制**：`gh auth setup-git` 注册的助手是**按「URL 协议 + 主机」绑定的**：

```ini
[credential "https://github.com"]
	helper = !/usr/bin/gh auth git-credential
```

所以**只有 `https://github.com/...` 形式的 remote 会走这个助手**。remote 一旦换成 `git@github.com:...`（SSH 形式），助手被完全绕开，走的是 SSH 密钥。**这就是「同一个仓库配好认证后，HTTPS 能拉 SSH 拉不了（或反过来）」的原因。**

## 详细分析

### 一、先分清：git 的凭据从哪来

`git clone https://github.com/owner/private.git` 在需要认证时，**不会自己去猜密码**，而是问一串「凭据助手」（credential helper）：

```
git 需要 github.com 的用户名密码
        │
        ├─ ① 命令行里给了？（-c credential.username=... / URL 里带 user:pass）
        ├─ ② 问凭据助手（按优先级，第一个返回结果的就用它）
        │      ├─ credential.<url>.helper
        │      ├─ credential.helper
        │      ├─ 系统钥匙环（GNOME Keyring / osxkeychain / Windows 凭据管理器）
        │      └─ ~/.git-credentials（明文）
        ├─ ③ 都拿不到 → 交互式提示你输入（可能弹浏览器 SSO）
        └─ ④ 还是没有 → 认证失败
```

**第 ② 步就是 `gh` 的位置。** `gh` 不改变 git 的流程，只是在助手这一环里插进去一个「我这儿有」。

### 二、路线 A：三步配好，之后再也不碰 token

```bash
# 1. 登录（交互式，浏览器授权）
gh auth login

# 2. 把 gh 接到 git 上（关键的一步，很多教程漏掉）
gh auth setup-git

# 3. 之后就是普通的 git 命令，全程不再问 token
git clone https://github.com/owner/private.git
git pull
git push
```

**`gh auth login` 交互时会问三件事**：

1. **GitHub 服务地址** — `GitHub.com` 还是企业版
2. **登录方式** — 浏览器授权（`--web`）还是粘贴一个现成的 token（`--with-token`）
3. **git 用什么协议** — `HTTPS` 还是 `SSH`（这一步会写成 `gh config` 的 `git_protocol`，**对这台机器上所有用户生效**，不只对当前账号）

**非交互写法**（CI、跳板机、批量装机）：

```bash
# 浏览器授权（图形环境）
gh auth login --web

# 从 stdin 读一个已有 token（最小作用域：repo、read:org、gist）
gh auth login --with-token < mytoken.txt

# 直接指定协议和主机，跳过所有提问
gh auth login --hostname github.com --git-protocol https --web

# 多要几个权限（比如要管 Actions）
gh auth login -s repo -s workflow --web
```

### 三、token 存在哪（这决定了「安全性」）

`gh auth login` 的默认行为是**存进系统凭据库**（credential store）：

| 平台 | 凭据库 |
|---|---|
| Linux 桌面（GNOME/KDE） | Secret Service / KWallet |
| macOS | Keychain |
| Windows | 凭据管理器 |

**找不到凭据库时（无桌面的服务器、容器、Docker 里），gh 会回落到把 token 明文写进配置文件**，并明确提示。配置文件位置由 `gh auth status` 打印，形如 `~/.config/gh/hosts.yml`，权限是 `0600`（仅属主可读写）。

> ⚠️ **明文文件 + 备份同步 + 容器挂载**是 token 泄露的常见路径。用 `--insecure-storage` 是主动选择明文（一般没必要，gh 在没有凭据库时会自己回落），反过来**别把 `hosts.yml` 提交进仓库**。

**查看自己存的认证状态**：

```bash
gh auth status          # 主机、账号、存储位置、协议、token 作用域（token 本身打码）
gh auth status --hostname github.com
```

输出里几个字段的含义：

| 字段 | 含义 |
|---|---|
| `Logged in to github.com account <账号>` | 当前主机上活跃的账号 |
| `Active account: true/false` | 多账号时哪个是活跃的 |
| `Git operations protocol: https/ssh` | `gh` 帮你 clone 时默认用哪种 remote |
| `Token: ghp_****...` | 打码显示，前缀能看出是 PAT(`ghp_`) 还是别的类型 |
| `Token scopes: 'repo', 'gist', ...` | **这个 token 能干什么**，排权限问题先看这里 |

### 四、底层机制：git credential helper 协议

`gh auth setup-git` 写进 git 配置的**不是一个 token，是一行「去问 gh」**：

```bash
git config --global credential.https://github.com.helper '!/usr/bin/gh auth git-credential'
```

注意开头那个 **`!`**——git 见到 `!` 开头的值，会把**整行当 shell 命令执行**，所以这不是「一个叫 gh 的程序」，而是「执行这条 shell 命令，把它的输出当凭据」。

**这个子命令在 `gh auth --help` 的列表里是没有的**（输入 `gh auth git-credential --help` 才能看到，自述为 `Implements git credential helper protocol`），属于半隐藏接口。

**协议本身很简单**，实测（用一个假的助手脚本，不涉及真实凭据）：

```console
# 助手通过 stdin 收到的内容
protocol=https
host=github.com

# 助手通过 stdout 返回的内容
username=x-access-token
password=<token>
```

规则：

- git 把要问的 **协议 + 主机** 以 `key: value` 行写到助手的 stdin，**空行结束**
- 助手把 `username` / `password` 以同样的格式写到 stdout，**空行结束**
- 助手**返回空**（没有输出）= 「我不知道」，git 继续问下一个助手

`gh auth git-credential` 做的就是这件事：**把 `gh` 存的 token 翻译成 git 认识的 `username` + `password` 格式**。GitHub 的 HTTPS 认证里，用户名其实无所谓，密码位置放 token，所以那个 `x-access-token` 是 GitHub 的约定。

**实测这个助手对没登录过的主机给不出凭据**：

```console
$ printf 'protocol=https\nhost=github.com\n\n' | gh auth git-credential get
protocol=https
host=github.com
username=x-access-token
password=<token>

$ printf 'protocol=https\nhost=gitlab.com\n\n' | gh auth git-credential get
（无输出）
```

**这就是「配了 `https://github.com` 的助手，为什么拉企业版私库还要输密码」的原因**——助手是按主机注册的，另一台主机没注册就等于没配。补一条即可：

```bash
gh auth login --hostname github.企业域名.com
gh auth setup-git --hostname github.企业域名.com
```

### 五、说清楚：路线 A 并没有「消灭」token

这点值得单独讲，因为很多人以为配完 gh 就「不用 token 了」：

- **token 还在**，只是换了个存放位置和保管人——从「你手动贴」变成「gh 自动给」
- 拿到这台机器 shell 的人，**照样能取到那个 token**（`gh auth token` 就能打印）
- 好处是真实的：**不会因为贴错、不会进 history、不会在 `ps` 里被同机用户看到、不会每次输错**

**如果你要的是「凭据根本不存在」，那就得走路线 B。**

### 六、路线 B：SSH 密钥，真正的免 token

```bash
# 1. 生成密钥（ed25519 已经是默认推荐）
ssh-keygen -t ed25519 -C "you@example.com"

# 2. 把公钥上传到 GitHub（用你已登录的 gh，省掉网页复制粘贴）
gh ssh-key add ~/.ssh/id_ed25519.pub

# 3. 确认 remote 是 SSH 形式
git remote set-url origin git@github.com:owner/private.git

# 4. 之后 clone / pull / push 全程不再有任何凭据交互
git clone git@github.com:owner/private.git
```

**为什么这条路上「没有 token」**：SSH 是公钥密码学——本机存**私钥**（永远不外发），GitHub 存**公钥**。服务器来问「你是谁」，你用私钥签名，它用公钥验证。私钥不经过网络，所以**没有「密码贴到命令行」这个环节**。

**几个配套项**：

```bash
# ssh-agent：私钥解密后的句柄放进内存，ssh 会话间不用重复输 passphrase
eval "$(ssh-agent -s)"
ssh-add ~/.ssh/id_ed25519

# 看 GitHub 上有哪些公钥
gh ssh-key list

# 换掉了删掉旧公钥
gh ssh-key delete <key-id>
```

**首次连接的指纹确认**：

```console
$ ssh -T git@github.com
The authenticity of host 'github.com (140.82.114.4)' can't be established.
ED25519 key fingerprint is SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPtwv/1rX6nGfrVM4.
Are you sure you want to continue connecting (yes/no)? yes
Hi username! You've successfully authenticated, but GitHub does not provide shell access.
```

**`You've successfully authenticated, but GitHub does not provide shell access` 是成功**，不是错误——`git@github.com` 只用来跑 git 协议，不开 shell。

### 七、两条路线怎么选

| 维度 | A. credential helper | B. SSH |
|---|---|---|
| 要不要 token | 要（gh 管着） | 不要 |
| 首次接入 | 浏览器授权，零配置 | 要生成并上传密钥 |
| 换机器 | 装 gh + `gh auth login` 即可 | 要复制私钥或重新生成 |
| 适合 | 自己的开发机、CI | 长期服务器、多机、需要最高安全性 |
| remote 形式 | `https://github.com/...` | `git@github.com:...` |

**混用是可以的**：一台机器上两条都配好，按仓库需要切 remote。**麻烦只在于 remote 形式必须和认证方式对得上**——`gh auth setup-git` 只对 HTTPS 生效。

### 八、多账号

`gh auth login` 在同一台机器上可以登多个账号：

```bash
gh auth status                  # 列出所有账号，标出哪个活跃
gh auth switch --user <账号名>  # 切活跃账号
gh auth logout --user <账号名>  # 登出某个账号（不带 --user 登出当前）
```

**注意一个容易踩的点**：`gh auth switch` 切的是 **gh 用的账号**，而 git 拉哪个账号的权限，取决于**那次 HTTPS 认证时助手返回的是哪个账号的 token**。多账号同时操作不同私库时，remote 里的用户名可以显式指定来消歧：

```bash
git remote set-url origin https://另一个账号@github.com/owner/private.git
```

### 九、CI / 无人值守环境

CI 里**不要跑 `gh auth login`**（需要交互、需要存凭据）。标准做法是注入环境变量：

```bash
export GH_TOKEN=<token>
gh auth status        # 直接识别，无需登录流程
```

`gh` 的变量优先级（`gh help environment`）：

| 变量 | 用途 |
|---|---|
| `GH_TOKEN` | github.com 的 API token，**优先级高于已存的凭据** |
| `GITHUB_TOKEN` | 同上，优先级低于 `GH_TOKEN` |
| `GH_HOST` | 配合企业版 token 指定主机 |
| `GH_REPO` | 在 `OWNER/REPO` 格式下操作，不必 `cd` 进仓库 |
| `GH_DEBUG` | 设为 `api` 时会打印 HTTP 流量，调试 API 调用神器 |

**在 GitHub Actions 里**：

```yaml
env:
  GH_TOKEN: ${{ github.token }}
steps:
  - run: gh pr list        # 直接可用
  - run: git clone https://github.com/${{ github.repository }}.git
```

> ⚠️ **`GH_TOKEN` 的优先级高于已保存的凭据**——调试时如果设了 `GH_TOKEN` 却「token 不生效」，多半是环境变量在起作用而不是 `gh auth login` 存的那个。`gh auth status` 也会相应显示成环境变量来源。

### 十、常见故障（按排错四段）

#### 1. 配了 `gh auth setup-git`，clone 还是问密码

**现象**：`git clone https://github.com/owner/private.git` 仍然提示 `Username for 'https://github.com'`。

**排查步骤**：

```bash
# ① 确认助手配上了（应该能看到 gh auth git-credential 这一行）
git config --global --get-all credential.https://github.com.helper

# ② 确认 gh 确实登录了、且是这个主机
gh auth status

# ③ 直接问助手要凭据，看它给不给得出（不给就是它的问题，不是 git 的问题）
printf 'protocol=https\nhost=github.com\n\n' | gh auth git-credential get
```

- 第 ① 步为空 → 没跑 `gh auth setup-git`
- 第 ② 步没登录 → 跑 `gh auth login`
- ③ 步有输出但 clone 仍问密码 → **remote 的 URL 形式不对**（最常见：仓库是从 SSH 地址 clone 的，助手根本不参与）

**修复命令**：

```bash
gh auth setup-git                    # 补第 ① 步
git remote -v                        # 确认 remote 形式
git remote set-url origin https://github.com/owner/private.git
```

**验证方案**：再 clone 一次，应直接开始下载，**不出现任何用户名提示**。

#### 2. 企业版 / 内网 GitHub 拉不下来

**现象**：`github.com` 正常，`github.企业域名.com` 一直要密码。

**原因**：助手按主机注册，**每个主机都要单独配**。

**修复命令**：

```bash
gh auth login --hostname github.企业域名.com
gh auth setup-git --hostname github.企业域名.com
```

**验证**：`gh auth status` 里出现该主机且 `Active account: true`。

#### 3. 能拉但 push 报权限错

**现象**：clone 正常，push 报 `403` / `Permission denied`。

**原因**：token 的**作用域不够**。clone 只需要读，推送需要写。

**排查**：

```bash
gh auth status | grep 'Token scopes'     # 看当前 token 有哪些权限
```

**修复**：

```bash
gh auth refresh -s repo                 # 追加作用域
gh auth refresh --reset-scopes          # 恢复到默认最小集
```

**验证**：`gh auth status` 的 scopes 里出现 `repo` / `write:repo`。

#### 4. token 突然全失效

**现象**：昨天还好好的，今天所有私库都要密码。

**排查**：

```bash
gh auth status        # 看 Token scopes 是否变空、账号是否还在
```

常见原因是**你在 GitHub 网页上撤销了这个 token**，或者**改了密码导致已存的 token 被作废**。

**修复**：`gh auth login` 重新登录。

### 十一、命令速查

```bash
# 登录 / 登出 / 查状态
gh auth login                                  # 交互式
gh auth login --web --git-protocol https        # 非交互，浏览器授权
gh auth login --with-token < mytoken.txt        # 从 stdin 读 token
gh auth login -h github.企业域名.com             # 企业版
gh auth status                                 # 看账号、协议、存储位置、作用域
gh auth logout                                 # 登出当前账号
gh auth switch --user <账号名>                  # 切账号

# 接上 git / 改权限
gh auth setup-git                              # 注册 credential helper
gh auth setup-git -h github.企业域名.com         # 只配某台主机
gh auth refresh -s repo                        # 加权限
gh auth refresh --reset-scopes                 # 恢复默认权限

# SSH 路线
gh ssh-key add ~/.ssh/id_ed25519.pub
gh ssh-key list
ssh -T git@github.com                          # 验证认证（成功会说不提供 shell）

# 取 token（注意：这会把 token 打印到 stdout）
gh auth token

# 直接 clone（gh 内部调 git，会用 gh config 里的 git_protocol）
gh repo clone owner/private
```

## 实测记录

`gh` 2.46.0 的认证相关命令面：

```console
$ gh auth --help
AVAILABLE COMMANDS
  login:       Log in to a GitHub account
  logout:      Log out of a GitHub account
  refresh:     Refresh stored authentication credentials
  setup-git:   Setup git with GitHub CLI
  status:      View all accounts and authentication status
  switch:      Switch active GitHub account
  token:       Print the authentication token gh uses for a hostname and account
```

**`git-credential` 不在这个列表里**，但它确实存在：

```console
$ gh auth git-credential --help
Implements git credential helper protocol
```

`gh auth login` 的全部 flag：

| flag | 作用 |
|---|---|
| `-p, --git-protocol {ssh\|https}` | git 操作默认协议（**对本机所有用户生效**） |
| `-h, --hostname` | GitHub 实例地址 |
| `--insecure-storage` | 明文存 token，不用系统凭据库 |
| `-s, --scopes` | 追加请求的权限 |
| `-w, --web` | 打开浏览器认证 |
| `--with-token` | 从 stdin 读 token |

`gh auth refresh` 的 flag：`-s/--scopes`、`-r/--remove-scopes`、`--reset-scopes`、`--insecure-storage`、`-h/--hostname`。

**凭据助手协议的实际行为**（用假助手脚本观察，未涉及真实凭据）：

```console
# 假助手收到的 stdin
protocol=https
host=github.com
# 假助手返回的 stdout
username=x-access-token
password=<任意值>
```

`gh auth git-credential get` 对**已登录主机**返回 `username` + `password` 两行，对**未登录主机**返回**空输出**（退出码 0）——「空输出」是「我不知道」的标准信号，git 会继续问下一个助手。

**明文回落的证据形态**：`gh auth status` 打印的凭据文件路径若形如 `~/.config/gh/hosts.yml`，说明这台机器**没有系统凭据库、token 是明文存的**。该文件权限为 `-rw-------`（0600），大小在几百字节量级。

**辅助命令**：

```console
$ gh config list
git_protocol=https          ← gh clone 时默认用的 remote 形式
editor=
prompt=enabled
pager=
http_unix_socket=
browser=
```

`http_unix_socket` 值得一提：设成某个 socket 路径后，**`gh` 的全部 API 请求都走那条 unix socket**而不是 TCP——调试本机代理网关（MITM、抓包、注入测试）时很有用。

## 参考资料

- <https://cli.github.com/manual/gh_auth_login>
- <https://cli.github.com/manual/gh_auth_setup-git>
- <https://cli.github.com/manual/gh_auth_status>
- <https://cli.github.com/manual/gh_ssh-key_add>
- <https://cli.github.com/manual/gh_help_environment> —— 环境变量优先级
- <https://git-scm.com/docs/gitcredentials> —— credential helper 协议规范（`gh auth setup-git` 的帮助里也指向这里）
- <https://git-scm.com/book/en/v2/Credentials> —— Git 官方书里的凭据管理章节
- 相关：[推送连续被分类器的临时故障挡住](./2026-09-25-推送被分类器临时故障挡住.md) —— 同样是 git push 失败，但那边是内容审核拦截，与认证无关
