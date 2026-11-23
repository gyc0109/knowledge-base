---
title: 小米路由器 ShellCrash 长期落地——ramfs 下的自启持久化、开机 crontab 被清空、全量节点固定到可用中继、国内站时快时慢的 DNS 分流修复、断电重启后的出站自环、一次失败就锁死自启的 .start_error 与本地 Web 面板
date: 2026-10-25
category: tech/proxy/clash
tags: [ShellCrash, sing-box, OpenWrt, 小米路由器, 透明代理, 自启, crontab, ramfs, DNS劫持, trojan, GOMEMLIMIT, yacd, 小内存, rule_set, geosite-cn, DNS分流, 出站自环, gid, procd, start_error, 配置损坏, 自愈]
status: done
---

# 小米路由器 ShellCrash 长期落地——ramfs 下的自启持久化、开机 crontab 被清空、全量节点固定到可用中继、国内站时快时慢的 DNS 分流修复、断电重启后的出站自环、一次失败就锁死自启的 .start_error 与本地 Web 面板

## 问题

在**内存 178 MB、无 swap、`/etc` 是 ramfs** 的老款小米路由器上，用 ShellCrash + sing-box 内核做 LAN 透明代理，目标不是「能跑通」而是「长期无人值守地跑」：

1. 断电重启后自动生效，不需要登进去手动 `start`；
2. 不出现 OOM（这条是硬要求，不是尽量）；
3. 能通过网页切换节点，不依赖命令行；
4. 尽量用满订阅里的全部节点，而不是只留三个手工挑的。

按这个标准落地时，九个问题**各自独立**地冒出来，任何一个没解决都会让「长期可用」不成立（第 7 条是上线运行一段时间后才浮现的，第 8、9 条只在断电重启后出现）：

| # | 现象 | 表面归因（错） | 实际根因 |
| --- | --- | --- | --- |
| 1 | 重启后 ShellCrash 不自启 | 「procd 没装好」 | `/etc` 是 ramfs，`/etc/rc.d` 符号链接每次启动重建时消失 |
| 2 | 开机后 `crontab -l` 变成 0 行，小米自带定时任务全丢 | 「固件坏了」 | ShellCrash 启动脚本把空内容写回了 crontab |
| 3 | 重启后连百度都打不开，但 `curl` 纯 IP 正常 | 「DNS 坏了」 | 内核先于 WAN 默认路由启动，direct 出站绑不上源接口 |
| 4 | Google 解析到完全无关的 IP | 「机场节点不行」 | 劫持的 DNS 被判给直连上游，53 端口明文被污染 |
| 5 | 订阅里 50 个 trojan 节点只有几个能用 | 「机场封了」 | 入口域名 GeoDNS 返回两个已死的 IP，活的中继没被解析到 |
| 6 | 面板装不上 | 「空间不够」 | 现代面板解包 7 MB，而 `/data` 只剩 5 MB |
| 7 | 国内网站时快时慢，个别站首开要好几秒 | 「运营商抖动 / 机场线路差」 | DNS 直连名单只有 9 条后缀，名单外的国内域名绕香港 DoH 解析，拿到异地 CDN 的 IP 再直连 |
| 8 | 断电重启后国内站全部打不开、国外正常，连接时断时续 | 「运营商故障 / 机场挂了」 | 内核以 root(gid 0) 运行，自己的 direct 出站又被 `OUTPUT` 的 REDIRECT 抓回 `:redir_port`，形成连接自环 |
| 9 | 断电重启后代理完全没起来，连 iptables 的 `shellcrash` 链都不存在，之外一切正常 | 「内核又崩了 / 配置被改了」 | 某次开机生成的合并配置损坏，失败后留下 `/data/ShellCrash/.start_error`；这个标记**跨重启保留**，之后每次开机 `bfstart.sh` 见到它就 `exit 1` |

## 结论

先说每条怎么解决，细节和验证都在下一节：

| 问题 | 修复 | 持久化位置 |
| --- | --- | --- |
| 自启丢失 | 保留 `/etc/init.d/shellcrash`（每次开机由 `shellcrash_init.sh` 重建）＋ **cron 每分钟守护脚本** | `/data/ShellCrash/boot_guard.sh` + `configs/task/cron` |
| crontab 被清空 | 把小米自带的 9 行任务搬进 ShellCrash 的**任务表文件**，由它每次启动合并回 crontab | `$CRASHDIR/configs/task/cron` |
| 内核抢跑 | `run_core.sh` 里加「等默认路由出现，最多 90 秒」的循环 | `/data/ShellCrash/run_core.sh` |
| DNS 污染 | 自定义 `jsons/dns.json`，把 `dns-in` 入站的查询**判给走代理的 DoH** | `/data/ShellCrash/jsons/dns.json` |
| 节点只有几个能用 | 扫描中继端口，把 50 个 trojan 节点的 `server` 固定到唯一活着的 IP，失效节点改名 `[失效]` | `jsons/config.json` |
| 面板装不上 | 换成 meta_yacd（解包 1.6 MB），并把前端默认后端从 `127.0.0.1:9090` 改成 `192.168.30.1:9999` | `/data/ShellCrash/ui/` |
| 国内站时快时慢 | 改用 `dns_mod='route'` 让 ShellCrash 生成 `cn` 规则集（geosite-cn 全量 9k+ 域名），DNS 与路由两侧都按它判直连，再补一层 CN IP 段兜底 | `configs/ShellCrash.cfg` + `jsons/dns.json` + `jsons/config.json` |
| 断电重启后出站自环 | 让内核以 **gid 7890** 运行，命中 `shellcrash_out` 里现成的 `--gid-owner 7890 -j RETURN` 豁免；并把「建 `shellcrash` 用户」提到「选 USER」之前 | `starts/shellcrash.procd`（开机被复制成 `/etc/init.d/shellcrash`） |
| 一次失败锁死自启 | 开机时清掉上一轮遗留的 `.start_error`（每轮只清一次，用 `/tmp` 标记防重试风暴）＋ 给 `route.json` 提取加去重保护，从根上不产生缺逗号的坏配置 | `shellcrash_init.sh` + `starts/singbox_modify.sh` |

一句话总结这台设备的生存法则：**能写进 `/data` 的规则都写进 `/data`，`/etc` 下的一切每次开机都要重新建立或重新争取；内存靠「不产生峰值」而不是靠「扛住峰值」。**

## 详细分析

### 一、目标设备与硬约束

| 项 | 实测值 | 对方案的影响 |
| --- | --- | --- |
| 内存 | `MemTotal` 182,868 kB（≈178 MB），**无 swap** | 内核 RSS 必须压在 ~25 MB 内；一旦触发 OOM，没有回收余地，直接 `kill -9` |
| CPU | ARMv7 双核（ipq 平台） | sing-box + trojan 的加密/转发单核约 40–70 Mbps，是吞吐上限 |
| 存储 | `/` 只读 squashfs；`/data` 是 `ubi1_0` ubifs，23.3 MB | 内核二进制 25.4 MB 放 `/data/ShellCrash/CrashCore.raw`；`/tmp/ShellCrash/CrashCore` 只是指向它的软链，不额外复制 |
| 内核 | Linux 4.4.60 | 老 `loadavg` 统计把不可中断任务算进去，不能当 CPU 使用率读 |
| 防火墙 | iptables（无 nft） | ShellCrash 只能选 `Redir` 模式，TPROXY 不可用 |
| `/etc` | `ramfs`，**每次启动重建** | `rc.d` 链接、`init.d` 脚本都不持久 |
| `/etc/crontabs` | 独立 ubifs 挂载 | crontab 内容本身持久，但会被程序整表覆盖 |

两个容易被忽略的推论：

- **内核二进制不占额外内存**。`/tmp/ShellCrash/CrashCore` 是软链，真正执行的是 `/data/ShellCrash/CrashCore.raw`（`/proc/<pid>/exe` 可验证），页面走 page cache，内存紧张时可回收。所以 `free` 里的 `used` 只反映 RSS 那一份，不存在「18 MB + 25 MB」的叠加。
- **`/data` 同时是内核、配置、面板、日志的家**，只有 23.3 MB。装面板前必须先算解包体积，否则会先把 `/data` 写满，反而让订阅更新失败。

### 二、自启：`rc.d` 活不过重启，最终靠 cron 兜底

**现象**：一次断电重启后，`/etc/init.d/shellcrash` 在，`/etc/rc.d/S99shellcrash` 不在，`pidof CrashCore` 为空；手动 `/etc/init.d/shellcrash start` 又能起来。

**排查路径与结论**：

1. `/etc` 挂的是 `ramfs`（`none on /etc type ramfs (rw,relatime)`），每次启动从固件快照重建。挂在 `/etc` 下的 `config`、`crontabs`、`ppp` 等子目录各自是 ubifs 挂载，所以**目录里的数据持久，`/etc` 本身的文件不持久**。
2. 小米固件的启动作业 `/data/shellcrash_init.sh` 里有一步 `auto_start()`：把 `starts/shellcrash.procd` 复制成 `/etc/init.d/shellcrash`，然后（在没有 `.dis_startup` / `.start_error` 时）执行 `start.sh stop; init.d start && enable`。所以 **`init.d` 每次都会 reappear，`rc.d` 只在执行过 `enable` 的那次开机里存在**。
3. procd 只认 `/etc/rc.d/S*`，没有链接就不启动——这就是「装好了但重启不起来」的全部原因。
4. 另一个隐性开关：`$CRASHDIR/.dis_startup`。急救脚本曾 `touch` 过它来阻止自启，之后 `crash` 菜单显示「未设置开机启动」，`check_autostart` 也会因此返回异常。**排自启问题第一步先看这个文件在不在。**

**修复**：不依赖「某次开机的 `enable` 残留」，用 cron 做兜底。脚本放 `/data`（持久），由 crontab 每分钟调用一次，空闲时只做几次 `[ -f ]` 判断：

```sh
#!/bin/sh
# /data/ShellCrash/boot_guard.sh —— 开机自启守护
CRASHDIR=/data/ShellCrash
[ -f "$CRASHDIR/.dis_startup" ] && exit 0     # 用户主动禁用
[ -n "$(pidof CrashCore)" ] && exit 0          # 已在运行
[ -f "$CRASHDIR/.start_error" ] && exit 0      # 启动失败标记，防止打转
[ -f /data/shellcrash_init.sh ] || exit 0      # 固件钩子不存在就放弃
LOCK=/tmp/ShellCrash/.boot_guard.lock
mkdir -p /tmp/ShellCrash 2>/dev/null
mkdir "$LOCK" 2>/dev/null || exit 0            # mkdir 原子锁，并发只放一个
trap 'rmdir "$LOCK" 2>/dev/null' EXIT INT TERM
/bin/sh /data/shellcrash_init.sh >/dev/null 2>&1
exit 0
```

为什么调 `shellcrash_init.sh` 而不是直接 `start.sh start`：这个钩子除了拉起内核，还负责 `tunfix()`（overlay 挂 tun.ko）、`tproxyfix()`、重开 dropbear（`autoSSH()`）和 `auto_clean()`（停统计服务、清理日志目录）。直接 `start` 会跳过这些。

**递归陷阱**：`shellcrash_init.sh` 末尾会执行 `/data/auto_start.sh`。如果把 `shellcrash_init.sh` 本身写进 `auto_start.sh`，就是无限自调用。守护逻辑必须放在 cron，不能放进 `auto_start.sh`。

**验证**：重启后观察 `pidof CrashCore` 是否在无人工干预下出现（本次落地中实测以 pid 1197 起来），再确认 `ls /etc/rc.d/*shellcrash*`、`crontab -l | wc -l` 两项。

**开机时的重复启动（已知噪音）**：冷启动日志里出现过 02:53:21–22 连打三条「已启动」。原因是 `boot_guard.sh` 调用 `shellcrash_init.sh` 后，后者用 `init &` 后台执行并立即返回，守护脚本随即释放锁；如果启动耗时跨过一个 cron 周期，下一分钟的守护会再跑一遍，与 procd 拉起的那份叠在一起。最终只留一个进程（pid 稳定），功能无影响，只是日志难看。要消掉它，让守护脚本等内核真正出现再释放锁：

```sh
/bin/sh /data/shellcrash_init.sh >/dev/null 2>&1
i=0
while [ $i -lt 120 ] && [ -z "$(pidof CrashCore)" ]; do sleep 5; i=$((i+5)); done
```

代价是开机阶段该 cron 进程会驻留最长 120 秒，这属于预期。

### 三、开机 crontab 被清成 0 行

**现象**：设备重启后 `crontab -l` 输出 0 行，小米自带的 9 条任务（`startscene_crontab.lua`、`otapredownload`、`mobile_accel.sh`、`run-parts` 系列、`ssh_patch.sh`）全没了。更糟的是刚加的 `boot_guard.sh` 守护也一起消失，形成「自启依赖 cron，cron 被自启脚本清掉」的死循环。

**机制**：`starts/afstart.sh` 是 ShellCrash 每次启动都会跑的「启动后处理」脚本，里面有一段重建任务表：

```sh
cronload | grep -v '^$' > "$TMPDIR/cron_tmp"     # 从系统 crontab 读现存任务
# 再合并 $TASKCFGDIR/cron 与 $TASKCFGDIR/running
cronadd "$TMPDIR/cron_tmp"                        # 整表写回
```

开机早期 `crontab -l` 恰好返回空（`/etc/crontabs` 的 ubifs 还没挂上或内容还没同步），于是「读空 → 写空」，把整张表覆盖成 0 行。**这不是偶发写坏，而是一条确定性的覆盖路径**：只要启动时读到空表，就一定写回空表。

**修复**：把任务行的**真相源**搬到 ShellCrash 自己的任务表目录，让上面的合并逻辑每次都能把内容找回来：

```sh
# /data/ShellCrash/configs/task/cron
* * * * * /usr/sbin/startscene_crontab.lua `/bin/date "+%u %H:%M"`
1 3,4,5 * * * /usr/sbin/otapredownload >/dev/null 2>&1
*/3 * * * * /usr/sbin/mobile_accel.sh check >/dev/null 2>&1
* * * * * run-parts -a 1min /etc/periodic
*/10 * * * * run-parts -a 10min /etc/periodic
3 * * * * run-parts -a hourly /etc/periodic
6 1 * * * run-parts -a daily /etc/periodic
*/5 * * * * /etc/crontabs/patches/ssh_patch.sh >/dev/null 2>&1
* * * * * /bin/sh /data/ShellCrash/boot_guard.sh
```

`afstart.sh` 会把 `cronload`、`$TASKCFGDIR/cron`、`$TASKCFGDIR/running` 三者合并并 `awk '!x[$0]++'` 去重，所以这张表既补回了系统任务，也不会重复添加守护行。

**注意 `stop` 的删除规则**：`start.sh stop` 会删除 crontab 中匹配 `start_legacy_wd.sh|运行时每` 的行。自己的守护任务名里不要出现这两个词，否则每次重启都会被清掉。

**验证**：`crontab -` 写空 → 重启内核 → `crontab -l | wc -l` 恢复 9 行；再确认每分钟确实有 `boot_guard.sh` 在执行（`logread` 或 `ps` 抽样）。

### 四、内核先于 WAN 抢跑：重启后国内站也打不开

**现象**：重启后通过 LAN 访问百度、淘宝返回 `000`，但直接 `curl http://<纯IP>` 返回 200；`ip route` 里没有 `default`。此时内核已经在跑，防火墙规则也齐了，只是所有 direct 出站都没有源接口可绑。

**机制**：`route.auto_detect_interface: true` 让 sing-box 在启动时探测默认路由并绑定出站接口。WAN（DHCP/PPPoE）还没拿到默认路由时启动，探测结果为空，这个状态**不会自动恢复**——后续路由出现了，绑定也不会重来。表现出来就是「DNS 通（走代理的 DoH 不需要绑定 WAN）、直连全废」。

**修复**：在 `run_core.sh` 里让内核等网络就绪再 exec：

```sh
#!/bin/sh
# /data/ShellCrash/run_core.sh
export GOMEMLIMIT=32MiB
export GOGC=30
# 等 WAN 默认路由就绪，最多 90 秒
i=0
while [ $i -lt 90 ]; do
    ip route 2>/dev/null | grep -q '^default' && break
    sleep 3
    i=$((i + 3))
done
exec /tmp/ShellCrash/CrashCore run -D /data/ShellCrash -C /tmp/ShellCrash/jsons
```

等待上限 90 秒是有意的：超过还没路由，说明不是「慢」而是「坏」，继续等只会让整个 LAN 断网。到点照常启动，至少代理侧（不需要 WAN 绑定）还能工作。

**验证**：`ip route | grep default` 存在 → 重启内核后立即 `curl -o /dev/null -w '%{http_code}' https://www.baidu.com` 应返回 200；若仍 000，说明不是这条路径，先看 `logread` 里的 direct 出站报错。

### 五、DNS 劫持链：为什么「能解析」不等于「解析对了」

**链路**（iptables nat 表实测）：

```
LAN 客户端 :53 ──┐
                 ├─ shellcrash_dns / shellcrash_dns_out ─ REDIRECT ─→ sing-box :1053 (dns-in 入站)
路由器自身 :53 ──┘                                                  │
                                                                    ├─ 规则 → 上游
                                                                    └─ final
```

`shellcrash_dns` 链里有一条 `RETURN` 针对 `mark 0x1ed6`（十进制 7894），这正是代理出站给自己打的 `routing_mark`——**防止内核自己发出的 DoH 查询又被劫持回自己**，形成 DNS 环。这条规则是整个方案不 OOM 的前提之一。

**踩的坑**：ShellCrash 生成的默认规则把 `dns-in` 入站的查询判给 `dns_direct`（国内 UDP 上游）。在「国内上游可直接访问」的环境里这没问题；一旦上游 53 端口被投毒，`www.google.com` 会解析到与 Google 无关的 IP（实测拿到过 `157.240.7.20`，属于 Meta 的段），表现为「节点正常但网页全错」。

**修复**：不用 ShellCrash 生成的 dns 段，放一个自定义文件覆盖（`jsons/dns.json`，运行时被软链成 `cust_dns.json`）：

```json
{
  "dns": {
    "servers": [
      {
        "type": "https",
        "tag": "dns_proxy",
        "server": "1.1.1.1",
        "server_port": 443,
        "detour": "节点选择",
        "domain_resolver": "dns_resolver",
        "routing_mark": 7894
      },
      { "type": "udp", "tag": "dns_direct", "server": "223.5.5.5", "server_port": 53, "domain_resolver": "dns_resolver", "routing_mark": 7894 },
      { "type": "udp", "tag": "dns_resolver", "server": "223.5.5.5", "server_port": 53, "routing_mark": 7894 }
    ],
    "rules": [
      { "clash_mode": "Direct", "server": "dns_direct" },
      { "rule_set": ["cn"], "server": "dns_direct" },
      { "domain_suffix": ["cn", "com.cn", "baidu.com", "qq.com", "…共 152 条…"], "server": "dns_direct" },
      { "inbound": ["dns-in"], "server": "dns_proxy" }
    ],
    "final": "dns_proxy",
    "strategy": "ipv4_only"
  }
}
```

几个设计点：

- **默认走 `dns_proxy`（DoH over 代理），只有明确国内的判给 `dns_direct`**。判国内的依据是 `rule_set: cn`（geosite-cn 全量域名表），152 条 `domain_suffix` 是后备。反过来的写法——「默认直连、名单内的走代理」——会因为国内 DNS 被污染而让被墙域名拿到假 IP。
- 这个「只覆盖一部分」的名单正是第七个问题的根源：名单漏掉的国内域名会被当成境外域名，交给香港的 DoH 解析。补齐过程见第十四节。
- `dns_proxy` 用 `detour: 节点选择`，DoH 请求本身走代理隧道，`routing_mark: 7894` 让它的 443 流量不被透明代理二次劫持，同时匹配上面那条 `RETURN`。
- `domain_resolver` 指向 `dns_resolver`：DoH 服务器地址 `1.1.1.1` 是 IP，本来不需要解析，但 sing-box 要求每个出站写域名解析器时用它兜底。
- `strategy: ipv4_only`：这台设备的 IPv6 透明代理是关的（`ipv6_redir=OFF`），返回 AAAA 只会让客户端先尝试一条走不通的路径，白等。
- 文件位置是 `jsons/dns.json`：ShellCrash 的 `link_custom_jsons()` 会把生成的 dns 段挪到 `jsons_base/`，再把 `jsons/dns.json` 软链成 `cust_dns.json`，所以**这个文件不会被「更新订阅」覆盖**，但会被 ShellCrash 的「重置默认 DNS 配置」动作清掉。

DNS 生成机制本身（订阅的 `dns:` 段去哪了、`proxy-server-nameserver` 怎么回退）见 [前一篇](./2026-10-22-ShellCrash-DNS覆写覆盖订阅DNS-节点全部超时的排查与修复.md)；用 `user.yaml` 整段接管 DNS 的路线见 [这一篇](./2026-10-24-ShellCrash保留机场订阅自带DNS的方法-防阻断调整后节点全超时的修复.md)。本篇走的是第三条路：**不接管 YAML，只覆盖生成出来的 `dns.json`**，好处是与 ShellCrash 的生成逻辑解耦，代价是这段配置要自己维护。

### 六、把订阅的全量节点接回来：中继固定与端口扫描

**现象**：订阅导入了 101 个节点（50 个 trojan + 51 个 anytls），实际测速只有零星几个能用，其余全部超时；而同一订阅在别的网络上正常。

**排查**：

1. `nslookup <节点入口域名>` 连续多次，拿到 `198.51.100.11` 和 `198.51.100.12` 两个地址（本文按占位地址记录）——两个都不可达（TCP 直接 RST/超时）。
2. 对同一域名的 **GeoDNS** 结果逐个探测，发现第三个地址（文中记作 `203.0.113.40`）可达。
3. 对这个地址做端口扫描：trojan 段端口全部开放，anytls 段端口全部关闭。

也就是说：**机场的入口域名被解析到了错误的边缘节点，只有 trojan 协议的服务在唯一活着的中继上**。这不是配置问题，是 DNS 答案与线路状态不一致。

**修复**：把 `config.json` 里 50 个 trojan 节点的 `server` 全部改成这个可用 IP，`server_port` 保留各自原值（26443–26493 这样的连续段），`tls.server_name` 保留各节点原值（SNI 不能改，否则 TLS 握手失败）。anytls 节点保留在文件里但改名为 `[失效] xxx`，让面板上一眼能分辨。

```jsonc
{
  "type": "trojan",
  "tag": "01-Hong Kong-Trojan",
  "server": "203.0.113.40",
  "server_port": 26443,
  "password": "<password>",
  "tls": {
    "enabled": true,
    "server_name": "vs1.example-airport.com",
    "utls": { "enabled": true, "fingerprint": "chrome" }
  }
}
```

效果：50 个 trojan 节点中 38 个延迟测试通过，12 个仍失败（标 `[失效]`）；selector 项数 51（50 节点 + `direct`）。

**这个做法的边界必须说清楚**：

- 中继 IP 是**写死**的，机场换中继、或者该 IP 被墙，整份配置同时失效，需要重扫。
- 节点域名解析到哪台边缘，取决于**客户端出口的 DNS**。既然 ShellCrash 的 DNS 已经被劫持到自己手里，节点域名的解析结果就不再来自系统，所以「固定 IP」是绕开 GeoDNS 不确定性的手段，而不是修复。
- 更稳的做法是每次更新订阅后重跑一次扫描，把可用 IP 和端口写进配置；频率取决于机场线路的稳定程度。

控制面验证（切换与测速都不需要登面板）：

```sh
# 看当前选中
curl -s http://127.0.0.1:9999/proxies/%E8%8A%82%E7%82%B9%E9%80%89%E6%8B%A9 | head -c 300
# 切换节点（中文名要 URL 编码）
curl -s -X PUT -H 'Content-Type: application/json' \
     -d '{"name":"01-Hong Kong-Trojan"}' \
     http://127.0.0.1:9999/proxies/%E8%8A%82%E7%82%B9%E9%80%89%E6%8B%A9
# 单节点延迟
curl -s "http://127.0.0.1:9999/proxies/01-Hong%20Kong-Trojan/delay?timeout=5000&url=http://www.gstatic.com/generate_204"
```

> 读延迟结果时注意：失败返回的 JSON 是 `{"message":"An error occurred in the delay test"}`，里面也含 `delay` 这个词。用 `grep -q delay` 判断成功会把失败当成功，要取 `delay` 数值字段。

### 七、本地 Web 面板：meta_yacd 与「默认后端」这个坑

**选型**：`/data` 只剩 5 MB 左右，metacubexd 解包 7.3 MB，直接出局；meta_yacd 解包 1.6 MB，够用。面板由 **clash_api 的 `external_ui`** 提供，`netstat` 显示 9999 端口就是内核自己监听的（`CrashCore`），不是额外的 httpd。

安装与改后端：

```sh
cd /data/ShellCrash/ui
wget -O /tmp/yacd.tar.gz https://raw.githubusercontent.com/juewuy/ShellCrash/update/bin/dashboard/meta_yacd.tar.gz
tar -xzf /tmp/yacd.tar.gz -C /data/ShellCrash/ui
# 前端默认连 127.0.0.1:9090，改成路由器地址 + ShellCrash 的 db_port
sed -i "s/127.0.0.1:9090/192.168.30.1:9999/g" index.html assets/*.js
# 确认改干净了
grep -ro '127\.0\.0\.1:9090' . | wc -l   # 期望 0
```

改完后 LAN 内任何终端访问 `http://192.168.30.1:9999/ui/` 即可，能看节点列表、切换、测延迟。

**边界**：`external_controller` 监听 `0.0.0.0:9999` 且 **`secret` 为空**。同一 LAN 内任何人都能切节点、读日志。家用单一信任网络可以接受；如果 LAN 里有访客设备或 IoT，应设置 secret 或把监听地址收窄。

### 八、内存防线：让它「不产生峰值」，而不是「扛住峰值」

这台设备没有 swap，OOM 来了就是 `kill -9`，所以策略是三层：

**1. 给 Go 运行时设上限**

```sh
GOMEMLIMIT=32MiB   # 软上限：堆接近这个值时 GC 变得激进
GOGC=30            # 默认 100；降到 30 让 GC 更早介入
```

代价是 GC 更频繁、CPU 略高；换来的是 RSS 曲线平。实测 RSS 与节点数**几乎无关**：

| 配置 | 节点数 | RSS |
| --- | --- | --- |
| 精简版 | 3 | 16.0 MB |
| 中等版 | 38 | 17.7 MB |
| 全量版 | 50 | 17.5 MB（空载） |
| 全量版 + 20 MB 下载压测后 | 50 | 20.4 MB（GC 后回落） |

结论：**「用完全体节点」不增加内存开销**，节点表是一次性加载的静态数据；真正影响内存的是并发连接数与规则集。
这也是「完全体对性能有没有影响」的直接答案。

**2. 规则集只留一份，且堆必须有上限**

规则集是启动时整份解析进内存并长期持有的数据，多一份就多一份常驻。这里只保留 ShellCrash 生成的 `cn`（454 KB 二进制、9,331 个域名），再加 4,507 条 `ip_cidr` 做按 IP 兜底。实测这份配置空载 14.8 MB、压测峰值 22.3 MB——代价可控。反过来，「`geosite` + `geoip` 两份全集 + 没有 `GOMEMLIMIT`」就是最初那次 OOM 的配方。要提覆盖率，先加规则集里没有的后缀，但**不要叠第二份全集**。

**3. 不让 DNS 成环**

`routing_mark 7894` + iptables 的 `RETURN` 规则，保证内核自己发出的 DoH 查询不会再被重定向回 `:1053`。DNS 环的典型表现就是内存曲线陡升、几分钟内 OOM——这是这类方案最常见的内存事故。

当前余量：`free` 显示可用 31,000–32,000 kB，内核 RSS 14–17 MB，`/data` 4.6 MB 空闲（加载 `cn.srs` 后从 5.1 MB 降下来）。并发压测把可用内存压到过最低 **21.1 MB**（RSS 峰值 22.3 MB、fd 147），仍未触发 `oom-killer`，压测结束 15 秒内回落到 14 MB 量级。**余量足够，但不大**：任何「再装一个 7 MB 的面板」「再叠一套 geo 规则集」的动作都会把它吃掉。

### 九、性能实测：代理路径花多少 CPU

用 20–39 MB 的下载做对照，同时读 `CrashCore` 的 `/proc/<pid>/stat` 的 utime+stime：

| 路径 | 文件大小 | 平均速度 | 折算 | 内核 CPU 时间 / 墙钟 | 单核占用 |
| --- | --- | --- | --- | --- | --- |
| 直连（国内镜像，不经代理） | 38.6 MB | 6.04 MB/s | ≈48 Mbps | 1.02 s / 6.40 s | **16%** |
| 代理（Cloudflare，第 1 次） | 20 MB | 2.24 MB/s | ≈18 Mbps | 12.29 s / 8.92 s | **138%** |
| 代理（Cloudflare，第 2 次） | 20 MB | 3.70 MB/s | ≈30 Mbps | 5.85 s / 5.41 s | **108%** |
| 代理（HTTP，第 3 次） | 20 MB | 3.07 MB/s | ≈25 Mbps | 10.47 s / 6.84 s | **153%** |

读法：

- **直连几乎不花钱**：iptables 转发在软中断里完成，1.02 秒 CPU 主要是 TLS 本身。
- **代理路径约 0.3–0.6 CPU·秒/MB**，反推单核吞吐上限在 40–70 Mbps 量级；这台双核设备跑满下载时会占掉 1–1.5 个核，另一个核留给 Wi-Fi 和系统。
- **但实际瓶颈通常不是 CPU**：机场线路先到 18–30 Mbps。也就是说日常使用中，CPU 花的是「把 25 Mbps 的隧道维持住」的成本，不是「跑不满宽带」的原因。
- **空载几乎为零**：`top` 快照 100% idle，8 个线程、连接数 20–40 时 fd 约 60–110。

关于 `loadavg`：这块设备空载时 `loadavg` 也在 1.2–2.0，但 `top` 同时显示 100% idle，且只有 1 个 D 状态的 `kworker`。老内核（4.4）把不可中断任务计入 load，这个数字在这类设备上**不能当 CPU 使用率看**，判断负载要看 `top` 的 idle 和 `/proc/<pid>/stat` 的增量。

**并发压测（8 路 × 20 MB + 40 并发短请求 + 100 次解析）**：

| 指标 | 结果 |
| --- | --- |
| 8 路并发 20 MB | 160 MB / 28 s ≈ 5.58 MB/s（≈44.6 Mbps），8/8 返回 200 |
| 对应 CPU | 22.7 s / 28 s ≈ 单核 **81%** |
| 40 并发 `generate_204` | 40/40 返回 204，零失败 |
| 100 次连续 DNS | 100/100 成功，总耗时约 1 s |
| 峰值 RSS / 最低可用内存 / 峰值 fd | 21.3 MB / 21.1 MB / 147 |
| 压测结束 15 s 后 | RSS 回落到 17.9 MB，可用 31.5 MB，代理与直连均 200，`oom-killer` 记录为 0 |

读法：多路并发能把总带宽拉到单路的 1.5–2 倍（44.6 Mbps），此时 CPU 也只占 81% 单核——**先到上限的是机场线路，不是这颗 CPU**；40 个并发连接只把 fd 推到 147、RSS 推到 21.3 MB，`GOMEMLIMIT=32MiB` 没有触发，压完立刻回落。内存的最低点 21.1 MB 是这台设备实际跑出来的最紧余量。

> 复测注意两个会伪造结论的坑：`wait` 不带参数会连后台采样器一起等，把耗时算大（吞吐因此被低估）；`nslookup -timeout=N` 在 BusyBox 1.25 上直接退出 1，整批会被误判成「100 次全失败」。正确写法是 `wait $pid` 逐个等、`nslookup` 不带超时参数。

### 十、验证清单

```sh
# 1. 自启链
ls /etc/init.d/shellcrash && ls /etc/rc.d/*shellcrash*
crontab -l | wc -l                      # 期望 9
wc -l < /data/ShellCrash/configs/task/cron   # 期望 9
ls /data/ShellCrash/.dis_startup /data/ShellCrash/.start_error 2>/dev/null  # 期望都不存在
pidof CrashCore

# 2. 内存与句柄
grep VmRSS /proc/$(pidof CrashCore)/status
ls /proc/$(pidof CrashCore)/fd | wc -l
free -k | head -2

# 3. 代理与 DNS
curl -s -o /dev/null -w '%{http_code}\n' -x http://127.0.0.1:7890 https://www.google.com
nslookup www.google.com 2>/dev/null | sed -n '/^Name:/,$p' | awk '/^Address [0-9]/{print $3; exit}'
nslookup www.baidu.com  2>/dev/null | sed -n '/^Name:/,$p' | awk '/^Address [0-9]/{print $3; exit}'
# 分流是否用上规则集：预期出现 rule_set=cn => route(direct)
curl -s http://127.0.0.1:9999/connections | sed 's/"chains"/\n"chains"/g' | grep -o '"rule":"[^"]*"' | sort | uniq -c | sort -rn | head -5
# 规则集文件在位即可离线启动：ls -l /data/ShellCrash/ruleset/cn.srs

# 4. 规则
iptables -t nat -L shellcrash -n | wc -l

# 5. 面板
curl -s -o /dev/null -w '%{http_code}\n' http://192.168.30.1:9999/ui/
```

> `nslookup` 的第一段 `Address` 是**服务器地址**（通常是 127.0.0.1），不是解析结果。只取 `Name:` 之后的第一条才算数，否则会误判成「解析到 127.0.0.1」。

### 十一、边界与风险

| 风险 | 触发条件 | 影响 | 应对 |
| --- | --- | --- | --- |
| 中继 IP 写死 | 机场换中继 / 该 IP 被封 | 全部节点同时失效 | 重跑端口扫描并改 `config.json` |
| 12 个失效节点 | 机场线路未恢复 | 面板里选了会超时 | 已改名 `[失效]`，选前面的 |
| 51 个 anytls 节点不可用 | 唯一活中继未开 anytls 端口 | 协议不可用 | 保持 `[失效]` 标注，等机场恢复 |
| `/data` 仅 5.1 MB | 装大面板、日志堆积 | 订阅更新失败、配置写不进去 | 面板只装 meta_yacd；定期清 `logs/` |
| API 无 secret | LAN 内任意设备 | 可被切换节点/读日志 | 设 secret 或收窄监听 |
| `/etc` 重建 | 每次重启 | `rc.d` 消失 | cron 守护 + `init.d` 自重建 |
| `jsons/dns.json` 被重置 | 菜单里执行「重置默认 DNS 配置」 | DNS 回到污染上游 | 备份该文件，重置后拷回 |
| 断电时正在写 `/data` | 更新订阅、保存配置、装面板过程中拔电 | 文件截断，最坏是 ubifs 需恢复 | 避免在写操作时断电；保留 `configs/` 与 `jsons/` 备份 |
| 重启后节点回到默认 | 每次断电重启 | 选中的节点丢失，不选中转的线路 | 面板重选；默认节点本身可用 |
| 规则集更新失败 | jsdelivr 直连不通、或域名被墙 | 仍用本地 `ruleset/cn.srs` 缓存，分流照常 | 缓存文件在 `/data`，缺失时 ShellCrash 启动会自动重下 |
| 切回 `redir_host` 模式 | 菜单里改 DNS 模式 | `add_rule_set.json` 不再生成，DNS 侧的 `rule_set: ["cn"]` 引用失配 → 启动校验失败 | 改回 `route`；或同时删掉两侧的 `rule_set` 引用 |

**验证覆盖范围**：完整冷启动已实测（断电重启 → 95 秒后内核无人干预起来 → 代理、DNS、面板、crontab、`rc.d` 全部自动就绪）；任务表恢复与 WAN 等待循环另有模拟验证（清空 crontab 后重启内核、重启内核观察国内站恢复）。每次换固件或改开机脚本后建议复核一次冷启动。

### 十二、频繁断电重启：开机链路、时钟与文件系统

日常「回家通电、出门拔电」的用法下，关心的不是能不能启动（已验证），而是**每次开机要等多久、哪些状态会丢、断电一刻有没有风险**。

**开机链路（实测顺序）**：

1. 固件启动，`/etc` 从 flash 重建为 ramfs；
2. `crond` 启动（`/usr/sbin/crond -f -c /etc/crontabs -l 5`），读的是 ubifs 上的 `/etc/crontabs/root`，**跨重启保留**；
3. 第一分钟内 `boot_guard.sh` 被 cron 触发，调 `shellcrash_init.sh`（无参数且无内核时走 `init &`）；
4. `init()` 等 `lan` 接口出现 → `autoSSH` → `auto_clean` → `auto_start`：重建 `/etc/init.d/shellcrash`，再 `start.sh stop; init.d start && enable`，**把 `/etc/rc.d` 链接重新建出来**；
5. `run_core.sh` 等默认路由 → 执行内核。

所以每次开机 `rc.d` 都是**现造的**，不依赖上一次开机的残留。整条链路依赖的持久物只有三样：`/data/ShellCrash/`（脚本与配置）、`/etc/crontabs/root`（ubifs）、`/data/shellcrash_init.sh`。从通电到代理可用约 **1–3 分钟**（固件启动 + 等 LAN + cron 触发 + 等默认路由）；一次冷启动实测为 **95 秒**（02:51:46 通电 → 02:53:21 内核进程出现），期间无需任何人工操作。

**会丢的状态**：选中的节点。配置里没有 `cache_file`，selector 每次启动取 `default`（`01-Hong Kong-Trojan`）。重启后在面板重选即可，不影响可用性。iptables 规则、conntrack、`/tmp` 下的日志本来就每次重建，无所谓。

**时钟**：设备没有 `/etc/fake-hwclock.data`，即没有持久化时钟；但 ubifs 记录 last mount time，挂载时会把系统时间至少推到上次挂载时刻，NTP（`0-3.pool.ntp.org`）随后校正。TLS 证书有效期以月计，时间差几分钟到几天不影响握手；只有时间退到证书生效日期之前才会全链路失败。若设备放置很久（数月）后再通电，值得在 `run_core.sh` 里加一段「等到年份 ≥ 当前年」的判断再启动内核，避免 DoH 先于 NTP 握手失败。

**文件系统风险**：断电时正在写 `/data` 才是风险窗口。当前写入面很小——内核日志在 `/tmp`（tmpfs），没有 cache 数据库，日常运行不写 `/data`；只有改配置、更新订阅、装面板时才写。`/data` 已占 77%（剩 5 MB），ubifs 的日志与恢复需要空闲 PEB，余量偏紧，**不要在它上面再堆东西**。出问题时的恢复手段：把 `/data/ShellCrash/configs/` 和 `jsons/` 拷一份到别处，坏了直接覆盖回去。

**结论**：日常拔电重启是安全的，代价是每次开机约 1–3 分钟不可用、节点选择回到默认；真正的风险只集中在「正在更新订阅/保存配置时断电」和「`/data` 写满」这两种情况。

### 十三、与最初方案的差别：OOM 为什么不再发生

**最初**（`config.json.bak.2307`，32,394 B，订阅原样导入）：全量节点（含非 trojan 协议和广告节点）、`rule_set` 引用 `geosite-cn` / `geoip-cn`、`experimental.cache_file` 开启且 `store_fakeip: true`、没有任何 Go 内存上限、内核由 procd 直接拉起。

**现在**（`config.json`，150,897 B）：50 个 trojan + `direct` + 一个 selector；`rule_set` 1 处（`cn`，ShellCrash 生成的 geosite-cn 二进制规则集，454 KB）、`cache_file` 仍然关闭；`GOMEMLIMIT=32MiB`、`GOGC=30`；自定义 `dns.json`；启动前等默认路由；cron 守护保证单实例。

| 维度 | 最初 | 现在 | 影响 |
| --- | --- | --- | --- |
| 规则集 | `geosite-cn` + `geoip-cn` 两份整份加载，且堆无上限 | 1 个 `cn`（geosite-cn，454 KB 二进制）＋ 4,507 条 `ip_cidr`，堆有上限 | 只留一份必需数据，且它在 32 MiB 上限内被 GC 压住 |
| fake-ip 缓存 | `cache_file` + `store_fakeip` | 关闭 | 不再加载/回写缓存库 |
| Go 堆 | 无上限，`GOGC` 默认 100 | `GOMEMLIMIT=32MiB`，`GOGC=30` | 堆接近上限时 GC 提前介入 |
| DNS 路径 | 生成的 dns 段，`dns-in` 判给直连 | 自定义 `dns.json`，`dns-in` 判给走代理的 DoH | 消除污染与 DNS 环 |
| 启动时机 | 直接 exec，可能早于 WAN 默认路由 | 等默认路由，最多 90 秒 | 不在半残状态加载配置 |
| 进程数量 | procd respawn，可能与脚本启动叠加 | `pidof` + 目录锁，单实例 | 不会出现两份内核 |
| 节点入口 | 订阅域名（GeoDNS 可能给死 IP） | 固定可用中继 IP | 节点从零星可用恢复到 38 个 |
| 面板 | 无 | meta_yacd（解包 1.6 MB） | 可视化切节点 |

**OOM 的三条路径，以及各自怎么被切断**：

1. **规则集整份常驻**。`rule_set` 不是按需查表，是启动时把整份数据解析进内存并长期持有。当初是 `geosite-cn` 加 `geoip-cn` 两份一起上，而设备在系统占掉 140–150 MB 后只剩 30–40 MB 余量——单这一项就能吃掉一半以上。后来为了修「国内站时快时慢」（第十四节）只把 `cn`（geosite-cn）一份加回来：实测空载 RSS 14.8 MB、压测峰值 22.3 MB，仍在 32 MiB 软上限内。**结论不是「不能有规则集」，而是「不能在没有堆上限的前提下同时加载两份大数据」**。
2. **Go 堆没有上限**。`GOGC=100` 的含义是「堆涨到上次存活集的两倍才回收」，没有 `GOMEMLIMIT` 时运行时并不知道整机只剩几十 MB；一次订阅加载或连接洪峰就能把 RSS 顶过临界线，内核 OOM killer 挑最大的进程下手——正好是内核自己。现在 `GOMEMLIMIT=32MiB` 把软上限钉死，`GOGC=30` 让它更早回收，代价是 CPU 略高、GC 更频繁，换来 RSS 曲线平稳（3/38/50 节点 16.0/17.7/17.5 MB，压测峰值 21.3 MB）。
3. **DNS 环与重复启动**。DNS 查询若被判给「解析自己」的路径，会自我放大：一次查询触发新查询，连接数和内存同时涨；开机阶段若 procd respawn 与启动脚本各拉起一份内核，每份约 20 MB，双份直接击穿余量。现在 `routing_mark 7894` 配合 iptables 的 `RETURN` 切断环，守护脚本用 `pidof` + `mkdir` 锁保证同一时刻只有一个实例。

**所以「现在不会 OOM」不是节点变少了**——实测节点数与 RSS 无关。真正的原因是堆有硬上限、没有环和双份进程，并且只加载了一份必需数据。这个结论有前提：**再叠一份 `geoip` 规则集、或把 `GOMEMLIMIT` 去掉、或再装一个大面板把 `/data` 写满**，任何一条都足以重新走回老路。

### 十四、国内网站时快时慢：DNS 直连名单漏了域名

**现象**：境外站慢是预期内的（流量要过香港），但**国内站**也时快时慢——同一个站有时秒开，有时首屏要等几秒；银行、政务这类不常访问的站尤其明显。

#### 1、先分清是「解析慢」还是「出口慢」

两条独立计时就能分开：

```sh
# DNS 层：连续查 10 个新子域，避开缓存
t0=$(date +%s); i=1; while [ $i -le 10 ]; do nslookup "zz$i.zhihu.com" >/dev/null 2>&1; i=$((i+1)); done
echo "$(( $(date +%s) - t0 ))s"

# 出口层：直接对固定 IP 发请求，绕开解析
curl -s -o /dev/null -w 'direct=%{http_code} %{time_total}s\n' --resolve www.x.com:443:1.2.3.4 https://www.x.com
curl -s -o /dev/null -w 'core  =%{http_code} %{time_total}s\n' --resolve www.x.com:443:1.2.3.4 -x http://127.0.0.1:7890 https://www.x.com
```

BusyBox 的 `date` 不支持 `%N`，毫秒计时会全落回 0——**要么用秒级聚合（上述循环），要么用 `curl -w '%{time_total}'`**。这一步踩过：单次 `date +%s%N` 差值恒为 0，差点得出「所有域名解析都是 0 毫秒」的错误结论。

#### 2、看内核把它判给了谁

`/connections` 里每条连接都带 `rule` 字段，比猜快得多：

```sh
curl -s http://127.0.0.1:9999/connections \
  | sed 's/"chains"/\n"chains"/g' | grep -o '"rule":"[^"]*"' | sort | uniq -c | sort -rn
```

输出里 `rule_set=cn => route(direct)`、`final`、`ip_cidr=[...] => route(direct)` 分别代表规则集命中、兜底走代理、按 IP 判直连。国内站出现在 `final` 就是问题。

#### 3、根因：两份名单各写各的

`config.json` 的路由直连后缀有 45 条，`dns.json` 的 DNS 直连后缀只有 9 条。两份名单不对齐的后果是：

```
浏览器查 www.cmbchina.com
   └─ 不在那 9 条里 → dns_proxy（DoH over 香港节点）
        ├─ 多一次跨境往返：冷查询 0.4 s 起
        └─ 拿到「香港视角」的 CDN 答案：58.33.159.53（上海电信）
   └─ 连接落在这个 IP 上 → 路由侧虽然判直连，但已经选了条远路
```

同一条域名对比：内核解析 `58.33.159.53`，国内解析器给 `120.234.86.51`（广东）；经内核 5.6 s，直连 1.0 s。**域名走哪条 DNS 和走哪个出口，是两件独立的事——两边都判对，体验才对。**

#### 4、第一版修复：把两边名单对齐并补 IP 兜底

先按「路由名单抄一份到 DNS」的思路做：两边都扩到 152 条常见的国内服务后缀，再在路由里加 4,507 条 `ip_cidr`（设备上自带的 `cn_ip.txt`）兜住「域名没命中，但落地 IP 在国内」的情况。

效果是真实的——`zhihu.com` 10 次冷查询从 4 s 降到 0 s，`/connections` 里能看到 `ip_cidr=... => route(direct)`。但**没覆盖到的域名依旧慢**：`www.cmbchina.com` 仍要 3.4 s，因为它不在 152 条里，DNS 还是绕香港。

#### 5、最终修复：用 geosite-cn 规则集，而不是维护列表

手写名单永远补不完，正解是 sing-box 的 `rule_set`。ShellCrash 对 sing-box 内核原生支持，但**只在 `dns_mod=mix` 或 `dns_mod=route` 时生成** `add_rule_set.json`；本机原本是 `dns_mod='redir_host'`，所以这个文件根本不存在。

一个失败过的写法要记住：**直接往 `config.json` 的 `route` 里写 `rule_set` 定义会被 ShellCrash 拆分配置时丢掉**。实测那次 DNS 侧的 `rule_set: ["cn"]` 引用保留了下来、`route.rule_set` 定义却没进 `route.json`，内核启动校验失败、进程没起来（日志里只有「服务即将关闭」，没有「已启动」），只能回滚。正确做法是用它自己的开关：

```sh
# ① 切模式：redir_host → route（先备份）
cp -a /data/ShellCrash/configs/ShellCrash.cfg /data/ShellCrash/configs/ShellCrash.cfg.bak.dnsmode
sed -i "s/^dns_mod='redir_host'/dns_mod='route'/" /data/ShellCrash/configs/ShellCrash.cfg

# ② 重启：ShellCrash 会生成 add_rule_set.json，并预下载 ruleset/cn.srs
sh /data/ShellCrash/start.sh restart

# ③ 两侧各加一条引用后再次重启
#    jsons/dns.json   → { "rule_set": ["cn"], "server": "dns_direct" }
#    jsons/config.json → route.rules 里加 { "rule_set": ["cn"], "outbound": "direct" }
```

生成的 `add_rule_set.json` 长这样（由 ShellCrash 维护，不要手改）：

```json
{
  "route": {
    "rule_set": [
      {
        "tag": "cn",
        "type": "remote",
        "format": "binary",
        "path": "./ruleset/cn.srs",
        "url": "https://testingcf.jsdelivr.net/gh/DustinWin/ruleset_geodata@sing-box-ruleset/cn.srs",
        "download_detour": "DIRECT"
      }
    ]
  }
}
```

`type: remote` 但带 `path`，含义是「以本地文件为缓存，按周期从 URL 更新」；文件落在 `/data/ShellCrash/ruleset/cn.srs`（454 KB），**重启不需要重新下载**，下载走 `DIRECT`，不占用节点带宽。

#### 6、最终的三层判定

| 层 | 依据 | 覆盖什么 | 位置 |
| --- | --- | --- | --- |
| 1 | `rule_set: cn` | geosite-cn 全量（9,331 个域名） | ShellCrash 生成 |
| 2 | `domain_suffix` 152 条 | 常见国内服务及 CDN，规则集更新滞后时兜底 | `jsons/dns.json` + `jsons/config.json` |
| 3 | `ip_cidr` 4,507 条 | 按 IP 直连的 App、以及域名未命中但落地在国内的 CDN | `jsons/config.json` |

三层都只往「直连」方向兜，不会把该走代理的流量放出去：大陆 DNS 只在命中规则集时使用，未命中的仍走 DoH over 代理，所以被墙域名拿不到污染答案。

**验证**（同一轮重启后）：

| 项 | 结果 |
| --- | --- |
| `www.cebbank.com`（不在手写名单） | 内核 `223.71.59.132` = 国内解析器答案 |
| `www.icbc.com.cn` | `120.240.48.87`（广东移动） |
| `www.cmbchina.com` 经内核 | 5.6 s → 0.84 s |
| `www.google.com` 解析 | `142.251.x.x`（真实地址，未被污染） |
| 30 并发 `baidu` | 30/30 返回 200，4 s |
| 空载 RSS | 14.8 MB（加规则集前的稳态区间是 14–17 MB，规则集被 `GOMEMLIMIT` 压在同一区间内） |
| 压测峰值 RSS / 最低可用内存 | 22.3 MB / 27 MB，`oom-killer` 0 条 |

### 十五、断电重启后国内站全挂：内核以 root 运行，出站被自己的 OUTPUT 规则劫持成环

#### 1、现象：国内 TCP 全灭、国外照常，还时断时连

断电一晚上再开机后，LAN 里所有设备的表现一致：

| 探测 | 结果 |
| --- | --- |
| `curl http://www.baidu.com`（经网关） | `000`，5.9 s 超时 |
| `curl https://www.google.com` | `200`，正常 |
| `ping www.baidu.com` | 正常，10 ms |
| 打开国内站 | 转圈，偶尔能开一半 |
| 整体观感 | 时断时连，越用越卡 |

`ping` 通、DNS 解析对、国外能开，说明链路和 DNS 都没坏 —— 问题只在「TCP 怎么出去」这一层。

#### 2、先分清「出口不通」还是「连接被劫持」

不要一上来就换节点或改 DNS。先用一句话把两类原因分开：**临时让本机流量不进内核，看国内站是否恢复**。

```sh
# 在网关执行：临时把本机流量从 shellcrash_out 链里摘出去（只影响网关自身，不影响 LAN 转发）
iptables -t nat -I shellcrash_out 1 -j RETURN
curl -s -o /dev/null -w 'baidu=%{http_code} %{time_total}s\n' --max-time 8 http://www.baidu.com
curl -s -o /dev/null -w 'zhihu=%{http_code} %{time_total}s\n' --max-time 8 https://www.zhihu.com
# 测完立刻删掉
iptables -t nat -D shellcrash_out -j RETURN
```

实测对照：

| 探测 | 绕过前 | 绕过后 |
| --- | --- | --- |
| `http://www.baidu.com` | `000` / 5.9 s | `200` / 0.07 s |
| `https://www.zhihu.com` | — | `302` / 0.6 s |
| `https://www.cmbchina.com` | — | `200` / 1.4 s |

绕过就恢复，说明**出口本身是好的**，问题在于流量被判给了内核之后走不出去 —— 也就是「被自己的规则抓回来了」。

#### 3、根因：选用户早于建用户，而 `/etc` 是 ramfs

`/etc/init.d/shellcrash`（由 `starts/shellcrash.procd` 复制而来）里，顺序是这样的：

```sh
[ -n "$(grep 'shellcrash:x:0:7890' /etc/passwd)" ] && USER=shellcrash || USER=root
#本机代理用户
"$CRASHDIR"/starts/bfstart.sh        # ← 用户是在这一行才被创建的
```

而 `bfstart.sh` 里才有建用户的逻辑：

```sh
if ckcmd useradd; then useradd shellcrash -u 7890
else echo "shellcrash:x:0:7890:::" >>/etc/passwd; fi
```

`/etc` 在这台设备上是 **ramfs**（`none on /etc type ramfs`），每次重启都回到初始状态，`shellcrash` 用户不存在。于是开机第一次启动时：

1. `grep` 找不到用户 → `USER=root`；
2. `bfstart.sh` 把用户建出来 —— 但已经晚了，本次内核已经以 root 启动；
3. 同一个 uptime 内再重启一次服务，`USER=shellcrash` 才会生效。

**所以这个故障是「每次断电必现」，不是偶发**；此前一段时间没出现，是因为那段 uptime 里已经重启过服务，用户早就在 `/etc/passwd` 里了。

#### 4、为什么内核以 root 运行就会自环

`shellcrash_out` 链（挂在 `OUTPUT`）里有三段，顺序很关键：

```sh
-A shellcrash_out -m mark --mark 0x1ed6 -j RETURN          # 按 mark 豁免（7894）
-A shellcrash_out -m owner --gid-owner 453 -j RETURN        # 按 gid 豁免（dnsmasq）
-A shellcrash_out -m owner --gid-owner 7890 -j RETURN       # 按 gid 豁免（shellcrash 用户）
...
-A shellcrash_out -s 192.168.1.4/32 -p tcp -j REDIRECT --to-ports 7892
```

内核的 direct 出站是**由内核进程自己发起**的，源地址就是 WAN 口地址（`192.168.1.4`），目的端口 443。它本该命中前三条豁免之一直接放行；但内核以 root(gid 0) 运行时三条都匹配不上，于是落到最后一条：

```text
国内域名 → 内核判 direct → 内核从 192.168.1.4:随机端口 连 目标:443
                                    ↓
                     OUTPUT → shellcrash_out → REDIRECT → 127.0.0.1:7892
                                    ↓
                     又是内核自己接住 → 再判 direct → 再发 → 再被劫持 …
```

每一圈都新增一条 conntrack、一个 socket，直到 CPU 和 conntrack 被吃满。

**为什么国外正常**：节点连接走中转端口 `26443`，既不在 `--dports 22,80,443,8080,8443` 这个 OUTPUT 劫持名单里，也不经过 direct，所以不受影响。
**为什么时断时连**：自环把 conntrack（4,515/16,384）和 CPU（91%）都占住，正常连接只是偶尔挤进去。

现场证据：

| 观测项 | 数值 | 含义 |
| --- | --- | --- |
| 内核 CPU | 91%，load ~4 | 死循环空转，不是带宽问题 |
| 内核 socket | 1,549 个，其中 756 个 `FIN_WAIT1` | 连接建了又废 |
| conntrack 总数 | 3,793 条 | — |
| 回复侧落在 `127.0.0.1:7892` | 3,510–4,575 条 | 几乎所有连接都被 NAT 抓进内核 |
| `-s 192.168.1.4` REDIRECT 计数 | 124K 包且持续增长 | 一直有流量被重定向 |
| `mark 0x1ed6` 豁免计数 | 753 包（等于 DNS 的量） | 出站流量**不带** mark |
| 实际吞吐 | 3 KB/s | 连接风暴，不是流量 |

判断「是自环而不是别的进程在刷」的关键是 `/connections` 和 `netstat` 两边对照：连接全部归 `CrashCore` 所有，`sourceIP` 一边倒向 `192.168.1.4`（网关自己的地址），而不是某个 LAN 客户端。

#### 5、修复：先恢复，再断根

**立即恢复**（用户已经在那次开机里建好了用户，重启一次服务就会按 `USER=shellcrash` 拉起）：

```sh
/etc/init.d/shellcrash restart
pidof CrashCore                                   # 拿到 pid
grep -E '^(Uid|Gid)' /proc/<pid>/status           # 期望 Gid: 7890
```

**断根**（把建用户提前，开机第一次启动就正确）：改持久层那份，`/etc/init.d/shellcrash` 是它开机复制出来的副本。

```sh
for f in /data/ShellCrash/starts/shellcrash.procd /etc/init.d/shellcrash; do
  cp -f "$f" "$f.bak.gidfix"
  awk '{ if (!d && /USER=shellcrash/) {
           print "\t\tgrep -q \"^shellcrash:\" /etc/passwd || echo \"shellcrash:x:0:7890:::\" >> /etc/passwd"; d=1 }
         print }' "$f" > /tmp/sc.p
  cat /tmp/sc.p > "$f"
done
```

改完这一段应该长这样（**建用户在选用户之前**）：

```sh
		#本机代理用户
		grep -q "^shellcrash:" /etc/passwd || echo "shellcrash:x:0:7890:::" >> /etc/passwd
		[ -n "$(grep 'shellcrash:x:0:7890' /etc/passwd)" ] && USER=shellcrash || USER=root
		#检测必须文件
		"$CRASHDIR"/starts/bfstart.sh
```

`bfstart.sh` 自己的建用户逻辑带 `id shellcrash | grep root` 判断，用户已存在时会直接跳过，不会重复追加一行。

#### 6、为什么不能只靠 `route.default_mark`

ShellCrash 在 `jsons/add_route.json` 里**已经**写了 `"default_mark": 7894`，合并后的配置里也能看到：

```sh
/tmp/ShellCrash/CrashCore merge /tmp/merged.json -D /data/ShellCrash -C /tmp/ShellCrash/jsons
grep -n 'default_mark' /tmp/merged.json     # "default_mark": "0x1ed6",
```

但实测它没有落到 direct 出站的 socket 上 —— 连续发三次国内请求，豁免计数**一动不动**，重定向计数照涨：

```text
before: mark=931 redir=247K
after : mark=931 redir=249K
```

同一个 `mark` 机制，DNS 那条路是好的（`dns.json` 里三个 server 各自显式写了 `routing_mark: 7894`，实测豁免计数就等于 DNS 流量）。差异在于 DNS 是**逐个 server 显式打标**，而 `default_mark` 要靠内核在默认 dialer 里套用（`common/dialer/default.go` 里那段 `options.RoutingMark == 0 && defaultOptions.RoutingMark != 0`）。在这台设备安装的内核版本（`1.13.0-alpha.27-reF1nd.1`）上，这条路没有生效。

结论：**gid 是这条链上真正可靠的那道豁免**，`default_mark` 只能当作额外一层（换内核版本后值得重测）。

#### 7、验证

```sh
# 1. 进程 gid
grep -E '^(Uid|Gid)' /proc/$(pidof CrashCore)/status     # Gid: 7890

# 2. 自环是否停止：本机流量重定向计数应该几乎不动
iptables -t nat -L shellcrash_out -v -n | grep 'redir ports'

# 3. 功能
curl -s -o /dev/null -w 'baidu=%{http_code} %{time_total}s\n'  --max-time 10 http://www.baidu.com
curl -s -o /dev/null -w 'google=%{http_code} %{time_total}s\n' --max-time 12 https://www.google.com

# 4. conntrack 是否回落
wc -l < /proc/net/nf_conntrack
```

修复前后：

| 项 | 修复前 | 修复后 |
| --- | --- | --- |
| 内核 gid | 0 | **7890** |
| `192.168.1.4` 重定向包数 | 24 万，持续增长 | **0–2** |
| conntrack | 4,515 | 205 |
| `www.baidu.com` | `000` / 5.9 s | `200` / 0.03 s（连续 6 次均值） |
| `www.google.com` | `200` | `200` / 1.3–1.8 s |
| LAN 客户端（Mac）| 国内打不开 | `200` / 0.04 s，Google `200` / 0.8 s，ping 百度 0% 丢包 |
| 内核 CPU | 91% | 不再是榜首（首位是 `miwifi-roam` 8.3%） |
| 内核 RSS / 可用内存 | 25 MB / 21 MB | 22.6 MB / 30.9 MB |

还做了一次「模拟刚断电」的验证：手动 `sed -i '/^shellcrash:/d' /etc/passwd` 删掉用户，再 `/etc/init.d/shellcrash restart` —— 补丁自己把用户建回来，内核仍是 gid 7890，国内依旧 200。

最后做了一次**真机断电重启**（`reboot`，23:10 下发）：3 分钟后内核启动，`Gid: 7890`，用户由补丁在开机首次启动时重建，重定向计数 7、conntrack 196，网关与 LAN 客户端国内国外全部正常 —— 开机顺序 bug 不再复现。

#### 8、边界与风险

| 风险 | 后果 | 应对 |
| --- | --- | --- |
| 升级 ShellCrash | `starts/shellcrash.procd` 被覆盖，补丁丢失 | 升级后重打一次补丁，或升级后确认 `/proc/$(pidof CrashCore)/status` 的 Gid 是否为 7890 |
| 换内核版本（换 `crashcore`） | `default_mark` 可能开始生效，两层豁免叠加 | 无害；但若改回 `USER=root`，仍要靠 gid 那条 |
| `firewall_area=5`（主旁转发） | 走的是 `fw_start.sh` 分支，不使用本机代理用户 | 该模式下没有本机代理，不存在此自环 |
| 把 `-s $host_ipv4` 那条 REDIRECT 删掉 | 也能断环，但路由器自身就不再走代理 | 可作为应急手段；不如 gid 方案彻底 |

真正的教训是：**`/etc` 是 ramfs 的设备上，任何「依赖 `/etc` 里已有状态」的启动分支，都要假设该状态不存在。** 这次的 bug 不是配置写错，而是一句 `grep` 与一次 `useradd` 的先后顺序。

### 十六、断电重启后代理整个没起来：一次失败留下的 `.start_error` 把自启永久锁死

#### 1、现象：代理层消失，但网络层完好

2026-10-28 晚，设备早上断电、晚上通电后，接入它的终端国内国外都访问不了。登进去看到的是一组很干净的对照：

| 检查项 | 结果 |
| --- | --- |
| `pidof CrashCore` | 空 |
| `iptables -t nat -L shellcrash` | `No chain/target/match by that name` |
| `ip route` / WAN 地址 | 正常，默认路由在 |
| ping 网关 / `223.5.5.5` | 0.9 ms / 14 ms |
| 路由器本机 `curl http://www.baidu.com` | 200 / 0.03 s |

网络层完全正常，缺的只是「代理内核 + 它自己那几条 iptables 链」。这组特征把范围从「网络故障」直接缩到「ShellCrash 没起来」。

#### 2、先找失败证据，不要先改配置

ShellCrash 的运行时目录是 `/tmp/ShellCrash`（tmpfs，每次开机重建）。里面有两个关键文件：

- `/tmp/ShellCrash/ShellCrash.log` —— 脚本自己的流水账；
- `/tmp/ShellCrash/core_test.log` —— 启动失败时把内核输出重定向到这里。

这次的两份日志把因果写得很清楚：

```
2026-10-28_21:26:00~自定义配置文件校验失败，请检查【/data/ShellCrash/jsons/】文件！
2026-10-28_21:26:00~尝试使用基础配置文件启动~
2026-10-28_21:26:34~服务启动失败！请查看报错信息！详细信息请查看/tmp/ShellCrash/core_test.log
2026-10-28_21:26:34~FATAL[0000] decode config at /tmp/ShellCrash/jsons/route.json:
                    invalid character '"' after object key:value pair: row 4693, column 3
```

那句「请检查【/data/ShellCrash/jsons/】文件！」是**误导**：`singbox_modify.sh` 的 `test_json()` 用 `grep -Eo 'cust.*\.json'` 从报错里反推文件名，这次报错里根本没有 `cust_`，反推结果为空，路径就退化成了目录本身。真正坏的是自动生成的 `/tmp/ShellCrash/jsons/route.json`。

#### 3、直接原因：合并后的 `route.json` 少一个逗号

`route.json` 的生成方式是：先写一个 `{`，再把订阅配置里的 `route` 段拼进去，最后 `normalize_and_finalize_jsons` 补上收尾的 `}`。故障现场这份文件 9,385 行 / 266,104 B，而正常生成只有 4,693 行 / 133,054 B —— **正好两倍**。第 4693 行附近长这样：

```json
    "final": "节点选择",
    "auto_detect_interface": true
  }
  "route": {
```

同一个 `route` 段被拼了两遍，接缝处没有逗号，JSON 就在这里断掉。

#### 4、为什么一次坏工件能挡住以后所有开机

`/data/ShellCrash/starts/bfstart.sh` 开头第二件事：

```sh
#当上次启动失败时终止自启动
[ -f "$CRASHDIR"/.start_error ] && exit 1
```

失败时 `starts/start_error.sh` 会 `touch "$CRASHDIR"/.start_error`。关键在于 **`/data` 是 ubifs，这个标记跨重启保留** —— `/tmp` 里的坏配置早随重启没了，标记却还在。

于是链路变成：

```
开机 → init.d 的 start_service → bfstart.sh → 见到 .start_error → exit 1
                             → procd 没有实例可起 → fw_start.sh 不执行 → 防火墙链不存在
```

`start.sh` 第 40 行确实有 `rm -f "$CRASHDIR"/.start_error`，但**开机路径不经过 `start.sh`**，它直接走 init.d 的 `start_service()`；`boot_guard.sh` 的写法是 `[ -f .start_error ] && exit 0`，也不会去清。所以这是一个纯锁存：一次失败 = 永久禁用，直到有人手工 `rm`。

#### 5、坏工件是怎么来的：sed 地址区间会输出每一处匹配

`starts/singbox_modify.sh` 的 `extract_base_jsons()`：

```sh
"$TMPDIR"/CrashCore format -c $core_config >"$TMPDIR"/format.json
...
cat "$TMPDIR"/format.json | sed -n '/"route":/,/^\(  "[a-z]\|}\)/p' | sed '$d' >>"$TMPDIR"/jsons/route.json
```

`sed -n '/起点/,/终点/p'` 不是「只取第一段」，而是**每遇到一个起点就再输出一整段**。只要 `format.json` 里出现两处 `"route":`，同一个段就被拼两遍。

这条可以离线复现：把正常 `route.json` 的段复制两份拼起来，`CrashCore check` 报的正是 `row 4693, column 3`，与开机日志逐字相同；把第二段截掉再补 `}`，`check` 立刻回到 0。

顺带一个验证上的坑：用 `CrashCore format -c` 单文件校验**抓不到**这种坏文件——Go 的 `json.Decoder` 默认只解第一个值、忽略尾部多余内容。只有接缝落在外层对象内部（也就是这次的情况）才会报语法错。要判断合并配置是否可用，应当用 `CrashCore check -D <BINDIR> -C <jsons 目录>`，走的是真实启动时的路径。

#### 6、修复：先恢复，再从两头堵死

立即恢复不用改任何配置：

```sh
rm -f /data/ShellCrash/.start_error
/etc/init.d/shellcrash restart
```

持久化修复分两处：

1. **开机清标记**（`/data/shellcrash_init.sh` 的 `init()`，放在 `auto_start` 之前）：每个启动周期清一次 `.start_error`，用 `/tmp/ShellCrash/.boot_marker_cleared` 当「本轮已清过」的旗标。
   为什么必须有旗标：`boot_guard.sh` 每分钟都会调用这个脚本（无参数时走 `init &`），如果无条件清标记，一次配置真坏就会变成每分钟重跑一遍 30 秒启动流程的风暴。旗标在 `/tmp`，随重启消失，语义正好是「每轮开机只原谅一次」。
2. **提取去重**（`starts/singbox_modify.sh`）：提取完立刻检查是否存在第二处 `"route":`，有就从那行截到文件尾，收尾的 `}` 交给 `normalize_and_finalize_jsons` 补。

```sh
dup=$(grep -n '"route":' "$TMPDIR"/jsons/route.json | sed -n '2p' | cut -d: -f1)
[ -n "$dup" ] && sed -i "${dup},\$d" "$TMPDIR"/jsons/route.json
```

#### 7、验证

- 离线造坏文件 → `CrashCore check` 退出 1，报 `row 4693, column 3`；跑一遍去重逻辑 → 退出 0，行数回到 4,693。
- 停掉内核、`touch .start_error`、删掉 `/tmp` 旗标，再执行 `sh /data/shellcrash_init.sh`：标记被清、内核重新拉起、`Gid: 7890`，`conntrack` 里落 `127.0.0.1:7892` 的条目 0 条。（内核在跑时这条命令不会进 `init`，手动触发要写 `sh /data/shellcrash_init.sh init`。）
- 真机完整重启（`sync; reboot`）：新 uptime、新 pid，`.start_error` 不存在、旗标随本次开机重建、`Gid: 7890`、链齐全、自环 0 条、面板与国内外连通性全部正常；详细数字见文末「实测记录」。
- 恢复后路由器本机 `baidu` 200 / 0.05 s、`google` 200 / 0.97 s、`youtube` 200 / 4.1 s；LAN 客户端 `baidu` 0.058 s、`qq` 0.072 s、`taobao` 0.159 s、`google` 0.79 s、`youtube` 2.06 s。

#### 8、边界与风险

| 风险 | 后果 | 应对 |
| --- | --- | --- |
| 升级 ShellCrash | `shellcrash_init.sh` 与 `starts/singbox_modify.sh` 里的补丁被覆盖 | 升级后重打，或至少确认 `init()` 里还有清标记那段 |
| 配置长期坏 | 每轮开机只尝试一次就停，不会自愈 | 这是有意的：宁可停下留证据，也不要在 178 MB 的设备上每分钟重跑一遍启动流程 |
| WAN 地址变化 | `shellcrash_out` 里 `-s <本机 WAN IP>` 那条会跟着变（这次就由 `192.168.1.4` 变成了 `192.168.1.3`） | `fw_start.sh` 每轮按当前地址重算；真正兜底的是 `--gid-owner 7890` 那条，与 IP 无关 |

这轮和上一轮正好互补：上一轮是「`/etc` 里的状态每次开机都可能是空的」，这一轮是「`/data` 里的状态**会留下来**」——一个失败标记放在 ramfs 上无害，放在 ubifs 上就是一道永久闸门。

## 实测记录

- 设备：OpenWrt 18.06-SNAPSHOT，Linux 4.4.60，ARMv7 双核，`MemTotal 182,868 kB`，无 swap；`/data` 23,852 kB，安装面板后剩 5,236 kB（77%）。
- ShellCrash：`crashcore='singboxr'`，`redir_mod='Redir'`，`dns_mod='route'`（原 `redir_host`，2026-10-25 为启用 `cn` 规则集切换），`firewall_mod='iptables'`，`mix_port=7890`，`db_port=9999`。sing-box 内核 `1.13.0-alpha.27-reF1nd.1`，二进制 26,607,764 B。
- 规则集：`ruleset/cn.srs` 454,866 B（geosite-cn，9,331 个域名），由 ShellCrash 在 `dns_mod=route` 下生成 `add_rule_set.json` 并预下载；`/data` 占用 79%。`ip_cidr` 4,507 条来自设备自带 `cn_ip.txt`。
- DNS 分流效果：`www.cebbank.com` 内核与国内解析器同答 `223.71.59.132`；`www.cmbchina.com` 经内核 5.6 s → 0.84 s；`zhihu.com` 10 次冷查询 4 s → 0 s；`www.google.com` 仍为真实地址 `142.251.x.x`。
- 监听：`9999/tcp`（clash_api + UI）、`7890/tcp`（mixed）、`1053/tcp+udp`（dns-in），全部属于 `CrashCore` 进程。
- 内核二进制：`/tmp/ShellCrash/CrashCore` 是软链，`/proc/<pid>/exe -> /data/ShellCrash/CrashCore.raw`；无 `cache_file`、`/data` 下无 cache 数据库。
- 开机链：`crond -f -c /etc/crontabs -l 5` 常驻；`/etc/crontabs/root` 9 行，位于 ubifs，跨重启保留；无 `/etc/fake-hwclock.data`，NTP 用 `0-3.pool.ntp.org`。
- 冷启动实测：02:51:46 通电 → 02:53:21 内核进程出现（95 秒，无人工干预）→ 代理 google 200、直连 baidu 200、面板 200；`rc.d` 由守护链重建，crontab 与任务表均 9 行；重启后节点回到默认 `01-Hong Kong-Trojan`。
- 运行态：RSS 17,516–20,708 kB，8 线程，fd 57–112，连接数 20–40；`GOMEMLIMIT=32MiB`、`GOGC=30` 生效。
- 内存对照：3 节点 16.0 MB → 38 节点 17.7 MB → 50 节点 17.5 MB（空载）→ 压测后 20.4 MB。
- 加载 `cn` 规则集后：空载 14.8 MB（稳态 14–17 MB 区间内），30 并发压测峰值 22.3 MB、最低可用内存 27 MB，`oom-killer` 0 条；内存上限 `GOMEMLIMIT=32MiB`、`GOGC=30` 未变。
- 吞吐/CPU：直连 48 Mbps / 0.16 核；代理 18–30 Mbps / 1.0–1.5 核（详见第九节表格）。
- 并发压测：8 路 × 20 MB 共 160 MB / 28 s（≈44.6 Mbps），8/8 返回 200，CPU 22.7 s；40 并发短请求 40/40 返回 204；100 次 DNS 100/100（约 1 s）；峰值 RSS 21.3 MB、最低可用内存 21.1 MB、峰值 fd 147；15 秒后 RSS 17.9 MB、可用 31.5 MB，`oom-killer` 记录 0。
- 节点：订阅 101 个（50 trojan + 51 anytls）；固定中继后 38 个 trojan 可用、12 个失败；selector 51 项，默认 `01-Hong Kong-Trojan`。
- DNS：`google` → `142.251.154.119`，`youtube` → `142.251.157.4`，`baidu` → `111.45.11.5`，`bilibili` → `183.232.239.19`。
- 透明代理：路由器本机 `curl` google/baidu 均 200；LAN 终端强制路由经路由器访问 google 200。
- 防火墙：nat 表 60 条规则；`mangle` 为 0（Redir 模式的预期结果）。
- crontab：9 行，与 `configs/task/cron` 一致；`/etc/rc.d/S99shellcrash` 与 `/etc/init.d/shellcrash` 均存在。
- 日志：仅 01:28–01:29 有历史 FATAL，来自部署 50 节点配置时 `udp` 字段写错导致的连续失败，之后无新错误。
- 自环事故（2026-10-26 断电重启后）：`Gid: 0`；conntrack 3,793 条里 3,510 条回复侧为 `127.0.0.1:7892`，`-s 192.168.1.4` REDIRECT 计数 124K 且 8 秒涨 1K+；`mark 0x1ed6` 豁免仅 753 包（等于 DNS 量）；内核 91% CPU、按进程统计 1,549 个 socket（其中 756 个 `FIN_WAIT1`）、RSS 25 MB；吞吐 3 KB/s。临时 `-I shellcrash_out 1 -j RETURN` 后国内立即 200（0.07 s）。
- 自环修复后：`Gid: 7890`，本机 REDIRECT 计数 0–2，conntrack 205，内核 RSS 22.6 MB、可用内存 30.9 MB，`oom-killer` 0 条；国内 6 连发全 200（0.028–0.033 s），Google 3 连发全 200（1.3–1.8 s）。
- `default_mark` 对照实测：合并配置里确有 `"default_mark": "0x1ed6"`，但三次直连请求前后 `mark 0x1ed6` 豁免计数 931 → 931 不变、REDIRECT 计数 247K → 249K；说明该内核版本上 `default_mark` 未落到 direct 出站 socket。
- 断电复现验证：`sed -i '/^shellcrash:/d' /etc/passwd` 删掉用户后 `/etc/init.d/shellcrash restart`，补丁自动重建 `shellcrash:x:0:7890:::`，内核仍为 `Gid: 7890`，国内 200 / 0.04 s。
- 真实断电重启复验（2026-10-26 23:10 `reboot`）：3 分钟后内核 pid 1557，`Gid: 7890`；`/etc/passwd` 里的 `shellcrash:x:0:7890:::` 由补丁在开机首次启动时重建，`/etc/init.d/shellcrash` 是打过补丁的版本。
- 重启后指标：`-s 192.168.1.4` REDIRECT 计数 7、conntrack 196（其中落 `127.0.0.1:7892` 仅 5 条，即本机 curl 自身被劫持的正常量）；`cn.srs` 468,767 B 未变；内核 RSS 19.6 MB、可用内存 32 MB、`oom-killer` 0 条；`/connections` 中 `rule_set=cn => route(direct)` 15 条、`final` 15 条。
- 重启后功能：网关本机 国内 4 连发全 200（0.031–0.061 s）、`zhihu` 302 / 0.31 s、`cmbchina` 200 / 1.2 s、`google` 200 / 1.7 s；LAN 客户端（Mac）`baidu` 200 / 0.05 s、`zhihu` 302、`cmbchina` 200 / 1.2 s、`google` 200 / 2.1 s、`youtube` 200 / 2.8 s，连续 6 次国内 200（0.037–0.152 s）。
- 启动失败锁死事故（2026-10-28 晚开机后）：`pidof CrashCore` 空、`shellcrash`/`shellcrash_out` 链均不存在，而默认路由正常、网关 0.958 ms、`223.5.5.5` 14 ms、本机 `baidu` 200 / 0.031 s；`/data/ShellCrash/.start_error` 0 B（21:26 创建，跨重启保留）。
- 坏配置现场：`/tmp/ShellCrash/jsons/route.json` 9,385 行 / 266,104 B，`grep -c '"route":'` = 2；正常生成 4,693 行 / 133,054 B、只有 1 处。接缝在第 4693 行 `  }` 之后紧跟 `  "route": {`，缺逗号；`core_test.log` 报 `invalid character '"' after object key:value pair: row 4693, column 3`。
- 离线复现与修复对照：按「段拼两遍 + 收尾 `}`」造的坏文件，`CrashCore check -D /data/ShellCrash -C <dir>` 退出 1 且报错文字与开机日志逐字一致；跑补丁的去重两行后行数回到 4,693、`check` 退出 0。同一份坏文件用 `CrashCore format -c` 单文件校验却返回 0，说明单文件校验不可用于判断合并配置。
- 真机重启验证补丁（2026-10-29 01:20 `sync; reboot`）：开机后 `/proc/uptime` 144 s、CrashCore pid 2072（重启前 3283）、`/data/ShellCrash/.start_error` 不存在、`/tmp/ShellCrash/.boot_marker_cleared` 由本次开机新建；`Gid: 7890`、RSS 18,288 kB、8 线程；`shellcrash`/`shellcrash_out` 链重建完整（`-s 192.168.1.3` 与 `--gid-owner 7890` 两条豁免都在）；`dport=7892` 的 conntrack 0 条、总数 159；crontab 9 行；面板 307、`/version` 返回 `sing-box 1.13.0-alpha.27-reF1nd.1`；`节点选择` 组延迟 19 ms。
- 重启后连通性：路由器本机 `baidu` 200 / 0.21 s、`google` 200 / 0.75 s、`youtube` 200 / 1.02 s；LAN 客户端（Mac，`192.168.30.121`，网关 `192.168.30.1`）`baidu` 200 / 0.09 s、`google` 200 / 0.59 s、`youtube` 200 / 0.94 s。
- 清标记逻辑的定向验证（不依赖重启）：`touch .start_error` 且删掉 `/tmp` 旗标后执行 `sh /data/shellcrash_init.sh init`，`.start_error` 被清、旗标新建；`auto_start` 随即走了一轮 `start.sh stop` → `/etc/init.d/shellcrash start`（01:34:31 停、01:34:48 起），新 pid 854 仍为 `Gid: 7890`。
- 旗标的一次性：旗标存在时再造 `.start_error` 并执行 `init`，`.start_error` 保留不动、旗标 mtime 不变、CrashCore pid 不变——同一轮内不会反复重试。
- 脚本调用方式：`sh /data/shellcrash_init.sh` **不带参数**时，末尾 `case` 的默认分支只在 `pidof CrashCore` 为空时才 `init &`；内核在跑时这条命令什么都不做。要手动触发一轮开机流程必须显式传 `init`。
- 远程重启的坑：该 BusyBox 没有 `nohup`，`nohup sh -c 'sleep 3; reboot' &` 只会得到 `nohup: not found`，加 `>/dev/null 2>&1` 后完全静默，uptime 继续增长却看不出没重启。要么前台 `sync; reboot`，要么先 `command -v nohup` 确认。
- 自愈验证：`start.sh stop` 后 `touch /data/ShellCrash/.start_error`、删掉 `/tmp/ShellCrash/.boot_marker_cleared`，执行 `sh /data/shellcrash_init.sh`——标记被清、内核重新拉起，procd 实例 `"user": "shellcrash"`、`Gid: 7890`、RSS 20.4–21.4 MB、`conntrack` 落 `127.0.0.1:7892` 0 条。
- 恢复后连通性：路由器本机 `baidu` 200 / 0.050 s、`google` 200 / 0.970 s、`youtube` 200 / 4.14 s；LAN 客户端（Mac）`baidu` 200 / 0.058 s、`qq` 302 / 0.072 s、`taobao` 200 / 0.159 s、`google` 200 / 0.793 s、`youtube` 200 / 2.06 s。
- WAN 地址漂移：本次开机上游 DHCP 把 WAN 从 `192.168.1.4` 改成 `192.168.1.3`，`fw_start.sh` 自动把 `shellcrash_out` 的 `-s 192.168.1.3` 与 `REDIRECT` 规则改成新地址，无需手工改配置。

## 参考资料

- ShellCrash 仓库与文档：<https://github.com/juewuy/ShellCrash>
- sing-box 文档（DNS server / clash_api / route）：<https://sing-box.sagernet.org/>
- sing-box 配置格式中 DNS 段的新 schema（`type` / `server` / `server_port`）：<https://sing-box.sagernet.org/configuration/dns/server/>
- 前作：[ShellCrash DNS 覆写导致节点全部超时](./2026-10-22-ShellCrash-DNS覆写覆盖订阅DNS-节点全部超时的排查与修复.md)
- 前作：[ShellCrash 用 user.yaml 接管订阅 DNS，以及必补的 listen 行](./2026-10-24-ShellCrash保留机场订阅自带DNS的方法-防阻断调整后节点全超时的修复.md)
- 内存构成与方案取舍：[小内存路由器跑代理的轻量方案对比](../2026-10-24-小内存路由器跑代理的轻量方案对比-内核内存构成与GOMEMLIMIT及sing-box与Xray与ss-redir四档取舍.md)
- 「ping 谷歌不通但网页能开」的解释与替代验证命令：[透明代理下 ICMP 为什么不会被代理](../../network/2026-10-25-开透明代理后ping不通但网页能开-ICMP为什么不会被代理.md)
