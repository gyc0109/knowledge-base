---
title: GitHub 国内下载慢：跨境链路、CDN 分流、git 协议开销与可落地的加速办法
date: 2026-11-23
category: tech/network
tags: [GitHub, 下载慢, 跨境网络, DNS, CDN, git, 代理, 排错]
status: open
---

## 问题

从国内下载 GitHub 的仓库、Release 附件、源码压缩包经常很慢：有时几十 KB/s，有时卡在 0，有时 clone 到一半断开。是 GitHub 服务器的问题，还是本地网络的问题？为什么同一个 GitHub，网页能开、下载却很慢？

## 结论

**「GitHub 慢」通常不是单一原因，而是四层因素叠加：**

| 层 | 典型原因 |
|---|---|
| 1. DNS / 入口 | 解析到绕远或不可达的 IP；`raw.githubusercontent.com` 等域名解析被干扰 |
| 2. 跨境链路 | 国际出口拥塞、RTT 高、丢包；晚高峰更明显 |
| 3. GitHub 多域名/CDN | 网页、源码包、Release 附件走**不同域名和 CDN**，慢的往往不是 `github.com` 本身 |
| 4. git 协议 / 本地 | clone 要多次往返和打包；代理、MTU、Wi-Fi、杀软也会拖慢 |

**先定位再治**：用 `curl -w` 把时间拆成 DNS、TCP、TLS、首字节、传输五段，看慢在哪一段；不同段对应完全不同的解法。盲目改 `http.postBuffer` 或换镜像，多数时候治不到根因。

## 详细分析

### 一、先定位：慢在 DNS、握手还是传输

```bash
curl -L -o /dev/null \
  -w 'dns=%{time_namelookup}s tcp=%{time_connect}s tls=%{time_appconnect}s ttfb=%{time_starttransfer}s total=%{time_total}s speed=%{speed_download}B/s\n' \
  'https://github.com/cli/cli/releases/latest/download/gh_2.105.0_linux_amd64.tar.gz'
```

对照解读：

| 现象 | 慢在哪 | 下一步 |
|---|---|---|
| `time_namelookup` 高（>1s） | DNS 解析 | 换 DNS / DoH / 检查是否解析到异常 IP |
| `time_connect` 高 | TCP 握手、路由绕远 | `mtr` 看跨境路径与丢包 |
| `time_appconnect` 高或卡住 | TLS 握手被干扰、代理问题 | `curl -v` 看卡在哪一步 |
| `ttfb` 高但传输快 | 服务端/CDN 首字节慢 | 换镜像、换时间段 |
| `ttfb` 正常但 `speed_download` 低 | 带宽/丢包/拥塞 | `ss -ti` 看重传，`mtr` 看丢包 |
| 只有某个域名慢 | 该域名的 CDN/线路 | 换下载入口（见第二节） |

`curl -w` 各变量的含义见 [curl 常用参数与替代 Postman](2026-09-29-curl-常用参数与替代Postman.md)。

### 二、GitHub 的下载其实走了好几个域名

同一个 GitHub，不同资源的实际下载主机不同：

| 用途 | 域名 | 实际走向 |
|---|---|---|
| 网页、API 入口 | `github.com`、`api.github.com` | GitHub 自己的边缘（常见 20.200.x.x / Azure） |
| 源码归档（tar.gz/zip） | `codeload.github.com` | 现打包，仓库越大首字节越慢 |
| Release 附件 | 先 302 到 `release-assets.githubusercontent.com` | 签名 URL，后端是 Azure Blob（JWT 里指向 `blob.core.windows.net`） |
| Raw 文件 | `raw.githubusercontent.com` | GitHub 自有网段（AS36459，185.199.108–111.133） |
| Git over SSH | `github.com:22`，被封时用 `ssh.github.com:443` | 独立入口 |

实测一条 Release 下载的跳转链：

```text
GET https://github.com/cli/cli/releases/download/v2.105.0/gh_...tar.gz
  → HTTP/2 302
  → https://release-assets.githubusercontent.com/github-production-release-asset/...?sp=r&sig=...
  → HTTP/2 200
```

源码归档则是：

```text
GET https://github.com/git/git/archive/refs/tags/v2.47.0.tar.gz
  → HTTP/2 302
  → https://codeload.github.com/git/git/tar.gz/refs/tags/v2.47.0
```

这解释了一个常见现象：**网页能打开、Release 却下不动**——因为后者根本不在 `github.com` 上，走的是另一条 CDN 路径；反过来也可能发生。

### 三、跨境链路：RTT、丢包和 TCP 窗口

跨境访问的物理距离和路由跳数决定了基础 RTT，通常在 150–300 ms；晚高峰国际出口拥塞时还会叠加排队延迟和丢包。

TCP 的吞吐上限近似：

```text
吞吐 ≈ 窗口大小 / RTT
```

举例：RTT 200 ms、窗口 256 KB，理论上限约 1.25 MB/s；如果窗口更小或丢包导致拥塞窗口回退，速度会进一步下降。丢包对单条 TCP 流的影响尤其大——一次丢包就可能把窗口砍半，而 git clone 往往就是单条长连接。

这也解释了为什么：

- **晚高峰更慢**：出口拥塞，丢包率上升；
- **不同运营商差异大**：到 GitHub 边缘的互联路径不同；
- **单线程慢、多线程有时能快**：每条连接独立抢窗口，但整体出口带宽并不会因此变多。

### 四、DNS 与连接干扰

`dig` 看 GitHub 各域名的解析结果，能发现两类问题：

```bash
dig +short github.com
dig +short raw.githubusercontent.com
dig +short release-assets.githubusercontent.com
dig +short AAAA raw.githubusercontent.com
```

- **解析到绕远/不可达的 IP**：同一域名在不同 DNS 下可能给出不同边缘节点；用 `curl --resolve` 逐个试可确认。
- **IPv6 有记录但路径不通**：`raw.githubusercontent.com` 有 AAAA，而 `github.com` 在当前解析下没有；双栈环境里如果 IPv6 路由质量差，Happy Eyeballs 回退会带来额外延迟。
- **DNS 结果被篡改**：返回私有地址、保留地址或明显不属于 GitHub 的 IP。用 DoH 对比：

```bash
curl --doh-url https://1.1.1.1/dns-query -sI https://raw.githubusercontent.com/...
```

连接层的干扰表现为：TCP 能建立，但 TLS 握手卡住或收到 RST。用 `curl -v` 可以看到卡在 `TLS handshake` 还是 `HTTP request`。这类问题换 IP、换时段、换网络（如手机热点）能快速验证。

### 五、git clone 为什么比直接下 zip 更慢

`git clone` 不是「下载一个压缩包」，而是：

1. 协商 refs（一次往返）；
2. 服务端按需打包对象（大仓库耗时）；
3. 传输 packfile（单条长连接）；
4. 本地解包、checkout。

所以历史越长、对象越多、RTT 越高，clone 越慢；即使总数据量相同，也比 CDN 上的静态 zip 更容易受延迟和丢包影响。

针对性的减量办法：

```bash
# 只要最新一次提交，不要完整历史
git clone --depth 1 --single-branch --branch main <url>

# 部分克隆：先不拉 blob，按需再取（GitHub 支持）
git clone --filter=blob:none --no-checkout <url>

# 之后需要完整历史时再补
git fetch --unshallow
```

`--depth 1` 对 Release 附件下载**没有帮助**——那条路径根本不经过 git。

### 六、按可靠性排序的加速办法

#### 1. 减少要传的数据（最稳，不依赖第三方）

- clone 用 `--depth 1` / `--single-branch` / `--filter=blob:none`；
- 只要源码快照时，优先下 `codeload` 的 tar.gz，而不是全量 clone；
- 大仓库分次拉取，避免一次超时重来。

#### 2. 换入口：SSH over 443

22 端口受限、但 443 可用的网络里：

```bash
ssh -T -p 443 git@ssh.github.com

# ~/.ssh/config
Host github.com
  HostName ssh.github.com
  Port 443
  User git
```

这只解决「连不上/握手被断」，不解决「跨境带宽慢」。

#### 3. 选一个更快的边缘 IP

```bash
# 先解析出几个候选，再逐个测速
for ip in $(dig +short github.com); do
  curl -o /dev/null -s --resolve github.com:443:$ip \
    -w "$ip %{time_connect}s %{time_appconnect}s %{speed_download}B/s\n" \
    https://github.com/
done
```

确认某个 IP 明显更快后，可临时用 `--resolve`；不建议长期写死 IP——CDN 地址会变，且可能影响证书/调度。

#### 4. 镜像 / 加速前缀（注意信任边界）

常见做法是在原 URL 前加一个代理前缀，例如 `https://<镜像域名>/https://github.com/...`，或把 clone URL 替换成镜像地址。这类服务由第三方运营，**可用性和安全性都不由 GitHub 保证**：

- 只用于公开仓库和公开 Release；
- **绝不要把 token、私钥、私有仓库地址交给第三方代理**；
- 下载后核对 checksum / 签名，不要直接执行来源不明的二进制；
- 镜像域名经常失效，别把某一家写进长期脚本。

私有仓库更稳妥的方式是自建中转（境外 VPS 下载后 `rsync`/`scp` 回本地），或使用公司内的受信代理。

#### 5. Release 附件用多连接下载

Release 资源支持 Range（实测返回 `206`），在「单连接被限速、总带宽还有余量」时，多连接能提速：

```bash
aria2c -x 16 -s 16 -k 1M '<release-assets 的最终 URL>'
```

注意签名 URL 有有效期（`se=` 参数），要尽快使用；如果瓶颈是整条跨境链路，多连接也不会有质变。

#### 6. 生态镜像（不是 GitHub 本身）

很多「GitHub 慢」其实是包管理器在拉 GitHub 上的 Release：

| 生态 | 镜像方式 |
|---|---|
| npm | `npm config set registry https://registry.npmmirror.com` |
| pip | `pip config set global.index-url https://pypi.tuna.tsinghua.edu.cn/simple` |
| Go modules | `go env -w GOPROXY=https://goproxy.cn,direct` |
| Docker 镜像 | 配置 registry mirror |
| Maven | `settings.xml` 配阿里云镜像 |

这些镜像只覆盖对应生态，不会加速 `git clone`。

#### 7. 换时间、换网络

跨境出口的拥塞有明显时段性；同一个地址晚高峰和凌晨的速度可能差一个数量级。手机热点、不同运营商、有线替代 Wi-Fi，都是低成本的对照实验。

### 七、常见误区

| 做法 | 实际效果 |
|---|---|
| `git config http.postBuffer 524288000` | 主要影响 **push** 的缓冲，不解决下载慢 |
| `git config http.version HTTP/1.1` | 对某些坏中间盒/代理有帮助，不是通用提速 |
| 给 `git clone` 加 `--depth 1` 后去下 Release | 无效，Release 不走 git |
| 把 GitHub IP 写死到 hosts | CDN 调度会变，容易失效；仅适合临时验证 |
| 用第三方镜像拉私有仓库 | 凭据可能泄露，绝对不要 |
| 只看「网页能不能打开」判断网络好坏 | 网页、codeload、release-assets 是不同路径，结论会错 |

## 实测记录

解析结果（示例网络，仅说明域名分流结构，不代表特定地区的速度）：

```text
github.com                         20.200.245.247
codeload.github.com                20.200.245.246
api.github.com                     20.200.245.245
ssh.github.com                     20.200.245.248
raw.githubusercontent.com          185.199.108.133 / .109 / .110 / .111
release-assets.githubusercontent.com（经 302 跳转后才出现）
AAAA：raw.githubusercontent.com 有 2606:50c0:...，github.com 无
```

跳转链：

```text
Release 附件：
github.com/.../releases/download/...  → 302 → release-assets.githubusercontent.com/...?sig=...

源码归档：
github.com/.../archive/refs/tags/...  → 302 → codeload.github.com/.../tar.gz/...
```

其他核对：

```text
Release 资源 Range 请求：HTTP 206（支持多连接分段下载）
未认证 api.github.com 限流：60 次/小时
raw.githubusercontent.com 响应头：cache-control: max-age=300
```

## 参考资料

- [GitHub 官方文档：克隆仓库（含 shallow / partial clone）](https://docs.github.com/en/repositories/creating-and-managing-repositories/cloning-a-repository)
- [Git 文档：`git clone --depth` / `--filter`](https://git-scm.com/docs/git-clone)
- [GitHub 文档：通过 SSH over 443 连接](https://docs.github.com/en/authentication/troubleshooting-ssh/using-ssh-over-the-https-port)
- [curl `--resolve` 与 `-w` 计时变量](https://everything.curl.dev/usingcurl/connections/name)
- 相关笔记：[curl 常用参数与替代 Postman](2026-09-29-curl-常用参数与替代Postman.md)、[gh auth 与 GitHub 私库认证](../../ops/tools/2026-10-01-gh-auth-与GitHub私库认证.md)

## 一句话总结

GitHub 慢通常慢在「跨境链路 + 不同资源走不同 CDN」上，而不是 GitHub 服务器本身；先用 `curl -w` 分清 DNS、握手、首字节和传输哪一段慢，再用 shallow clone、换入口或可信中转去治对应的那一段。
