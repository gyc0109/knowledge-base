---
title: ShellCrash DNS覆写把订阅DNS换成公共DNS，导致节点全部超时——从 dns 段生成机制到修复与验证
date: 2026-10-22
category: tech/proxy/clash
tags: [ShellCrash, Clash, mihomo, DNS, OpenWrt, 排错, proxy-server-nameserver, DoH]
status: resolved
---

## 问题

OpenWrt 类固件的路由器装了 ShellCrash，导入代理服务商的 Clash 订阅：节点列表完整（上百个节点都在），但**所有节点测速恒为 0、实际连接全部超时**，`curl -x` 走代理返回 **502**。服务商公告反复强调「客户端覆写 DNS 会替换订阅里的 DNS 配置，造成节点超时」，要求保留订阅的 DNS；可 ShellCrash 的菜单里根本没有「覆写：开/关」这种开关。

要回答的是四件事：

1. 订阅里的 `dns:` 段到底去哪了？是谁换掉的？
2. 为什么换掉 DNS 会让**所有**节点同时失效，而不是个别节点？
3. 在 ShellCrash 里应该改哪个变量、对应菜单哪一项？
4. 改完怎么确认生效、怎么确认重启和升级后还在？

## 结论

**根因**：ShellCrash 从订阅里**只取节点和规则相关的段**（`proxies` / `proxy-groups` / `rules` 等白名单），订阅自带的 `dns:` 段被丢弃；运行配置的 `dns:` 由 `starts/clash_modify.sh` 整段重新生成。其中负责解析**节点域名**的 `proxy-server-nameserver` 直接取变量 `dns_proxy_server`，而该变量在 `libs/get_config.sh` 里默认回退到 `dns_resolver`（默认 `223.5.5.5, 2400:3200::1`，公共 AliDNS）。于是节点入口域名被公共 DNS 解析到失效或错误的入口 IP，TCP 全部超时——与订阅、节点、协议都无关。

**修复**：把服务商要求的 DoH 地址写进 `dns_proxy_server`，重启重新生成配置：

> 主菜单 `2` 设置 → `2` DNS设置 → `9` 修改DNS服务器 → `4` PROXY-SERVER-DNS → 输入完整地址（含 `#DIRECT`，不加引号）

**持久化**：该值写在 `$CRASHDIR/configs/ShellCrash.cfg`，位于 `/data` 这类独立可写分区；每次启动都从这个文件重新生成 `config.yaml`，所以**更新订阅、重启、升级 ShellCrash 都不会丢**。只有 DNS 高级设置里的 `9`（重置默认DNS配置）会把它清空，清空后又回退到公共 DNS——也就是说，**重置一次就会重新踩回这个坑**。

## 详细分析

**场景说明**：部分服务商的节点入口 IP 是动态下发、分钟级轮换的，客户端必须通过服务商指定的 DoH 才能拿到当前有效记录。订阅 YAML 里通常自带完整的 `dns:` 段（包含 `proxy-server-nameserver: ['https://<服务商DoH域名>/dns-query#DIRECT']`），但「节点列表导入成功」和「这段 DNS 生效了」是两件事，中间隔着一层壳的配置模板。

### 一、症状：为什么是「节点都在，但全部超时」

先把几个现象分开读，它们指向的位置完全不同：

| 现象 | 说明什么 | 不说明什么 |
| --- | --- | --- |
| 节点列表完整、名字和数量都对 | 订阅下载、YAML 解析、`proxies` 段导入都成功 | 不代表节点可用 |
| 延迟测试全是 0 / 超时 | 核心**拨号**失败（测速是真的建连，不是 ping） | 不代表节点被封，也不代表协议不支持 |
| `curl -x` 返回 502 | 代理进程收到了请求，但**出站**没连上 | 不代表规则没命中（规则没命中会走 DIRECT，不会 502） |
| 浏览器/应用全部超时 | 所有流量都卡在同一处 | 不代表 DNS 污染只影响部分域名 |
| 换节点、换协议都没用 | 失败点在所有节点**共有**的环节 | 排除单节点故障、单协议不兼容 |

关键推论：**所有节点同时失效**，说明问题在「所有节点共享的东西」上。节点之间共享的只有三样——代理进程本身、规则/出站配置、以及**节点域名的解析结果**。进程在、规则没改过，剩下的就是解析。

### 二、一次请求的完整链路，断点在哪

```text
局域网客户端
   │  ① DNS 查询被 nat 规则劫持到 mihomo :1053（fake-ip，返回 198.18.x.x）
   ▼
mihomo DNS 模块 ──► 返回假 IP，客户端拿着假 IP 发起连接
   │  ② TCP 被 REDIRECT/TPROXY 到 mihomo 入站
   ▼
入站适配器 ──► Metadata（还原出域名、端口）
   │  ③ 规则匹配 → 选中某个节点（select / url-test 组）
   ▼
出站适配器准备拨号：节点配置里写的是域名，不是 IP
   │  ④ 解析节点域名 ◄── 这里就是本案的断点
   ▼
proxy-server-nameserver ──► 服务商 DoH ──► 当前有效的入口 IP
   │  ⑤ 向入口 IP 的节点端口建 TCP，再做 TLS / 协议握手
   ▼
节点服务器 ──► 目标网站
```

四点值得记住：

- **④ 发生在 ③ 之后、⑤ 之前**，而且**不经过规则匹配**——节点域名是「为了连节点」而解析的，不是用户要访问的域名。所以改规则、换策略组、换节点全都无效。
- ①②③ 都正常时，现象就是「能收请求、能匹配、但拨不出去」，对外表现正是 502。
- ④ 用哪个 DNS 由 `proxy-server-nameserver` 单独决定，和 `nameserver`（普通域名）不是一回事。
- ⑤ 的 TCP/TLS 失败和 ④ 的解析失败，在日志里都表现为 `dial ... timeout`，所以必须单独验证解析结果，不能只看日志。

### 三、排查步骤：每一步排除一类假设

#### 第 1 步：确认核心在跑、节点被加载

```sh
ps w | grep -E 'CrashCore|mihomo' | grep -v grep
curl -s http://127.0.0.1:9999/version        # 控制端口按实际配置替换
curl -s http://127.0.0.1:9999/proxies | head -c 400
```

判据：进程存在、`/version` 返回版本号、`/proxies` 里能看到订阅的节点名。若版本号与你订阅里出现的协议字段不匹配（例如订阅用了新协议而核心是旧版），先怀疑版本，而不是 DNS。

#### 第 2 步：确认失败在出站，而不是入站或规则

```sh
curl -x http://127.0.0.1:7890 -o /dev/null -w '%{http_code}\n' https://www.gstatic.com/generate_204
```

判据：`502` = 核心收到了 CONNECT，但上游拨号失败；`000` = 连核心都没连上（端口/监听问题）；`200/204` = 出站本来就是通的，问题在别处。

#### 第 3 步：三路 DNS 对比（定案的一步）

对**同一个节点域名**分别取答案：

```sh
# A. 路由器当前实际使用的解析链（dnsmasq 或系统 resolver）
nslookup <节点域名> 127.0.0.1
nslookup <节点域名> 223.5.5.5

# B. 服务商指定的 DoH（见下面「DoH 怎么查」）
# C. 另一家公共 DNS
nslookup <节点域名> 1.1.1.1
```

判据：如果 A/C 返回的 IP 与 B 不同，且 B 的结果才是当前有效入口，就基本定案。注意公共 DNS 可能返回**多个** A 记录，也可能返回 CDN 调度结果——重点不是「谁对」，而是「谁能让 ⑤ 握上手」。

#### 第 4 步：对候选 IP 逐个测 TCP

```sh
# BusyBox 的 nc 往往没有 -z/-w：用 timeout 包住，stdin 指到 /dev/null
timeout -t 3 nc <IP> <节点端口> </dev/null; echo "exit=$?"

# 有 openssl 时直接看 TLS 握手（更能区分「端口不通」和「协议不对」）
timeout -t 5 openssl s_client -connect <IP>:<节点端口> -servername <节点域名> </dev/null 2>&1 | head -5

# curl 若带 telnet 协议支持
curl -sv --max-time 5 telnet://<IP>:<节点端口> </dev/null 2>&1 | tail -5
```

判据：服务商 DoH 给出的 IP 能建连，公共 DNS 给出的 IP 全部超时 → 「解析错」被钉死，而不是「端口被封」。如果**所有**候选 IP 都不通，才需要转向端口封锁、IP 被墙、或本地出网问题。

#### 第 5 步：diff 订阅原文与运行配置

```sh
# 订阅原文里的 DNS 关键字段（订阅文件先在本地落一份）
grep -nE 'proxy-server-nameserver|respect-rules|^dns:' /path/to/subscription.yaml

# ShellCrash 最终生成的运行配置
grep -nE 'default-nameserver|direct-nameserver|proxy-server-nameserver|respect-rules|nameserver-policy|^ *nameserver:' /tmp/ShellCrash/config.yaml
```

判据：订阅里写的是服务商 DoH，运行配置里却是公共 IP —— 直接看到「被换掉」这件事，同时把责任定位到「壳的模板层」，而不是订阅或核心。

> **提取 YAML 片段不要用行号窗口**。DNS 段里 `fake-ip-filter` 可能有几十上百行，用 `sed -n 'start,endp'` 很容易把后面的字段挤出窗口，看起来像「字段根本不存在」。**按字段名 grep**。

#### DoH 怎么查（RFC 8484）

DoH 不是「访问一个返回 JSON 的网址」，而是把 DNS 报文原样塞进 HTTPS：

- **POST**：body 是原始 DNS 报文，`content-type: application/dns-message`
- **GET**：`?dns=<base64url(原始报文)>`，base64url 去掉 `=` 填充
- 响应类型是 `application/dns-message`，**不是** JSON

有 `dig`（BIND 9.18+）时最省事：

```sh
dig @dns.google +https example.com A
dig @dns.google +https example.com A +short
```

没有 dig 时用 Python 标准库（把 `DOH_HOST` 换成服务商 DoH 的主机名即可）：

```python
import base64, http.client, struct

DOH_HOST = "dns.google"          # 服务商 DoH 主机名，不带 https://
NAME, QTYPE = "example.com", 1   # 1 = A

def build_query(name):
    header = struct.pack("!HHHHHH", 0, 0x0100, 1, 0, 0, 0)  # ID=0, RD=1
    qname = b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\x00"
    return header + qname + struct.pack("!HH", QTYPE, 1)

def parse_a(msg):
    ancount = struct.unpack("!H", msg[6:8])[0]
    i = 12
    while msg[i]:                 # 跳过查询名
        i += msg[i] + 1
    i += 5                        # QTYPE + QCLASS
    out = []
    for _ in range(ancount):
        if msg[i] & 0xC0 == 0xC0: # 压缩指针
            i += 2
        else:
            while msg[i]:
                i += msg[i] + 1
            i += 1
        rtype, _cls, ttl, rdlen = struct.unpack("!HHIH", msg[i:i + 10])
        i += 10
        rdata, i = msg[i:i + rdlen], i + rdlen
        if rtype == 1:
            out.append((".".join(map(str, rdata)), ttl))
    return out

q = build_query(NAME)
conn = http.client.HTTPSConnection(DOH_HOST, timeout=10)
conn.request("POST", "/dns-query", q, {
    "content-type": "application/dns-message",
    "accept": "application/dns-message",
})
resp = conn.getresponse()
print(resp.status, resp.getheader("content-type"))
print(parse_a(resp.read()))       # [('1.2.3.4', 60), ...]
```

几个实测会遇到的点：

| 现象 | 原因 |
| --- | --- |
| 请求 `?name=x&type=A` 返回 **302** | 那是 DoH 的 JSON API 形态，不支持就问到了别处；改用 RFC 8484 的 `?dns=` 或 POST |
| `400 Bad Request` | base64 未用 **urlsafe** 变体，或没去掉 `=` 填充 |
| 返回的 IP 和 `nslookup` 不一样 | 正常，正是要对比的东西；顺便看 TTL，短 TTL 说明记录在频繁轮换 |
| TLS 报证书/SNI 错 | 查询要按主机名连（SNI 正确），不能拿 IP 直连还指望证书匹配 |

### 四、机制一：ShellCrash 怎么生成 `dns:` 段

这一层是本案的核心。ShellCrash 不是「合并」订阅配置，而是**拆开重建**。

#### 1. 订阅里只取白名单段

`starts/clash_modify.sh` 顶部定义了要从订阅里保留的顶层键：

```sh
yaml_char='proxies proxy-groups proxy-providers rules rule-providers sub-rules listeners'
```

`dns` 不在这个列表里。所以无论订阅里的 `dns:` 写得多完整，**在进入运行配置之前就被丢掉了**——这就是公告里说的「客户端覆写」的真身：不是改了你的 DNS，而是根本没读。

#### 2. 默认值从哪来

`libs/get_config.sh`（启动时被 source）给所有变量兜底：

| 变量 | 默认值 | 最终写到哪 |
| --- | --- | --- |
| `dns_nameserver` | `223.5.5.5, 1.2.4.8`（若 `127.0.0.1:53` 在监听，说明本地有 dnsmasq，则改为 `127.0.0.1`） | `direct-nameserver`、`nameserver-policy` |
| `dns_fallback` | `1.1.1.1, 8.8.8.8` | `nameserver`（当 `dns_protect=ON`） |
| `dns_resolver` | `223.5.5.5, 2400:3200::1` | `default-nameserver` |
| `dns_proxy_server` | **`$dns_resolver`** | `proxy-server-nameserver` |

最后一行是本案的根：`dns_proxy_server` 不写，不是「空」，而是**等于公共 DNS**。所以「我没设置过」和「设置成了 223.5.5.5」在生成结果上完全一样。

```sh
[ -z "$dns_proxy_server" ] && dns_proxy_server="$dns_resolver"
```

#### 3. 生成的 DNS 段长什么样

`prepare_clash_base_config()` 在 `$TMPDIR/dns.yaml` 里写模板（`dns_mod=mix` 时）：

```yaml
dns:
  enable: true
  listen: :1053
  use-hosts: true
  ipv6: true
  default-nameserver: [ 223.5.5.5, 2400:3200::1 ]     # 引导用，必须是纯 IP
  direct-nameserver: [ 223.5.5.5, 1.2.4.8 ]           # 直连出口域名的解析
  enhanced-mode: fake-ip
  fake-ip-range: 198.18.0.0/15
  fake-ip-range6: fc00::/16
  fake-ip-filter:
    - 'rule-set:cn'                                   # 国内域名不用假 IP
  respect-rules: true
  nameserver-policy: {'rule-set:cn': [ 223.5.5.5, 1.2.4.8 ]}
  proxy-server-nameserver : [ 223.5.5.5, 2400:3200::1 ] # ← 被换掉的就是这一行
  nameserver: [ 1.1.1.1, 8.8.8.8 ]
```

（地址为默认值，实际以 `grep` 生成文件为准。）

#### 4. 不同 `dns_mod` 生成的东西不一样

| `dns_mod` | 菜单叫法 | 是否生成 `proxy-server-nameserver` | fake-ip 例外 |
| --- | --- | --- | --- |
| `mix` | MIX | **是** | 读 `fake_ip_filter` 列表 + `rule-set:cn` |
| `route` | Route | **是** | 统一 `'+.*'`（全量 fake-ip） |
| `redir_host` | Redir | **否**（只写 `nameserver`） | 不使用 fake-ip |

这解释了一个很常见的困惑：**在 Redir 模式下改 `dns_proxy_server` 完全无效**，因为那一行压根不会生成，节点域名走的是 `nameserver`。改完没效果时，先确认 `dns_mod` 是 `mix` 还是 `route`。

#### 5. 三个「改配置」的位置，只有一个是对的

| 位置 | 生命周期 | 能不能解决本案 |
| --- | --- | --- |
| `$CRASHDIR/configs/ShellCrash.cfg`（`dns_proxy_server`） | 持久，启动时读取 | **能**，且是正解 |
| `/tmp/ShellCrash/config.yaml`（运行配置） | 每次启动/更新订阅都被整份重建 | 改了也会被覆盖 |
| `$CRASHDIR/yamls/user.yaml`（顶层 `dns:`） | 持久；一旦存在，ShellCrash **跳过整个 dns 段生成** | 能，但从此要自己维护全部 DNS 字段 |

`user.yaml` 的判定逻辑是 `grep '^dns:'`——只要你在里面写了一个顶格（第 0 列）的 `dns:`，ShellCrash 就不再生成 `dns.yaml`。这是高级用法，也是排错时的干扰源：**如果 cfg 里明明设了却始终不生效，先看 `user.yaml` 是不是把整段接管了**。

另外两个相关细节：

- **合并顺序**是 `set.yaml`（端口等）→ `dns.yaml` → `hosts` → `user.yaml` → `others.yaml` → 额外段，最后 `config.yaml`。`user.yaml` 与 `set.yaml` 的同名顶层键会被去重并优先用 `user.yaml`。
- 生成后会跑一次 `CrashCore -t` 校验；**校验失败会回退到基础配置启动**，并把错误写进日志和 `error.yaml`。所以手写 DNS 段写错时，看到的可能是「配置没生效」，而不是「启动失败」。

#### 6. `setconfig` 怎么改文件

```sh
setconfig() {
    [ -z "$3" ] && configpath="$CRASHDIR"/configs/ShellCrash.cfg || configpath="${3}"
    sed -i "/^${1}=.*/d" "$configpath"
    printf '%s=%s\n' "$1" "$2" >>"$configpath"
}
```

先删同名前缀行，再追加一行。两个推论：

- 手改 cfg 时用「删掉旧行 + 追加新行」，不要指望原地替换格式；
- 值里有 `#` 时，ShellCrash 用**单引号**包住整个值（`dns_proxy_server='https://.../dns-query#DIRECT'`）。引号的作用是让含空格的值（多个 DNS 用逗号隔开）不被拆开；`#` 夹在词中间时不会被 shell 或 YAML 当注释，**但 `#` 前多一个空格就会被 YAML 当注释**，flow 序列会直接解析失败。

### 五、机制二：mihomo 里几个 DNS 字段各管什么

`dns:` 段不是「一个 DNS」，而是按用途拆开的几组解析器：

| 字段 | 管什么 | 本案中的角色 |
| --- | --- | --- |
| `default-nameserver` | **引导 DNS**：解析 DNS 服务器自己的域名 | 必须是纯 IP（或 IP 字面量的 DoH），否则递归成死循环 |
| `nameserver` | 普通域名的默认解析器 | 可以有 DoH/DoT，可以走代理 |
| `nameserver-policy` | 按域名/规则集指定解析器，优先于 `nameserver` | `mix` 模式下国内域名走 `dns_nameserver` |
| `direct-nameserver` | 走 DIRECT 出口的域名用哪个解析器 | 避免直连域名也走代理查询 |
| `proxy-server-nameserver` | **只解析代理节点的 server 域名** | 本案唯一需要改的字段 |
| `respect-rules` | DNS 查询本身也遵守分流规则 | 开启后需配 `proxy-server-nameserver`，否则「解析节点域名 → 要经节点 → 又要先解析节点域名」循环 |

#### 解析顺序（谁先谁后）

```text
① 要连节点 a.example.com
        │
        ▼
② proxy-server-nameserver = https://doh.example/dns-query#DIRECT
        │  这是 DoH，主机名 doh.example 本身也要解析
        ▼
③ default-nameserver（纯 IP，如 223.5.5.5）解析 doh.example → DoH 服务器 IP
        │
        ▼
④ 按 #DIRECT 的指示，DoH 查询直连发出（不经过任何代理）
        │
        ▼
⑤ 得到节点入口 IP → 拨号 → TLS/协议握手
```

三个容易混的点：

- **`#DIRECT` 不是 URL 的一部分**，是 mihomo 的出口标记，意思是「查询这个 DNS 服务器时走 DIRECT」。写成 `#RULES` 则表示遵守分流规则；写某个策略组名字则走该组。
- **`default-nameserver` 必须能脱离 DNS 工作**。它一旦写成域名，就要靠别人解析它，循环。文档里明确要求这一项是 IP。
- **`respect-rules: true` 与 `proxy-server-nameserver` 是配套的**：前者让 DNS 流量也进规则，后者保证「为连节点而做的解析」不会反过来依赖节点。

#### 为什么只改 `proxy-server-nameserver` 就够

普通域名走 `nameserver` / `nameserver-policy`，公共 DNS 解析它们没有问题；只有**节点入口域名**由服务商调度，必须问服务商。把这一项换回服务商 DoH，其余解析路径不动，副作用最小。

### 六、修复：三种粒度

#### 方案 A：菜单（推荐，避免手改格式）

```text
主菜单 2) 设置
  └─ 2) DNS设置（当前模式显示 mix / route / redir_host）
       └─ 9) 修改DNS服务器
            ├─ 1) 修改DIRECT-DNS
            ├─ 2) 修改PROXY-DNS（该DNS查询会经过节点）
            ├─ 3) 修改DEFAULT-DNS（必须是IP，用于解析其他DNS）
            ├─ 4) 修改PROXY-SERVER-DNS  ← 选这个
            ├─ 5) 自动加密DNS
            └─ 9) 重置默认DNS配置
```

输入形如：

```text
https://<服务商DoH域名>/dns-query#DIRECT
```

**菜单文案有误导**：`4)` 的说明写着「必须是IP」，但实际实现只是把输入字符串（把 `|` 换成 `, `）原样写进 `dns_proxy_server`，再拼到 `proxy-server-nameserver: [ ... ]` 里。mihomo 的这个字段支持 DoH URL，所以填域名完全可行——本案就是这么修好的。真正「必须是 IP」的是 `3)` 的 `default-nameserver`。

多个 DNS 用 `|` 分隔（菜单把 `|` 转成 `, `），例如 `https://a/dns-query|https://b/dns-query`。

#### 方案 B：直接改 cfg（脚本化、可批量）

```sh
CFG="${CRASHDIR:-/data/ShellCrash}/configs/ShellCrash.cfg"
DOH='https://<服务商DoH域名>/dns-query#DIRECT'

# 1. 备份
cp -a "$CFG" "$CFG.bak-$(date +%Y%m%d-%H%M%S)"

# 2. 删旧值 + 追加新值（与 setconfig 行为一致；整体用单引号，多个 DNS 的空格才不会被拆分）
grep -v '^dns_proxy_server=' "$CFG" > /tmp/cfg.tmp
printf "dns_proxy_server='%s'\n" "$DOH" >> /tmp/cfg.tmp
mv /tmp/cfg.tmp "$CFG"

# 3. 重新生成配置并重启
"${CRASHDIR:-/data/ShellCrash}/start.sh restart"

# 4. 确认生成结果
grep -n 'proxy-server-nameserver' /tmp/ShellCrash/config.yaml
```

第 4 步期望看到：

```yaml
  proxy-server-nameserver : [ https://<服务商DoH域名>/dns-query#DIRECT ]
```

如果看到的是下面几种，就是写错了：

| 生成结果 | 问题 |
| --- | --- |
| `[ 223.5.5.5, 2400:3200::1 ]` | cfg 没写进去，或 `dns_mod=redir_host` 根本不生成该行 |
| `[ https://.../dns-query ]` | `#DIRECT` 丢了：输入时只复制到 `dns-query`，或 cfg 里 `#` 前多了空格被 YAML 当注释（后者通常整行解析失败） |
| `[ https://.../dns-query #DIRECT ]` | `#` 前多了空格，YAML 把后半截当注释 |
| 整行不存在 | `user.yaml` 里有顶格 `dns:`，ShellCrash 跳过了生成 |

#### 方案 C：`user.yaml` 接管整段 DNS（高级）

把完整 `dns:` 段写进 `$CRASHDIR/yamls/user.yaml`，ShellCrash 就不再生成 `dns.yaml`：

```yaml
dns:
  enable: true
  listen: :1053
  ipv6: true
  default-nameserver: [ 223.5.5.5 ]
  enhanced-mode: fake-ip
  fake-ip-range: 198.18.0.0/15
  respect-rules: true
  proxy-server-nameserver: [ 'https://<服务商DoH域名>/dns-query#DIRECT' ]
  nameserver: [ 'https://dns.alidns.com/dns-query', 'https://doh.pub/dns-query' ]
  nameserver-policy:
    'rule-set:cn': [ 'https://dns.alidns.com/dns-query' ]
```

代价：DNS 的全部字段从此由你负责，服务商换了 DoH、ShellCrash 调整了默认字段，都不会自动跟。**只在确实需要精细控制时用**。

**从订阅逐字拷贝 `dns:` 块时必补 `listen: :1053`**（2026-10-24 实战踩坑）：服务商配置里的 `dns:` 块通常**不写 `listen` 字段**，`-t` 校验也不报错；但 ShellCrash 已把本机 53 端口重定向到内核 ：1053，缺监听就是**整机 DNS 黑洞**——连国内域名一起解析失败，透明代理模式还会把远程 SSH 掉线。症状判别（`ss -lnup` / `getent` / `curl --resolve` 三连）与完整接管步骤见：[ShellCrash 用 user.yaml 接管订阅自带 DNS 的实操](./2026-10-24-ShellCrash保留机场订阅自带DNS的方法-防阻断调整后节点全超时的修复.md)

### 七、验证：从配置到真机，五层

| 层 | 命令 | 期望 |
| --- | --- | --- |
| 配置 | `grep proxy-server-nameserver /tmp/ShellCrash/config.yaml` | 是服务商 DoH，`#DIRECT` 在 |
| 核心 | `curl -s 'http://127.0.0.1:9999/proxies/<节点名>/delay?timeout=8000&url=http://www.gstatic.com/generate_204'` | `{"delay": 16}` 之类，不再是 0 |
| 路由器本地 | `curl -x http://127.0.0.1:7890 -o /dev/null -w '%{http_code}\n' https://www.youtube.com` | 200 |
| 出口 IP | `curl -x http://127.0.0.1:7890 -s https://api.ipify.org` | 代理出口 IP，不是宽带出口 |
| 局域网真机 | 一台**没配任何代理**的设备直接访问被墙站点 | 能打开；首次可能慢（选节点 + 握手），重复几次看稳定 |
| 重启后 | 重启路由器再重复上面两条 | 仍通过，说明自启链完整 |

延迟 API 的 URL 参数里 `url` 是要访问的探测地址，`timeout` 是毫秒。返回 0 或报错时，先看核心日志里的 `dial` 行——那里会写是解析失败、连接超时还是 TLS 失败，三者修法完全不同。

### 八、持久化：为什么改 cfg 能活过重启和升级

三条链路要同时成立：

1. **文件在持久分区**。`$CRASHDIR` 常见为 `/data/ShellCrash` 或 `/usr/share/ShellCrash`；先确认它不在 tmpfs 上：

   ```sh
   echo "${CRASHDIR:-/data/ShellCrash}"
   mount | grep -E ' /data | /overlay '
   df -h "${CRASHDIR:-/data/ShellCrash}"
   ```

   若 `$CRASHDIR` 落在 `tmpfs` 或只在 `squashfs`（只读）上，重启必丢——需要改成安装到持久分区，或把配置目录单独挂出来。

2. **开机自启链在**。`/etc/rc.d/S99shellcrash` 指向启动脚本；`/etc/profile` 里通常有 `CRASHDIR=` 的导出：

   ```sh
   ls -l /etc/rc.d/ | grep -i shellcrash
   grep -n CRASHDIR /etc/profile
   ```

3. **启动时重新生成配置**。每次启动都会 source `get_config.sh`、读 cfg、重建 `config.yaml`，所以改 cfg 才是「源」，改 `config.yaml` 只是改「产物」。

升级 ShellCrash 一般只替换脚本和内核，`configs/` 保留；但**菜单里的 `9) 重置默认DNS配置` 会清空 `dns_proxy_server`**（写空值），下次启动又回退到公共 DNS。这不是升级导致的，是重置导致的。

### 九、坑与误判清单

| # | 坑 | 表现 | 正确做法 |
| --- | --- | --- | --- |
| 1 | 用行号窗口截 DNS 段 | 误以为字段不存在 | 按字段名 `grep` |
| 2 | 以为「没设置」就是空 | 实际默认等于公共 DNS | 看 `get_config.sh` 的兜底，或直接 grep 生成文件 |
| 3 | 菜单说 PROXY-SERVER-DNS「必须是IP」 | 以为不能填 DoH | 该字段支持 DoH URL，真正的 IP 限制在 DEFAULT-DNS |
| 4 | 改了运行配置 `config.yaml` | 重启/更新订阅后失效 | 改 `ShellCrash.cfg`，或 `user.yaml` |
| 5 | `#DIRECT` 前多了空格 | YAML 把后半截当注释，整行解析失败或后缀丢失 | 保持 `dns-query#DIRECT` 紧贴；cfg 值整体用单引号 |
| 6 | 改完没重启 | 运行配置还是旧的 | `start.sh restart` 后 grep 生成文件确认 |
| 7 | `dns_mod=redir_host` | 设了也不生成该字段 | 切到 mix/route，或改写 `nameserver` |
| 8 | 把 DoH JSON API 的 302 当故障 | 以为 DoH 不可用 | 用 RFC 8484 的 POST 或 `?dns=` |
| 9 | 拿 GNU 工具习惯上 BusyBox | `nc -z`、`timeout 3`、`grep --include` 全报错 | 用 `timeout -t`、`</dev/null`、逐个文件 grep |
| 10 | 面板测速 0 就判节点被封 | 换节点无用，白折腾 | 先按「所有节点共有环节」找解析 |
| 11 | 忘了检查系统时间 | TLS 握手失败，看起来也像节点坏 | `date -u`、`ntp` 同步状态 |

### 十、服务商为什么非要指定自己的 DoH

理解这一层，才知道「保留订阅 DNS」不是免责声明。

入口 IP 是消耗品：被封、被限速、被按流量特征识别，都要换。服务商不能让用户写死 IP，于是用「域名 + 分钟级轮换的入口记录」：客户端只认域名，换 IP 只改 DNS。代价是客户端**必须拿到当前有效的解析结果**。

| 专属 DoH 的作用 | 机制 | 公共 DNS 的差距 |
| --- | --- | --- |
| 抗污染 | 查询走 443/TLS，应答加密，中间设备无法注入伪造记录 | 明文 UDP/53 可被抢先应答 |
| 支持快速轮换 | 记录 TTL 很短，服务商可分钟级切换入口 | 递归 DNS 可能缓存旧记录，或解析失败时返回 stale 数据 |
| 按来源调度 | DoH 能看到查询来源，返回就近/同线路入口 | 递归出口位置与用户不一致，可能给到跨网入口 |
| 隐藏入口、降低扫描 | 入口只在应答里出现 | IP 在订阅与转换站里传播，容易被爬走批量探测 |
| 可观测、可限速 | 按来源统计与封禁 | 谁都能查，无法区分客户与扫描器 |

所以订阅里的 `proxy-server-nameserver` 是这套架构的开关。一旦被壳替换成公共 DNS，第一步解析就错，后面 TCP/TLS/协议参数再对也没用——这就是本案的全貌。

### 十一、换个壳、换个协议，这套排查还成立吗

成立。把「ShellCrash 的变量名」替换成对应客户端的配置项即可，判断顺序不变：

1. **先分清是哪一层**：内核 / 壳 / 订阅；改错层等于没改。
2. **所有节点同时挂** → 找共有环节：进程、配置生成、节点域名解析。
3. **502 或 dial timeout** → 出站问题，不是规则问题。
4. **单独验证节点域名的解析**：用服务商 DoH、公共 DNS、本地解析三路对比，再对候选 IP 测 TCP。
5. **看生成后的运行配置**，不看订阅原文，也不看你以为写进去的值。
6. **确认配置来源是持久的**：tmpfs 上的修改撑不过重启。
7. **重启后再验一遍**：能复现的修复才算修复。

## 实测记录

2026-10-22，OpenWrt 系固件，ShellCrash + mihomo v1.19.17：

**修复前**

- 订阅导入成功，节点数量完整；控制 API `/proxies` 能看到全部节点
- 所有节点 delay 为 0；`curl -x` 访问 HTTPS 返回 502
- 同一节点域名：本地解析与公共 DNS 返回 `A.A.A.A` 段内的入口 IP，服务商 DoH 返回 `B.B.B.B` 段内的另一个 IP
- TCP 测试：`B.B.B.B` 的节点端口可建连；`A.A.A.A` 的两个候选 IP 均超时
- 运行配置里 `proxy-server-nameserver : [ 223.5.5.5, 2400:3200::1 ]`

**修复后**

- 运行配置变为 `proxy-server-nameserver : [ https://<服务商DoH域名>/dns-query#DIRECT ]`
- 节点延迟 16–237 ms（同一策略组内不同节点）
- 路由器本地 `curl -x` 返回 200；出口 IP 变为代理出口
- 局域网内一台未配置任何代理的设备可直接访问 YouTube / X，出口 IP 与上面一致
- 面板域名返回 302（正常跳转），不是超时
- 重启路由器后重复上述验证，结果不变；`/data` 为可写 UBIFS 分区，`/etc/rc.d/S99shellcrash` 存在，`/etc/profile` 中 `CRASHDIR` 指向 `/data/ShellCrash`

## 参考资料

- mihomo DNS 配置文档（`proxy-server-nameserver`、`respect-rules`、`default-nameserver`）：https://wiki.metacubex.one/config/dns/
- ShellCrash 源码：`scripts/libs/get_config.sh`（默认值）、`scripts/starts/clash_modify.sh`（DNS 段生成与配置合并）、`scripts/menus/dns.sh`（菜单与 `setconfig` 调用）、`scripts/libs/set_config.sh`：https://github.com/juewuy/ShellCrash
- RFC 8484（DoH wire format，`?dns=` base64url、`application/dns-message`）：https://www.rfc-editor.org/rfc/rfc8484
- BIND `dig` 手册（`+https`）：https://bind9.readthedocs.io/en/latest/manpages.html
- 同设备上的完整落地（自启持久化、自定义 `dns.json` 覆盖生成段落、节点固定、内存与吞吐实测）：[小米路由器 ShellCrash 长期落地](./2026-10-25-小米路由器ShellCrash长期落地-ramfs下自启持久化与开机crontab被清空及全量节点固定与本地Web面板.md)
- 相关笔记：[telnet 命令介绍](../../network/2026-10-08-telnet-命令介绍.md)（测 TCP 连通的老牌手段）、[DNS A 与 AAAA 记录](../../network/2026-09-29-DNS-A与AAAA记录详解.md)（多答案、TTL 与解析差异的背景）、[mihomo 内核源码导读](./2026-10-22-mihomo内核源码导读-从启动到一条连接走完.md)（DNS、规则、出站拨号在内核里的位置）、[Clash 学习实验区](./2026-10-22-Clash学习实验区-目录约定与最小教学代理.md)
