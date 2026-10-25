---
title: ShellCrash 用 user.yaml 接管订阅自带 DNS 的实操——机场防阻断调整后的修复步骤与必补的 listen 行
date: 2026-10-24
category: tech/proxy/clash
tags: [ShellCrash, DNS, user.yaml, proxy-server-nameserver, DoH, 排错, nftables]
status: done
---

# ShellCrash 用 user.yaml 接管订阅自带 DNS 的实操——机场防阻断调整后的修复步骤与必补的 listen 行

## 问题

机场调整防阻断策略并发公告：节点域名必须由机场**自带的 DoH**（写在订阅配置的 `proxy-server-nameserver`）解析，要求客户端**保留订阅自带的 DNS**、勿用第三方订阅转换、更新订阅后再启动。此时客户端上会被两层问题先后拦住：

1. **节点全部超时、延迟测不出**——根因和修法见[前一篇](./2026-10-22-ShellCrash-DNS覆写覆盖订阅DNS-节点全部超时的排查与修复.md)：ShellCrash 从订阅只取白名单段，订阅 `dns:` 被丢弃，`proxy-server-nameserver` 回退到公共 DNS。
2. **照「保留 DNS」的字面意思把订阅的 `dns:` 块搬进 `user.yaml` 后，整台机器域名解析全部失败**（透明代理模式下连 SSH 都掉线）——这是前一篇没覆盖的新坑：**机场配置的 `dns:` 块通常不写 `listen:`**，而 ShellCrash 的 DNS 劫持链依赖它。

这篇只讲第 2 层：**user.yaml 接管整段 DNS 的正确步骤，以及必须补的那一行**。

## 结论

`user.yaml` 里放一个顶格 `dns:` 块，ShellCrash 就跳过自己的 dns 段生成（这是官方的「不覆写 DNS」通道）。但从机场订阅里**逐字拷贝** `dns:` 块进来还不够，必须再补一行：

```yaml
dns:
  listen: :1053        # ← 机场配置不写它，缺了就是整机 DNS 黑洞
  ...（机场 dns 块的其余字段原样保留）
```

原因：ShellCrash 的透明代理模型对 DNS 有三环节假设——改 `/etc/resolv.conf` 指 `127.0.0.1`、防火墙把 53 端口重定向到内核的 ：1053、内核 `dns.listen` 真的监听 ：1053。第三环节由配置里的 `listen:` 字段决定，机场给的 dns 块恰好不写它（机场预期用户用标准客户端，DNS 由客户端默认值兜着；ShellCrash 的 Shell 层不会帮你补）。三环缺一，`getent` / `curl` 全部失败，而且**连国内域名一起坏**。

## 详细分析

### 1、完整操作步骤（四步，可照抄）

```sh
CRASHDIR=/etc/ShellCrash   # Debian/Kali 常见为 /etc/ShellCrash，OpenWrt 常见为 /data/ShellCrash

# ① 备份现有的 user.yaml（迁移 clue：此前若设置过其它项，别直接覆盖）
cp -a "$CRASHDIR/yamls/user.yaml" "$CRASHDIR/yamls/user.yaml.pre$(date +%m%d)"

# ② 更新订阅本体——必须带 clash 系 UA，否则拿到的是 HTML 挡板页而非 YAML
curl -sL -A 'clash.meta' '<订阅链接>' -o "$CRASHDIR/yamls/config.yaml"

# ③ 把订阅的 dns: 块（含到下一个顶层键之前的所有行）写进 user.yaml，然后补 listen
#    dns: 块顶格写入；listen 行手写在 dns: 下一层即可
sed -n '/^dns:/,/^[a-z]/p' "$CRASHDIR/yamls/config.yaml" | head -n -1 \
  > "$CRASHDIR/yamls/user.yaml"
sed -i '/^dns:/a\  listen: :1053' "$CRASHDIR/yamls/user.yaml"

# ④ 校验 + 重启 + 验证（校验失败会回退基础配置启动，问题会被掩盖，先看 -t 输出）
"$CRASHDIR"/CrashCore -t -d "$CRASHDIR" -f /tmp/ShellCrash/config.yaml
"$CRASHDIR"/start.sh restart
grep -c 'proxy-server-nameserver' /tmp/ShellCrash/config.yaml   # >0 = 机场 DoH 已进运行配置
```

第 ③ 步的 `sed -n '/^dns:/,/^[a-z]/p'` 取「从顶格 `dns:` 到下一个顶格键之前」的区间；`head -n -1` 去掉最后那个不属于 dns 块的顶格行。写进 `user.yaml` 后**不要剪切粘贴进终端**（缩进容易丢），文件落盘再用。

第 ④ 步的确认点：`proxy-server-nameserver` 应原样保留机场 DoH（含 `#DIRECT` 后缀），`nameserver` / `fallback` 也应是机场给的值——拿生成的 `user.yaml` 与[前一篇的字段语义表](./2026-10-22-ShellCrash-DNS覆写覆盖订阅DNS-节点全部超时的排查与修复.md)对照检查一遍再重启。

### 2、为什么缺 `listen: :1053` 是黑洞而不是「没效果」

机器上的解析链变成这样（以 nftables、`firewall_area=2` 本机代理为例）：

```text
应用发起 DNS ──► /etc/resolv.conf 指 127.0.0.1   ← ShellCrash 启动时改的（带 #shellcrash-dns-repair 标记）
                    │
                    ▼
            本机 53 端口 ──nft redirect──► 内核 :1053   ← 劫持规则只管转
                    │
                    ▼
            :1053 有没有人听？    ← 只由 user.yaml 里的 dns.listen 决定
                    │
              ┌─ 有 ──► fake-ip 正常返回 198.18.x.x ──► 一切照旧
              └─ 无 ──► 查询黑洞：所有域名（含国内）全部超时
```

前两环节是 ShellCrash 自动做的（`fw_start.sh` / nft 规则，启动即生效），所以**问题被推迟到第三环节**：配置校验 `-t` 也不报错（缺 `listen` 是合法 YAML、也是合法 mihomo 配置），只有正式启动后 `ss -lnup | grep 1053` 才能看出没人监听。

判别三连（区分「DNS 死」和「出口死」）：

```sh
ss -lnup | grep 1053                        # 空 = 白洞，内核不监听 ← 本案病根
getent ahostsv4 www.baidu.com               # 失败 = 系统解析路径断了
curl -s -o /dev/null -w '%{http_code}\n' \
     --resolve www.baidu.com:443:110.242.68.3 https://www.baidu.com   # 200 = 出口没坏，坏点钉死在 DNS
```

第三条用指定 IP 绕开解析，返回 200 就能钉死「只有 DNS 层坏」——配合前两条的空输出，结论唯一。这个顺序也适用于路由器（OpenWrt + iptables）场景，只是 `ss` 在 BusyBox 上可能要换 `netstat -lnup`。

### 3、修复完成后逐层验证（Debian/Kali + nftables 实测路径）

| 层 | 命令 | 期望 |
| --- | --- | --- |
| 服务 | `systemctl is-active shellcrash` | active |
| 进程 | `systemctl status shellcrash` 看到 ExecStartPre/Post 都成功 | 无 failed 状态 |
| 监听 | `ss -lnup 2>/dev/null \| grep 1053` | 内核进程在听 |
| 解析 | `getent ahostsv4 www.google.com` | 返回 198.18.x.x（fake-ip 工作） |
| 出站 | `curl -s -o /dev/null -w '%{http_code}\n' https://www.google.com/generate_204` | 204 |
| 国内 | `curl -s -o /dev/null -w '%{http_code}\n' https://www.baidu.com` | 200 |
| 节点 | `curl -s 'http://127.0.0.1:9999/proxies/<组名>/delay?timeout=5000&url=http://www.gstatic.com/generate_204'`（带 `authentication` 凭证，见下） | `{"delay":...}` 非 0 |

控制面若开了 Basic 认证（mihomo 配置的 `authentication: ["user:pass"]`），curl 控制 API 时要加 `-U 'user:pass'`——本地透明代理路径不需要凭证，只有显式打 :9999 / 混合端口才要。报 407 别当成节点坏了。

另外透明代理 + 远程 SSH 的注意点：修复过程中内核起停会让本机出网短暂中断，**通过这台机器代理上网的远程会话会掉**。排除过程中用串口/物理终端，或者确保 `DIRECT` 规则覆盖 SSH 源地址，不要靠反复 SSH 重连排错。

### 4、重启不丢配置：持久化点位对照

直接改 `/tmp/ShellCrash/config.yaml` 会被每次启动重新生成覆盖。持久化位置对照（与前一篇的「三个改配置位置」互补）：

| 位置 | 用途 | 覆盖时机 |
| --- | --- | --- |
| `yamls/user.yaml` | dns 段接管、log-level、自定义全局键 | 不会被自动生成覆盖 |
| `yamls/config.yaml` | 从机场拉回来的订阅完整配置 | 每次「更新订阅」覆盖 |
| `configs/ShellCrash.cfg` | ShellCrash 自己的开关（含 `dns_proxy_server=`、`ipv6_dns=` 等） | 菜单/`setconfig` 写这里 |
| `starts/clash_modify.sh` | 生成模板本身 | ShellCrash 升级会覆盖；改模板前备份 `.bak-YYYYMMDD` |

选型：只想改 `proxy-server-nameserver` 一个字段 → 用 cfg 的 `dns_proxy_server`（菜单 `2→2→9→4`）最省事；想要机场 dns 块**整体生效**（nameserver / fallback / fake-ip-filter 都照机场的来）→ 才用本篇的 `user.yaml` 接管，且**要自己维护**：机场换 DoH 域名、更新订阅都不会自动同步进来，`user.yaml` 里的 dns 块要跟着机场公告再次手改。

## 参考资料

- 通用机制、菜单 / cfg 修法、验证五层与坑清单：[ShellCrash DNS 覆写覆盖订阅 DNS](./2026-10-22-ShellCrash-DNS覆写覆盖订阅DNS-节点全部超时的排查与修复.md)
- mihomo DNS 字段语义（`proxy-server-nameserver`、`respect-rules`）：https://wiki.metacubex.one/config/dns/
- ShellCrash 源码（user.yaml 判定、配置合并顺序）：https://github.com/juewuy/ShellCrash （`starts/clash_modify.sh` 的 `grep '^dns:'` 判断）
- 内核侧 DNS / 规则模块在 mihomo 里的位置：[mihomo 内核源码导读](./2026-10-22-mihomo内核源码导读-从启动到一条连接走完.md)
- 第三条路线（不接管 YAML，直接覆盖生成的 `dns.json`）与整机落地：[小米路由器 ShellCrash 长期落地](./2026-10-25-小米路由器ShellCrash长期落地-ramfs下自启持久化与开机crontab被清空及全量节点固定与本地Web面板.md)
