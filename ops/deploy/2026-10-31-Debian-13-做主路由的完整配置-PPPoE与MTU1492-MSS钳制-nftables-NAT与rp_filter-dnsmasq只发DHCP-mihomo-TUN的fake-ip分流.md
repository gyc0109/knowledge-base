---
title: Debian 13 做家用主路由的逐条配置：每个文件解决什么问题、产生什么效果、怎么验证，含网卡固定命名、PPPoE 与 MTU 1492、MSS 钳制在 nftables 的正确位置、rp_filter 必须关、dnsmasq 只发 DHCP、mihomo TUN 与 fake-ip、TPROXY 补硬编码 IP（Telegram）的盲区、IPv6 的三种开法与 accept_ra=2 这个坑，以及光猫改不了桥接时的退路配置
date: 2026-10-31
category: ops/deploy
tags: [Debian, 主路由, 软路由, 旁路由, PPPoE, MTU, MSS, nftables, NAT, dnsmasq, DHCP, mihomo, TUN, fake-ip, TPROXY, Telegram, systemd-networkd, rp_filter, 网络配置, I210, IPv6, DHCPv6-PD, RA, radvd]
status: open
---

> **现行完整方案（2026-11-14）**：VLAN 41 的 WAN 子接口写法、交换机 VLAN 10、切换 Runbook 与回退顺序见 [家庭软路由与 NAS 完整实施方案](2026-11-14-家庭软路由与NAS完整实施方案-光猫桥接VLAN41与PPPoE-交换机VLAN10与trunk-nftables的NAT与MSS钳制-dnsmasq只发DHCP-mihomo的TUN与fake-ip分流-IPv6方案A-带闸门的切换Runbook与回退顺序.md)。本篇保留为每项配置「为什么这么写」的推导过程。

## 问题

用一台装了 Debian 13 的 x86 机器代替光猫拨号，做家庭主路由。配置项本身不多，但每一项都对应一个具体的故障模式：写得不对时，症状往往指向别的地方——比如「能 ping 通但网页打不开」，真正的原因是内核对 TUN 回包做了反向路径过滤。

所以需要的不是一份配置清单，而是**每一项做了什么、为什么必须这么写、生效后能看到什么变化、怎么单独验证它**。这样出问题时能按层定位，而不是从头读一遍配置。

## 结论

七块配置，按依赖顺序排列。每一块的作用和「没它时的症状」：

| 顺序 | 配置文件 | 解决什么问题 | 没有它会怎样 |
| --- | --- | --- | --- |
| 1 | `/etc/systemd/network/10-wan.link`、`11-lan.link` | 把 `enp3s0` 这类会变的网卡名固定成 `wan0` / `lan0` | 重启后网卡改名，所有按名字写的配置集体失效 |
| 2 | `20-wan.network`、`30-lan.network` | 让两个接口各自拿到正确的状态：WAN 无 IP，LAN 有静态 IP | 接口不 up，或 WAN 抢默认路由 |
| 3 | `/etc/ppp/peers/dsl-provider` + `pppoe.service` | 在 WAN 口上建 PPPoE 会话，拿到公网地址 | 没有 `ppp0`，整机无外网 |
| 4 | `/etc/sysctl.d/99-router.conf` | 开启转发，关掉反向路径过滤 | 内网出不去，或 TUN 流量的回包被静默丢弃 |
| 5 | `/etc/nftables.conf` | NAT 伪装、放行内网转发、钳制 TCP MSS | 内网无 NAT 上不了外网；大包被丢导致部分网站卡死 |
| 6 | `/etc/dnsmasq.d/lan.conf` | 只做 DHCP，把 DNS 让给代理软件 | 终端拿不到地址，或两个进程抢 53 端口 |
| 7 | `/etc/mihomo/config.yaml` | TUN 接管全流量，fake-ip 做域名分流 | 代理不生效，或 DNS 解析循环 |

三个最容易漏的硬参数，每个都能单独造成「看起来配好了但用不了」：

- **PPPoE 的 `mtu 1492`** + **nftables 里的 MSS 钳制**，两者缺一不可。
- **`net.ipv4.conf.all.rp_filter = 0`**，否则 TUN 回包被内核当伪造包丢掉。
- **MSS 钳制规则必须放在 forward 链的 `accept` 之前**，放后面等于没写。

七块之外还有一个可选项：**IPv6**。它不属于「接线就能用」的部分，开法有三种、代价差别很大，见第十二节。默认建议是「只让 7040 自己有 v6，内网不碰」，等 IPv4 全部跑稳、确认节点支持 v6 之后再考虑升完整双栈。

## 详细分析

### 零、动手顺序与依赖关系

七块配置之间是有依赖的，顺序错了会白折腾：

```text
① 网卡命名  ──→  ② 接口地址  ──→  ③ PPPoE 拨号
                      │                 │
                      ▼                 ▼
                  ⑥ DHCP 下发  ──→  ④ 内核转发  ──→  ⑤ NAT / 防火墙
                                            │
                                            ▼
                                     ⑦ 代理与 DNS 分流
```

原则：**下层不通不要配上层**。网卡名没定就配接口，改个名字全要重来；拨号没成就配 NAT，无法区分是 NAT 错还是链路错；转发没开就配代理，会误判成规则问题。

每一节都按同一个骨架写：**做什么 → 怎么做 → 为什么 → 效果 → 验证**。

---

### 一、网卡命名：把会变的设备名固定下来

**做什么**：把内核分配的网卡名（`enp3s0`、`enp0s31f6` 这类）替换成固定的 `wan0` 和 `lan0`，绑定依据是 MAC 地址。

**怎么做**：

```ini
# /etc/systemd/network/10-wan.link
[Match]
MACAddress=00:11:22:33:44:55
[Link]
Name=wan0
```

```ini
# /etc/systemd/network/11-lan.link
[Match]
MACAddress=66:77:88:99:aa:bb
[Link]
Name=lan0
```

MAC 用 `ip -br link` 查。PCIe 网卡插在哪个槽、有没有换过槽、有没有加新卡，都会影响内核给的名字，但 MAC 不会变（除非换卡）。

**为什么**：网卡名由「固件枚举顺序 + PCI 槽位 + 内核版本」共同决定。给机器加一块 PCIe 网卡之后，板载口可能从 `eth0` 变成 `enp0s31f6`，新卡变成 `enp3s0`——所有按名字写的配置在下次重启时集体失效。表现是「重启完没网了，进系统一看配置文件原封不动」，非常容易误判成配置丢了。

用 MAC 绑定还有一个好处：双口卡的两个口 MAC 通常连续，插反了也只是两个口互换，改一行 `.link` 就能调回来。

**效果**：`ip -br link` 里出现 `wan0` 和 `lan0`，且重启、换 PCIe 插槽后名字不变。

**验证**：

```bash
udevadm trigger --action=change
ip -br link | grep -E 'wan0|lan0'
```

如果名字没变，检查 `.link` 文件名是否排在其它 `.link` 之前（`10-`、`11-` 前缀就是为排序），以及 MAC 是否抄错大小写（不敏感，但要有冒号分隔）。

**这一步必须最先做**，否则后面每改一次网卡都要同步改一圈配置。

---

### 二、接口：WAN 不配 IP，LAN 配静态

**做什么**：给两个接口套上地址策略——WAN 口不配 IP（交给 PPPoE），LAN 口固定成 `192.168.1.10/24`。

**怎么做**：

```ini
# /etc/systemd/network/20-wan.network
[Match]
Name=wan0
[Network]
ConfigureWithoutCarrier=yes
LinkLocalAddressing=no
IPv6AcceptRA=no
```

```ini
# /etc/systemd/network/30-lan.network
[Match]
Name=lan0
[Network]
Address=192.168.1.10/24
ConfigureWithoutCarrier=yes
```

**逐项说明**：

| 配置项 | 作用 | 不写的后果 |
| --- | --- | --- |
| `ConfigureWithoutCarrier=yes` | 没插网线也进入 configured 状态 | 开机时序上「线插着但配置没生效」，做 VLAN 子接口和网桥时更明显 |
| `LinkLocalAddressing=no` | WAN 口不配 `169.254.x.x` | 会多出一条链路本地地址，`ifconfig` 输出混乱，个别服务绑错地址 |
| `IPv6AcceptRA=no` | 不接收运营商的 IPv6 路由通告 | 终端悄悄拿到 IPv6 默认路由，国外流量走 IPv6 直连绕过代理 |
| `Address=` | LAN 口静态地址 | 每次开机地址可能变，DHCP 下发的网关就不对了 |

**为什么 WAN 口不配 IP**：PPPoE 是二层协议，`ppp0` 是它建出来的逻辑接口，公网地址落在 `ppp0` 上。如果 WAN 口也配了静态 IP，内核会同时装两条默认路由，出网走哪条取决于 metric，表现为「有时通有时不通」。

**效果**：

```text
wan0: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 state UP
      link/ether 00:11:22:33:44:55
      （没有 inet 行）
lan0: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 state UP
      inet 192.168.1.10/24
```

**验证**：

```bash
networkctl status wan0
networkctl status lan0
ip -br addr show
```

**顺带要做的两件事**（否则上面的配置不生效）：

```bash
systemctl enable --now systemd-networkd
systemctl disable --now NetworkManager    # 如果装了桌面环境
```

一个接口只能有一个管理者。NetworkManager 也在管这块网卡时，表现是「配置写对了，但地址还是 DHCP 来的」，而且 `networkctl` 显示的配置和实际地址对不上。

---

### 三、PPPoE：在 WAN 口上建会话

**做什么**：用 `pppd` 在 `wan0` 上发起 PPPoE 会话，拿到公网 IP，生成 `ppp0` 接口。

**怎么做**：

```bash
apt install ppp pppoe
```

```ini
# /etc/ppp/peers/dsl-provider
plugin rp-pppoe.so
nic-wan0
user "宽带账号"
noauth
persist
maxfail 0
mtu 1492
mru 1492
```

```ini
# /etc/systemd/system/pppoe.service
[Unit]
Description=PPPoE WAN
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/bin/pon dsl-provider
ExecStop=/usr/bin/poff dsl-provider

[Install]
WantedBy=multi-user.target
```

```bash
systemctl daemon-reload
systemctl enable --now pppoe
```

**逐项说明**：

| 参数 | 作用 | 说明 |
| --- | --- | --- |
| `plugin rp-pppoe.so` | 加载 PPPoE 插件 | 不写就是普通 PPP（串口/PPTP），拨不通 |
| `nic-wan0` | 指定物理口 | 必须和 `.link` 里固定的名字一致 |
| `user` | 宽带账号 | 密码在 `/etc/ppp/chap-secrets` 或 `pap-secrets` 里 |
| `noauth` | 不要求对端认证 | 运营商侧不做认证，加了会卡在协商阶段 |
| `persist` | 断线自动重拨 | 家用必备，否则运营商踢线后要手工重拨 |
| `maxfail 0` | 永不放弃重拨 | 配合 `persist`，避免连续失败几次就放弃 |
| `mtu 1492` / `mru 1492` | 链路 MTU | 见下 |

**为什么 MTU 是 1492**：PPPoE 在以太网帧上又套了一层 8 字节的 PPPoE 头，所以能承载的 IP 包最大 1500 - 8 = 1492。不改的话，本机会按 1500 发包，超过 1492 的部分要么被分片、要么被中间设备丢弃。

典型症状：**首页能打开，点进二级页面转圈**；或者能 ping 通，但 HTTPS 握手卡住。原因是路径 MTU 发现依赖 ICMP "fragmentation needed"，而很多链路上的 ICMP 被过滤，发送端永远收不到「请发小一点」的提示。

**`mtu 1492` 只是请求值，最终以协商结果为准。** 同一家运营商不同局向，`ip link show ppp0` 可能显示 1492，也可能显示 1480——PPPoE 外层再套 VLAN 的线路常见 1480。判断链路是否正常**不能照抄文档里的数字**，要以实际值为准：

```bash
MTU=$(cat /sys/class/net/ppp0/mtu); echo "实际 MTU=$MTU"
ping -M do -s $((MTU-28)) -c1 -W2 223.5.5.5   # 恰好等于 MTU，应通
ping -M do -s $((MTU-27)) -c1 -W2 223.5.5.5   # 多 1 字节，应不通
```

MSS 钳制用的 `rt mtu` 会自动跟随这个实际值，所以协商成 1480 时不需要改任何规则；反过来，把 peers 文件写死 1492、实际却是 1480 也不会出问题——**真正要保证的是钳制规则存在**，而不是那个数字。

**为什么用 `Type=oneshot`**：`pon` 把 `pppd` 拉起后就返回，进程由 `pppd` 自己 daemon 化。用 `forking` 需要 PIDFile，配不好会误判启动失败；`oneshot` + `RemainAfterExit=yes` 的语义是「执行一次，之后视为一直在运行」，正好匹配。

**效果**：

```text
ppp0: <POINTOPOINT,MULTICAST,NOARP,UP,LOWER_UP> mtu 1492   ← 协商值，1480 也正常
      inet 100.64.x.x peer 100.64.x.x/32
```

同时路由表多出一条 `default dev ppp0`。

**验证**：

```bash
ip addr show ppp0
ip route | head -3
journalctl -u pppoe -n 30 --no-pager
curl -s ifconfig.me          # 出口 IP 应是宽带地址
```

拨号失败时先看 `journalctl`：`LCP: timeout sending Config-Requests` 多半是 VLAN 或物理链路问题；`CHAP authentication failed` 是账号密码错。

---

### 四、内核参数：开转发、关反向路径过滤

**做什么**：让内核愿意转发不属于自己的包，并且不因为「源地址看起来不像从这进来的」就把回包丢掉。

**怎么做**：

```ini
# /etc/sysctl.d/90-router.conf（文件名必须排在 50-default.conf 之后）
net.ipv4.ip_forward = 1
net.ipv6.conf.all.forwarding = 0
net.ipv4.conf.all.rp_filter = 0
net.ipv4.conf.default.rp_filter = 0
net.ipv4.conf.*.rp_filter = 0        # 关键：逐接口再设一次
```

```bash
sysctl --system
# 逐接口确认，不能只看 all/default
for f in /proc/sys/net/ipv4/conf/*/rp_filter; do echo "$f = $(cat $f)"; done
```

**逐项说明**：

| 参数 | 作用 | 不设的后果 |
| --- | --- | --- |
| `ip_forward = 1` | 允许转发 | 内网设备完全出不去，`ping` 网关通但上不了网 |
| `ipv6.conf.all.forwarding = 0` | 不做 IPv6 路由 | IPv6 流量绕过代理直连，出现「翻了个寂寞」 |
| `rp_filter = 0` | 关闭反向路径过滤 | **能 ping 通但网页打不开**，日志里什么都没有 |

**为什么必须关 `rp_filter`**：反向路径过滤的逻辑是「收到一个包，假设它是源地址的回程，会不会从同一个接口出去」；不一致就判定为源地址伪造并丢弃。

在 TUN 模式下，包的路径天然是不对称的：内网终端把包发给 7040，7040 交给 `tun0`；mihomo 从 `tun0` 读出、改写后，用它自己的 socket 从 `ppp0` 发出去；回程包从 `ppp0` 进来，再写回 `tun0`。内核按「进来是 `ppp0`、按源地址回程却是 `tun0`」判定为非法，直接丢弃。

**这个坑最难查的地方在于它没有任何日志**。它发生在内核路由层，netfilter 看不到，应用层更看不到。表现和「DNS 没配好」「防火墙没放行」完全一样。

判断方法：

```bash
nstat -az | grep -i IpInAddrErrors    # 数值在涨
dmesg | grep -i martian               # 有时会有 martian source 记录
```

改成 0 后立刻恢复，`nstat` 的计数停止增长。

**只写 `all` 和 `default` 往往不够**：Debian 的 `/usr/lib/sysctl.d/50-default.conf` 里有一条通配

```ini
net.ipv4.conf.*.rp_filter = 2
```

`systemd-sysctl` 会把 `*` 展开、给每个**已存在**的接口单独写一个值。内核判定时取 `all` 与「本接口值」中的较大者，于是 `all=0` 被接口上的 `2` 压过去，实际生效的是松散模式（loose）。功能上 loose 通常也能跑，但和设计意图不一致，而且 `nstat` 里会看到偶发的 `IPReversePathFilter` 计数。

要真正落到 0，必须在**文件号更大的**配置里用同样的通配再写一次（`90-router.conf` 排在 `50-default.conf` 之后）：

```ini
net.ipv4.conf.*.rp_filter = 0
```

这一步不会影响 `ppp0`、`tun0` 这类后来才创建的接口——它们继承 `default`，而 `default` 已经是 0。

**效果**：

```bash
sysctl net.ipv4.ip_forward              # = 1
sysctl net.ipv4.conf.all.rp_filter      # = 0
```

**验证**（在终端设备上）：

```bash
ping 223.5.5.5          # 先确认三层可达
```

此时能 ping 通说明转发链路成立，但还没有 NAT，真正的上网要等下一节。

---

### 五、nftables：NAT、放行、MSS 钳制

下图把第五节的三张表放回实际路径：内网包从 `lan0` 进 `forward` 链先做 MSS 钳制再放行，出 `tun0` 或 `ppp0`，只有出 `ppp0` 的包在 `postrouting` 被 `masquerade`。

```mermaid
flowchart LR
    TERM["内网终端"] --> LANIN["lan0 入站"]
    LANIN --> F1["forward ① tcp flags syn：maxseg size set rt mtu（MSS 钳制）"]
    F1 --> F2["forward ② ct state established,related accept"]
    F2 --> F3["forward ③ iifname lan0 accept"]
    F3 --> OUT{"出接口"}
    OUT -->|"代理 / TUN"| TUN["tun0 交给 mihomo"]
    OUT -->|"直连"| PPP["ppp0"]
    TUN --> MIH["mihomo 改写后从 ppp0 发出"]
    PPP --> NAT["nat postrouting：oifname ppp0 masquerade"]
    MIH --> NAT
    NAT --> WAN["公网"]
    WAN -.->|"回程包"| BACK["forward：iifname ppp0 oifname lan0 accept"]
    BACK -.-> LANIN
```

**做什么**：三件事——把内网出去的包做源地址伪装（NAT）、放行从内网发起的转发、改写 TCP 握手里的 MSS 值。

**怎么做**：

```nft
#!/usr/sbin/nft -f
flush ruleset

table inet filter {
    chain input {
        type filter hook input priority 0; policy drop;
        iif lo accept
        ct state established,related accept
        iifname "lan0" udp dport 53 accept
        iifname "lan0" tcp dport { 22, 53, 80, 443, 445, 2049, 8096 } accept
        iifname "lan0" udp dport 67 accept
        ip protocol icmp accept
        ip6 nexthdr icmpv6 accept
    }

    chain forward {
        type filter hook forward priority 0; policy drop;
        tcp flags syn tcp option maxseg size set rt mtu
        ct state established,related accept
        iifname "lan0" accept
        iifname "ppp0" oifname "lan0" accept
    }
}

table ip nat {
    chain postrouting {
        type nat hook postrouting priority srcnat; policy accept;
        oifname "ppp0" masquerade
    }
}
```

```bash
nft -f /etc/nftables.conf
systemctl enable nftables
```

**逐段说明**：

**`input` 链——保护本机**

| 规则 | 作用 |
| --- | --- |
| `policy drop` | 默认拒绝，只放行明确列出的 |
| `iif lo accept` | 允许本机内部通信 |
| `ct state established,related accept` | 允许已建立连接的返回包，否则 SSH 会被自己的规则切断 |
| `udp/tcp dport 53` | 放行 DNS，mihomo 要在 53 上监听 |
| `tcp dport { 22, 445, 2049, 8096 ... }` | SSH、SMB、NFS、Jellyfin |
| `udp dport 67` | DHCP 服务端口 |

**`forward` 链——放行转发**

| 规则 | 作用 |
| --- | --- |
| `tcp flags syn tcp option maxseg size set rt mtu` | 改写 SYN 包里的 MSS 为路径 MTU 对应的值 |
| `ct state established,related accept` | 回程包 |
| `iifname "lan0" accept` | 内网发起的转发全放行（代理和直连都走这里） |
| `iifname "ppp0" oifname "lan0"` | 从公网回内网的包 |

上表是最宽松的写法（内网发起的一律放行）。更严格的做法是按出接口放行：

```nft
iifname "lan0" oifname { "tun0", "ppp0" } accept
```

这样能顺手挡掉内网互访，但会带来一个副作用：**内网客户端 ping 外网会被丢掉**。ICMP echo 属于新连接，`ct state established,related` 管不到它；而路径 MTU 需要的 ICMP「fragmentation needed」差错包会被 conntrack 标成 related，不受影响。所以如果要做连通性排查，补一条即可：

```nft
iifname "lan0" icmp type echo-request accept
```

另一个值得加的是一条 DoT 阻断——客户端用 853 做加密 DNS 时会绕过 53 端口的劫持，拿到真实 IP 后直连，分流失效：

```nft
iifname "lan0" tcp dport 853 reject with tcp reset
```

**`nat` 表——源地址伪装**

```nft
oifname "ppp0" masquerade
```

只对从 `ppp0` 出去的包做伪装，内网互访不做 NAT——好处是抓包时能看到真实源 IP，排查「谁在占带宽」时不用反查 conntrack。

**MSS 钳制为什么必须放在第一条**：

nftables 的 `accept` 是终结性判决——包被 accept 之后，同一条链里剩下的规则不会再执行。所以如果写成：

```nft
iifname "lan0" accept                              # 先接受了
tcp flags syn tcp option maxseg size set rt mtu    # 这条永远看不到包
```

那么所有正常流量都直接放行，MSS 从来没被改写过，症状和完全没配一模一样。

**MSS 钳制的原理**：MTU 只约束本机发出的包，对端不知道你的链路只有 1492，它会按自己的 1500 发大包。所以要在 TCP 三次握手的 SYN 包里把 MSS 选项改小（1492 - 20 IP头 - 20 TCP头 = 1452），让对端主动发小包。`set rt mtu` 是让 nftables 按路由表里的 MTU 自动算，不用写死数字。

**效果**：

```bash
nft list ruleset
nft list chain inet filter forward     # 确认 mangle 那条在 accept 之前
```

实测验证：

```bash
tcpdump -i ppp0 -nn 'tcp[13] & 2 != 0' -c 5
# 抓到的 SYN 包里 MSS 应该是 1452，而不是 1460
```

**验证内网能上网**（在终端设备上）：

```bash
ping 223.5.5.5
curl -sI http://www.baidu.com
```

---

### 六、dnsmasq：只发 DHCP，把 53 让出去

**做什么**：让 7040 成为内网的 DHCP 服务器，同时**不提供 DNS**——DNS 由 mihomo 负责。

**怎么做**：

```conf
# /etc/dnsmasq.d/lan.conf
port=0
interface=lan0
bind-interfaces
dhcp-range=192.168.1.100,192.168.1.200,255.255.255.0,12h
dhcp-option=3,192.168.1.10
dhcp-option=6,192.168.1.10
```

```bash
systemctl enable --now dnsmasq
```

**逐项说明**：

| 配置 | 作用 | 不写的后果 |
| --- | --- | --- |
| `port=0` | 关闭 dnsmasq 的 DNS 功能 | 和 mihomo 抢 53 端口，后启动的那个起不来 |
| `interface=lan0` + `bind-interfaces` | 只在 LAN 口提供服务 | 监听 `0.0.0.0` 会和其它服务冲突 |
| `dhcp-range` | 地址池与租期 | 终端拿不到地址 |
| `dhcp-option=3` | 下发默认网关 | 终端有 IP 但不知道往哪发 |
| `dhcp-option=6` | 下发 DNS 服务器 | 终端用路由器的 DNS 或运营商 DNS，分流失效 |

**为什么网关和 DNS 都指向 `.10`**：这就是主路由和旁路由最本质的差别——主路由自己发 DHCP，网关和 DNS 想指哪指哪；旁路由得求光猫改选项，而多数光猫不让改。

**53 端口冲突的判断**：

```bash
ss -lunp | grep ':53'
```

如果被 `systemd-resolved` 占着（监听 `127.0.0.53:53`），二选一：

```bash
systemctl disable --now systemd-resolved
# 或在 /etc/systemd/resolved.conf 里设 DNSStubListener=no
```

**效果**：终端重新连 Wi-Fi 后拿到 `192.168.1.100~200` 的地址，网关和 DNS 都是 `192.168.1.10`。

**验证**（在终端设备上）：

```bash
ip addr        # 地址在池内
ip route       # default via 192.168.1.10
nslookup baidu.com   # 能解析
```

在 7040 上看租约：

```bash
cat /var/lib/misc/dnsmasq.leases
```

**固定基础设施地址**用 `dhcp-host`，可以写在 DHCP 池之外：

```ini
dhcp-host=9c:54:c2:1c:a9:30,192.168.10.2      # 交换机
dhcp-host=5c:02:14:f7:79:d0,192.168.10.131    # AP 1
```

**备份文件不要留在 `/etc/dnsmasq.d/` 里。** Debian 的 dnsmasq 通过 `conf-dir` 读取该目录下所有文件（只忽略 `~` 结尾和 `.dpkg-*` 这类），`.bak-20261122` 会被当成配置一起解析——内容重复就报：

```text
illegal repeated keyword at line 1 of /etc/dnsmasq.d/10-lan.conf.bak-20261122
FAILED to start up
```

后果是**全屋没有 DHCP**，而 `dnsmasq --test` 可能仍然通过，只有看 `journalctl -u dnsmasq` 才能发现。改完配置的标准动作应该是「`dnsmasq --test` + 重启 + `systemctl is-active` 三步」，备份统一放到 `/root/config-backup/`。

---

### 七、mihomo：TUN 接管 + fake-ip 分流

下图对照两条入站流量路径：查过 DNS 的域名连接走 fake-ip 进 `tun0`，不查 DNS 的硬编码 IP 连接由 TPROXY 标成 `0x1` 后交给本机 `7895` 端口。

```mermaid
flowchart TD
    TERM["内网终端"] -->|"① 发起域名查询"| DNS["mihomo DNS 监听 :53，enhanced-mode: fake-ip"]
    DNS -->|"② 返回 198.18.x.x 占位地址"| TERM
    TERM -->|"③ 连接 198.18.x.x"| TUN["路由进 tun0，mihomo TUN 接管"]
    TUN --> RULE["反查 fake-ip 得域名，按规则分流"]
    RULE --> OUT["经代理或直连从 ppp0 出网"]
    TERM -->|"硬编码 IP 不查 DNS（如 Telegram）"| MANGLE["nftables mangle prerouting：tproxy to :7895，mark 0x1"]
    MANGLE --> RULE100["ip rule fwmark 0x1 lookup 100：local default dev lo"]
    RULE100 --> INPUT["nftables input：meta mark 0x1 accept"]
    INPUT --> TPROXY["mihomo tproxy-port 7895 接住"]
    TPROXY --> OUT
```

**做什么**：建一个 TUN 虚拟网卡接管全部 IP 流量，用 fake-ip 让域名解析先返回占位地址，连接建立时再按域名匹配分流规则。

**怎么做**：

```yaml
# /etc/mihomo/config.yaml（节选，代理节点与规则自行填）
tun:
  enable: true
  stack: system
  auto-route: true
  auto-detect-interface: true
  dns-hijack:
    - any:53

dns:
  enable: true
  listen: 0.0.0.0:53
  enhanced-mode: fake-ip
  fake-ip-range: 198.18.0.1/16
  nameserver:
    - 223.5.5.5
    - 119.29.29.29
  fallback:
    - https://1.1.1.1/dns-query
  fallback-filter:
    geoip: true
    geoip-code: CN
```

**逐项说明**：

| 配置 | 作用 | 说明 |
| --- | --- | --- |
| `tun.enable` | 建 TUN 网卡 | 不依赖 iptables REDIRECT，TCP/UDP 全覆盖 |
| `stack: system` | 用内核 TUN 栈 | 吞吐最高，但**必须同时开 `auto-redirect`**，否则 TCP 全不通——见下方「只有 UDP 能通」一节 |
| `auto-route: true` | 自动写路由表 | 不用手工配策略路由和 `ip rule` |
| `auto-detect-interface` | 自动识别出口网卡 | 换网卡或拨号重连后不用改配置 |
| `dns-hijack: any:53` | 劫持所有去往 53 的查询 | 防止设备写死 `8.8.8.8` 绕过 |
| `enhanced-mode: fake-ip` | 域名先返回占位地址 | 解析快、能兜住写死域名的应用 |
| `fallback-filter.geoip` | 国内域名用国内 DNS 解析 | 避免被污染，也避免国内站绕远路 |

**fake-ip 是怎么工作的**：

```text
终端问：google.com 的 IP？
mihomo：198.18.0.5        ← 占位，不是真实地址
终端连：198.18.0.5:443
mihomo：认出这是 google.com（反查 fake-ip 池），按规则走代理
```

好处是**域名信息一直保留到连接建立的那一刻**，规则可以按域名精确匹配，不受 DNS 污染影响。代价是极少数程序不认 `198.18.x.x` 这类地址（某些游戏、某些 IoT 设备），遇到时给对应域名配 `real-ip`，或在规则里加 `no-resolve`。

**效果**：

```bash
ip link show tun0                    # 有 tun0 接口
ip route show table all | grep 198.18   # 路由表里有 fake-ip 段
dig +short google.com @192.168.1.10  # 返回 198.18.x.x
dig +short baidu.com  @192.168.1.10  # 返回真实 IP（国内域名不占位）
```

**验证分流**：

```bash
curl -sI https://www.google.com      # 200/301
curl -s ifconfig.me                  # 出口 IP 不是本地宽带地址
```

如果国内站变慢，多半是规则把国内流量也送进了代理——检查 `rule-providers` 的 GeoIP/GeoSite 规则是否更新、`fallback-filter` 是否生效。

#### `stack: system` 只让 UDP 通：TUN 的 TCP 需要 auto-redirect

一个很容易被误判成「节点挂了」的故障：**UDP 和代理端口都正常，但所有经过 TUN 的 TCP 连接都卡在 SYN_SENT**。手机上的表现就是「B 站能开、其他网站全挂」，因为 B 站有大量 QUIC/UDP 流量和直连缓存，而普通网页是 TCP。

先在路由器本机绕开客户端做判定：

```bash
FAKE=$(dig @127.0.0.1 +short www.google.com | head -1)     # 198.18.x.x
curl -s -o /dev/null -w '%{http_code} %{time_total}\n' --max-time 15 \
  --resolve "www.google.com:443:$FAKE" https://www.google.com/generate_204
curl -s -o /dev/null -w '%{http_code} %{time_total}\n' --max-time 15 \
  -x http://127.0.0.1:7890 https://www.google.com/generate_204
```

如果**走 mixed-port 正常、走 TUN 超时**，就不是节点问题，而是 TUN 的协议栈配置。客户端侧的旁证是 conntrack：

```bash
conntrack -L | grep 'src=192.168.10.148' | grep SYN_SENT | wc -l
```

数字持续不为零，说明 SYN 进了 `tun0` 但没人回 SYN-ACK。

根本原因是 `stack` 的三种取值在 Linux 上的分工不同：

| `stack` | TCP 谁来处理 | 额外依赖 |
| --- | --- | --- |
| `system` | **内核协议栈** | 必须有 nftables/iptables 把 TCP 重定向到 mihomo 的监听端口，即 `auto-redirect: true` |
| `gvisor` | mihomo 用户态协议栈 | 无，开箱即用 |
| `mixed` | TCP 走 system，UDP 走 gvisor | 同样需要重定向规则 |

只写 `auto-route: false` + 手工加 `ip route add 198.18.0.0/16 dev tun0` 时，路由把包送进了 TUN，但**没有任何规则把 TCP 从内核栈交给 mihomo**——UDP 由 mihomo 自己读写所以正常，TCP 的 SYN 就悬在那里。这和「节点不通」的日志表现几乎一样，区别在于走代理端口是通的。

两条修法选一条：

```yaml
tun:
  stack: gvisor        # 方案一：用户态接管，最省事
```

```yaml
tun:
  stack: system
  auto-redirect: true  # 方案二：让 mihomo 自己装重定向规则（Linux）
```

方案一不改动你手写的 nftables；方案二吞吐更高，但 mihomo 会额外维护自己的 nftables 表，和手写规则共存时要确认没有互相覆盖。**排查顺序上永远先测 mixed-port 再测 TUN**，一步就能把「节点问题」和「TUN 配置问题」分开。

#### fake-ip 只接住域名流量：硬编码 IP 的 App 会漏，要 TPROXY 补一刀

**现象**：某个 App（最典型是 Telegram）一直“正在连接”，其他网站都正常。路由器上抓包能看到手机在反复发 SYN，但**没有 SYN-ACK**；mihomo 日志里没有对应记录，`conntrack` 里也没有：

```bash
tcpdump -i enp0s31f6 -n 'host 192.168.10.148 and (net 149.154.0.0/16 or net 91.108.0.0/16)'
```

**原因有两层，症状一模一样，很容易只修到第一层就卡住**：

1. **fake-ip 只接管“查过 DNS”的流量。** `enhanced-mode: fake-ip` + `auto-route: false` 时，只有 `198.18.0.0/16` 被路由进 `tun0`。Telegram 这类客户端内置数据中心 IP（`149.154.x.x`、`91.108.x.x`），不查 DNS，直接连真实 IP，于是走默认路由 `ppp0` 出公网，被墙掉。域名类 App 全正常，所以很容易误判成“只有 Telegram 坏了”。
2. **补上 TPROXY 后还有一道 `input` 防火墙。** TPROXY 把包交到本机后，包仍然要过 `input` 链；如果 `input` 策略是 `drop`、只放行了 22/53/8096 等端口，443/5222 的新连接会在 mihomo 门口被丢掉。此时抓包仍然是“只有 SYN、没有 SYN-ACK”，mihomo 也**不会**留下记录——和第二层症状完全一样。

**完整配置**（IPv4，mihomo 1.19 实测）：

```yaml
# /etc/mihomo/config.yaml 顶层
tproxy-port: 7895
```

```nft
# /etc/nftables.conf
table inet mangle {
    chain prerouting {
        type filter hook prerouting priority mangle; policy accept;
        # 内网、保留地址、fake-ip、组播不走 TPROXY
        iifname "enp0s31f6" ip daddr { 0.0.0.0/8, 10.0.0.0/8, 127.0.0.0/8, 169.254.0.0/16, 172.16.0.0/12, 192.168.0.0/16, 198.18.0.0/16, 224.0.0.0/3 } return
        # DNS(53)、NTP(123) 交给原来的链路；其余 TCP/UDP 全部 tproxy
        iifname "enp0s31f6" meta l4proto { tcp, udp } th dport != { 53, 123 } tproxy ip to :7895 meta mark set 0x1 counter accept
    }
}

table inet filter {
    chain input {
        type filter hook input priority filter; policy drop;
        meta mark 0x1 counter accept          # 关键：放行 TPROXY 标记过的本机投递包
        # ...原有放行规则...
    }
}
```

```bash
# 策略路由：让打上 0x1 标记的包投递到本机，由 mihomo 的 7895 端口接住
ip rule add fwmark 0x1 lookup 100 priority 100
ip route replace local default dev lo table 100
```

**为什么 fake-ip 和 TPROXY 要并存**：fake-ip 负责域名流量（规则能按域名精确匹配），TPROXY 只负责“没有域名、直接连 IP”的流量。两者用 `198.18.0.0/16` 隔开，不会重复处理。只开 TPROXY、关掉 fake-ip 也能工作，但会失去 GeoSite 的域名匹配，国内分流会变粗。

**验证**：

```bash
nft list table inet mangle | grep counter        # 计数在涨
ip rule show | grep 0x1                          # 策略路由在
ip route show table 100                          # local default dev lo

# 手机重试时应该看到 SYN-ACK，而不是只有 SYN
tcpdump -i enp0s31f6 -n 'host 192.168.10.148 and (net 149.154.0.0/16 or net 91.108.0.0/16)'

# mihomo 日志出现真实 IP 的连接
journalctl -u mihomo -f | grep -E '149\.154|91\.108'
```

日志里出现 `192.168.10.148:xxxxx --> 91.108.56.159:443 match Match using PROXY[...]`，说明整条链路通了。

**持久化三处都要**：

| 内容 | 放在哪 |
| --- | --- |
| `tproxy-port: 7895` | `/etc/mihomo/config.yaml` |
| `table inet mangle` + input 放行规则 | `/etc/nftables.conf` |
| `ip rule` / `ip route` | systemd oneshot（`After=mihomo.service`），开机执行 |

只把 nftables 规则写进文件、不持久化策略路由，重启后会出现“包被标记并 tproxy，但没有 `ip rule` 把它交给本机”的状态，表现为局域网真实 IP 流量全部断掉——这是这套配置最容易漏的一处。

#### 国内 DoH 上游会返回污染应答：分流三层与 fallback 的取舍

把 `nameserver` 设成 `https://doh.pub/dns-query`、`https://dns.alidns.com/dns-query` 看起来很干净，但**这两个是境内解析器，对境外域名返回的是污染结果**。用 mihomo 自己的 DNS 接口能直接看到：

```bash
S='你的secret'
for d in www.google.com connectivitycheck.gstatic.com stun6.chat.bilibili.com; do
  printf '%-32s ' "$d"
  curl -s -H "Authorization: Bearer $S" \
    "http://127.0.0.1:9091/dns/query?name=$d&type=A" \
    | jq -c '[.Answer[]? | select(.type==1) | .data]'
done
```

```text
www.google.com                   ["69.171.235.22"]                        ← Facebook 的地址段
connectivitycheck.gstatic.com    ["120.232.233.162","120.232.233.162"]    ← 国内地址
stun6.chat.bilibili.com          []                                       ← 干脆没有 A 记录
```

**fake-ip 模式下，域名连接本身不受影响**：客户端拿到的是 `198.18.x.x`，规则按域名匹配，真实 IP 由节点在远端解析。但仍有三条路径会被污染带偏：

| 路径 | 后果 |
| --- | --- |
| 规则里写了 `GEOIP,CN,DIRECT` | 这条规则要判 IP，会强制解析域名；污染应答若落进国内段，境外站被判成「国内」→ 直连 → 打不开 |
| 需要本地解析的 DIRECT 域名 | 解析失败时日志打 `can't resolve ip: couldn't find ip`，连接直接失败 |
| 客户端自己做 DoH / DoT | 拿到真实 IP 后直连，而 TUN 只接管 `198.18.0.0/16`，这类流量完全绕过代理 |

**分流要靠三层，而不是一条 GEOIP 规则。** 常见做法（[Loyalsoldier/clash-rules](https://github.com/Loyalsoldier/clash-rules) 和 mihomo 文档的示例都是这个结构）是：

| 层 | 规则 | 覆盖什么 |
| --- | --- | --- |
| ① | `DOMAIN-SUFFIX,cn,DIRECT` | 所有 `.cn` 域名，最便宜的一层 |
| ② | `GEOSITE,cn` / `GEOSITE,geolocation-!cn` | 主流域名库（MetaCubeX 的 geosite，cn 分类约 11 万条） |
| ③ | `GEOIP,CN,DIRECT` | 前两层都没命中的**未知域名**，按解析出的 IP 判归属 |
| ④ | `MATCH,PROXY` | 兜底 |

争议点在 ③ 要不要带 `no-resolve`，两条路各有代价：

| 写法 | 未知的国内站 | 未知的境外站 |
| --- | --- | --- |
| `GEOIP,CN,DIRECT,no-resolve` | 判不了 IP → 走代理（慢，但通常能开） | 走代理，正确 |
| `GEOIP,CN,DIRECT` | 解析出国内 IP → 直连，正确 | 污染应答若落进国内段 → 误判直连 → 打不开 |

所以「不带 no-resolve」的前提是**解析结果可信**，也就是必须配 `fallback` + `fallback-filter`。语义是：`nameserver` 返回的 IP 属于 `geoip-code` 指定的国家就直接采用，其余一律视为污染、改用 `fallback` 的结果：

```yaml
dns:
  nameserver:
    - https://doh.pub/dns-query
    - https://dns.alidns.com/dns-query
    - 223.5.5.5
    - 119.29.29.29
  fallback:
    - https://1.1.1.1/dns-query     # 用 IP 形式，避免再引入需要解析的域名
    - https://8.8.8.8/dns-query
  fallback-filter:
    geoip: true
    geoip-code: CN
    ipcidr:
      - 240.0.0.0/4
  respect-rules: true               # fallback 的 DoH 查询本身也走代理

rules:
  - DOMAIN-SUFFIX,cn,DIRECT
  - GEOSITE,cn,DIRECT
  - GEOSITE,geolocation-!cn,PROXY
  - GEOIP,CN,DIRECT                 # 未知域名兜底，靠上面的 fallback 保证答案干净
  - MATCH,PROXY
```

配好之后，同一组查询会从「Facebook 的地址」变成真实地址：

```text
www.google.com    ["142.251.151.119"]   ← Google 自己的段
example.com       ["104.20.23.154"]     ← Cloudflare
```

**踩过的坑：fallback 会把机场 DoH 自己判成污染。** 机场 DoH 的域名通常解析到境外（实测 `dns.<机场域名>` → 香港阿里云），`fallback-filter` 一看不是 CN 就转去 `fallback`，而 `fallback` 的连接又需要解析这个域名——自己解析自己，日志刷：

```text
[UDP] dial DIRECT mihomo --> dns.<机场域名>:8443 error: can't resolve ip: context deadline exceeded
```

连锁反应是节点域名全解析不出来、健康数瞬间归零、整个代理瘫痪。两条修法**都要做**：

1. 在 `nameserver-policy` 里给机场 DoH 的域名单独指定明文上游，让它不进 fallback 判定：

```yaml
  nameserver-policy:
    "geosite:cn":
      - https://doh.pub/dns-query
    "dns.<机场域名>":
      - 223.5.5.5
      - 119.29.29.29
```

2. `fallback` 服务器只用 IP 形式的 DoH（`https://1.1.1.1/dns-query`），不要写 `https://dns.google/dns-query` 这种还要再解析一次域名的地址。

**这个改动是有代价的**：未知域名现在会触发一次真实解析（已知域名靠 GeoSite 直接判，不解析），而且非 CN 的答案要走代理去问 fallback。所以它适合「国内站偶尔走错」已经造成困扰的场景；如果更看重「绝不误判境外站」，就退回 `no-resolve` 的写法，两者不能兼得。

客户端侧的 DoT 可以顺手堵掉，让它回落到 53 端口被劫持：

```nft
iifname "enp0s31f6" tcp dport 853 reject with tcp reset
```

**不要指望换上游解决污染**：`223.5.5.5` 对 `stun6.chat.bilibili.com` 一样返回 Facebook 的地址。正确的设计是**不依赖被代理域名的真实 IP**——域名原样交给节点，规则按 GeoSite 判归属，只有确实要直连的域名才落到本地解析。B 站客户端的某些 UDP 服务会因此报 `couldn't find ip`，那是域名本身被投毒，客户端通常会自动降级，不影响网页和视频。

#### 自建配置最容易丢的一行：机场订阅的 proxy-server-nameserver

机场的入口域名普遍用 GeoDNS 做防阻断，**同一域名不同 DNS 解析出来的边缘 IP 不一样，只有机场自己的 DoH 返回的那个能连**。自己写 `config.yaml` 时如果只抄了 `proxies` 和规则、把订阅里 `dns:` 段的 `proxy-server-nameserver` 丢了，节点域名就会退回公共 DNS 解析，拿到的是已失效或被封的边缘 IP。

症状很有欺骗性——看起来像「机场跑路了」：

```text
健康检查从 46/101 掉到 2/101，手动触发一次又恢复一阵
日志里节点地址是固定的某个 IP：dial tcp 16.106.27.208:16443: i/o timeout
同一个节点域名，用公共 DNS 解析出来的 IP 连不上，换机场 DoH 解析出来的能连
延迟从 90–110ms 变成 200–900ms
```

**判别**：把订阅原始 YAML 拉下来，只看 `dns:` 段。注意必须带 Clash 系 UA，否则拿到的是 HTML 挡板页：

```bash
curl -sL -A 'clash.meta' '<订阅链接>' -o /tmp/airport.yaml
sed -n '/^dns:/,/^[a-z]/p' /tmp/airport.yaml
```

典型的机场 `dns:` 段长这样（token 略）：

```yaml
dns:
  enable: true
  ipv6: false
  default-nameserver: [223.5.5.5, 119.29.29.29, 114.114.114.114]
  enhanced-mode: fake-ip
  fake-ip-range: 198.18.0.1/16
  use-hosts: true
  respect-rules: true
  proxy-server-nameserver: ['https://dns.<机场域名>:8443/<token>']
  nameserver: [223.5.5.5, 119.29.29.29, 114.114.114.114]
  fallback: [1.1.1.1, 8.8.8.8]
  fallback-filter: { geoip: true, geoip-code: CN }
```

自建配置里要抄的是三行，其余按自己的分流设计来：

```yaml
dns:
  # 用公共 DNS 先把机场 DoH 的域名解析出来（引导用，不能省）
  default-nameserver: [223.5.5.5, 119.29.29.29, 114.114.114.114]
  # 关键：节点域名的解析必须走机场 DoH
  proxy-server-nameserver: ["https://dns.<机场域名>:8443/<token>"]
  # 让 DNS 查询也遵守分流规则（依赖上一行）
  respect-rules: true
```

改完重启，验证点是**健康节点数**和**节点延迟**，不是「能不能打开网页」——网页可能靠某一条还能连的线路侥幸打开，掩盖大面积失败：

```bash
S='你的secret'
curl -s -X POST -H "Authorization: Bearer $S" \
  http://127.0.0.1:9091/providers/proxies/sub/healthcheck >/dev/null
sleep 15
curl -s -H "Authorization: Bearer $S" http://127.0.0.1:9091/providers/proxies/sub \
  | jq '[.proxies[] | select((.history[-1].delay // 0) > 0)] | length'
```

从 20/58 回到 56/58、延迟从三位数毫秒回到 90ms 量级，才算真的修好。

这一节和上面「污染」那节是两件事：污染影响的是**被代理域名**的解析结果（fake-ip 下基本无害），机场 DoH 影响的是**节点入口域名**的解析结果（错了就一个节点都连不上）。自建配置时前者可以绕，后者不能丢。

策略组、规则顺序、订阅自动更新的完整配置见[服务层配置笔记](2026-10-31-7040-上的服务层配置-Samba与NFS共享-Jellyfin用VAAPI硬解并让投影仪直连-mihomo策略组与分流规则及订阅自动更新-开机自启.md)第五节，其中**内网 IP 段必须放在规则最前面**这条尤其重要：漏了它，投影仪访问同一网段的媒体服务器会被送进代理。

---

### 八、开机顺序：让七块按依赖启动

配置写完后，开机时如果启动顺序不对，会出现「手动 `systemctl start` 一切正常，重启就挂」的情况。需要保证的顺序：

```text
systemd-networkd  →  lan0/wan0 有地址
      ↓
pppoe.service     →  ppp0 拿到公网 IP
      ↓
nftables          →  NAT 与转发规则就位
      ↓
dnsmasq           →  DHCP 开始应答
      ↓
mihomo            →  tun0 建立、DNS 监听 53
```

各单元的依赖已经由 Debian 的默认单元处理好大半：

- Debian 的 `nftables.service` 自带 `After=network-pre.target`，加载很早，不需要额外配置。
- `pppoe.service` 写 `After=network-online.target` 即可。
- mihomo 的单元加 `After=network-online.target pppoe.service`，避免先于 WAN 起来时 `auto-detect-interface` 找不到出口。
- dnsmasq 加 `After=systemd-networkd.service`。

一个实用检查：

```bash
systemctl list-units --failed
systemctl status pppoe dnsmasq mihomo nftables --no-pager
```

四个都 `active` 才算齐。

---

### 九、分层验证：从下往上逐层测

出问题时不要从头读配置，按层往下推，每层只测一件事：

| 层 | 测什么 | 命令 | 通了的标志 |
| --- | --- | --- | --- |
| L1 接口 | 网卡名与状态 | `ip -br link` | `wan0`/`lan0` 都是 `UP` |
| L2 拨号 | PPPoE 会话 | `ip addr show ppp0` | 有公网 IP |
| L3 路由 | 默认路由 | `ip route \| head -3` | `default dev ppp0` |
| L3 转发 | 内核转发 | `sysctl net.ipv4.ip_forward` | `= 1` |
| L4 NAT | 伪装规则 | `nft list table ip nat` | 有 `masquerade` |
| L4 连通 | 内网出网 | 终端 `ping 223.5.5.5` | 有回包 |
| L7 DNS | 解析与占位 | `dig +short google.com @192.168.1.10` | `198.18.x.x` |
| L7 应用 | HTTP 出网 | `curl -sI https://www.google.com` | 200/301 |

这张表的价值在于**定位**：如果 `ping 223.5.5.5` 通但 `dig` 返回空，问题一定在 DNS 层，不用去看 NAT；如果 `dig` 正常但 `curl` 超时，问题在代理或 MSS。

---

### 十、排错：症状到原因的对照

| 症状 | 最可能的原因 | 怎么确认 | 处理 |
| --- | --- | --- | --- |
| 重启后完全没网，配置文件看着都在 | 网卡改名 | `ip -br link` 名字和配置里不一致 | 用 `.link` 按 MAC 固定 |
| 有 `ppp0` 但内网上不了网 | `ip_forward` 没开 | `sysctl net.ipv4.ip_forward` | 设为 1 |
| 能 ping 通，网页打不开 | `rp_filter` 丢 TUN 回包 | `nstat -az \| grep IpInAddrErrors` 在涨 | 设为 0 |
| 首页能开，二级页面卡死 | MTU 1492 或 MSS 未钳制 | `tcpdump` 看 SYN 的 MSS 是否 1452 | 两处都补 |
| 加了 MSS 规则无效果 | 规则写在 `accept` 之后 | `nft list chain inet filter forward` 看顺序 | 挪到第一条 |
| mihomo/dnsmasq 起不来 | 53 被 `systemd-resolved` 占 | `ss -lunp \| grep ':53'` | 禁用 resolved |
| 配置正确但地址是 DHCP 来的 | NetworkManager 也在管这块网卡 | `systemctl status NetworkManager` | 禁用 NM |
| 国内站变慢、国外正常 | 分流规则把国内流量也代理了 | 看 mihomo 日志的规则命中 | 更新 GeoIP/GeoSite 规则 |
| 部分设备（游戏机/IoT）连不上 | fake-ip 地址不被识别 | 该域名配 `real-ip` | 加规则 |
| 只有某个 App（Telegram 等）一直“正在连接”，其他网站正常 | fake-ip 漏掉硬编码 IP，流量走 `ppp0`；或 TPROXY 被 `input` 链 drop | 抓包只有 SYN 无 SYN-ACK，mihomo 日志无记录 | 按第七节补 TPROXY，并在 `input` 链放行 `mark 0x1` |
| IPv6 网站绕过代理 | IPv6 转发或 RA 没关 | `ip -6 route` | 按第十二节选 A 或 B；只想少踩坑就关转发 + `IPv6AcceptRA=no` |

---

### 十一、退路模式：光猫改不了桥接时的差异配置

这一节不是实施路径上的一站，而是**光猫锁死桥接选项时的替代方案**。正常情况下按前面十节配完，一次性切主路由；只有拿不到桥接能力，才退到这里。

此时只有一个网口可用，7040 做旁路由，**上面七块只需要四块**，而且是简化版：

| 配置块 | 退路模式（旁路由） | 原因 |
| --- | --- | --- |
| 网卡命名 | 不需要 | 只有一块网卡，名字不会变 |
| 接口地址 | 需要，静态 IP | 单网口配 `192.168.1.10/24` |
| PPPoE | **不需要** | 光猫继续拨号 |
| 内核转发 | 需要，`ip_forward=1` | 转发仍然要做 |
| nftables | **只需要 masquerade**，不做 DHCP 相关放行 | 数据仍由光猫出网 |
| dnsmasq | **不需要** | 光猫还在发 DHCP，只改它的 DNS 选项 |
| mihomo | 需要，但可以不开 TUN | 纯 DNS 劫持模式下只接管解析 |

关键差别：**DNS 劫持模式下可以不启用 TUN**，只让 mihomo 监听 53、对国外域名返回 fake-ip，然后靠 nftables 把去往 fake-ip 的连接重定向到代理端口。这样真实数据流仍是终端直连光猫，避开了单臂转发带宽减半——代价是漏掉写死 DNS、DoH、IP 直连和非 80/443 端口的流量。

这套配置随时可以升级成主路由：加 PPPoE、开 TUN + `auto-route`、把 DHCP 从光猫迁到 dnsmasq，改动的正是这几处，**分流规则、DNS 配置、代理节点完全不用动**。反过来说，既然已经打算上主路由，就没必要先在这里停一脚——完整的七块按前面的章节写完、语法验完再一次性切，风险并不更高。

---

### 十二、IPv6：三种开法，先想清楚开在哪一层

IPv6 在这套架构里不是「打开就好」的事情。它和透明代理叠在一起时，最先出问题的往往不是「连不上」，而是**部分流量悄悄绕过了代理**——客户端拿到 AAAA 记录，直接走 IPv6 出去，mihomo 的 IPv4 TUN 看不到它。所以要先决定「IPv6 到底要不要进内网」，再谈配置。

**三种做法，代价完全不同：**

| 方案 | 内网有 IPv6 吗 | 代理覆盖 | 配置量 | 适合谁 |
| --- | --- | --- | --- | --- |
| **A. 只给 7040 自己** | 没有 | 100% | 最小 | 想要 IPv6，但不想为它承担风险 |
| **B. 完整双栈 + 代理** | 有 | 取决于规则和节点 | 最大 | 有 v6-only 资源要访问，且节点支持 v6 |
| **C. 内网有 v6 但只走直连** | 有 | 有缺口 | 中等 | 不推荐：看起来能用，实际半残 |

**C 为什么不推荐**：客户端有 v6 地址，就会优先用 v6。国外站如果解析出 AAAA 并直连出去，既绕过了代理，又可能被墙；如果 AAAA 被吞掉，客户端回落到 v4 走代理，那内网的 v6 地址基本等于闲置。两头不讨好。

**判断依据只有三条：**

1. 光猫桥接后，`ppp0` 上有没有拿到 IPv6（`ip -6 addr show ppp0`）。
2. 宽带是否下发 PD 前缀（`ip -6 route show` 里有没有 `2001:...::/60` 之类的 delegated prefix）。
3. 你的节点有没有 IPv6 出口（连上代理后 `curl -6 -s ifconfig.co` 能否返回地址）。**多数机场没有**，这是 B 方案最常见的翻车点。

三条都不满足时，硬开双栈只会换来「某些网站莫名很慢」——因为应用优先 v6，而 v6 路径又慢又不通。

#### 方案 A：让 7040 自己有 v6，内网不碰

这是「尽量有 IPv6」最稳的实现方式：7040 自己能访问 v6 资源，内网保持纯 IPv4，代理覆盖没有缺口。

**1. PPPoE 协商 IPv6**

```text
# /etc/ppp/peers/dsl-provider 里加一行
+ipv6
```

拨上之后 `ip -6 addr show ppp0` 应该能看到两类地址：`fe80::` 开头的链路本地地址，和 ISP 下发的 `240e:` / `2408:` 之类的全局地址。

**2. WAN 接受 RA，LAN 完全关掉 v6**

```ini
# /etc/systemd/network/20-wan.network
[Network]
IPv6AcceptRA=yes

# /etc/systemd/network/30-lan.network
[Network]
IPv6AcceptRA=no
LinkLocalAddressing=no
```

**3. 内核不转发 IPv6，并在 LAN 口彻底禁用**

```conf
# /etc/sysctl.d/99-router.conf
net.ipv6.conf.all.forwarding = 0
net.ipv6.conf.lan0.disable_ipv6 = 1
```

`disable_ipv6=1` 是方案 A 的关键：它让 `lan0` 上根本不存在 v6 地址，客户端既拿不到 v6 网关，也没法通过 RA 获得前缀。这样即使某个设备写死了 v6 DNS，也走不出去。

**验证**：

```bash
ip -6 addr show ppp0                 # 有全局地址
ip -6 addr show lan0                 # 只有 inet6 fe80:: 或干脆没有
curl -6 -s https://ifconfig.co       # 7040 自己能用 v6 出去
# 客户端上：
ping -6 2400:3200::1                 # 应该不通（内网没有 v6）
```

**代价**：内网设备访问不了 IPv6-only 站点（家用到这个的场景很少）；个别 CDN 会优先给 v6，客户端走 v4 时稍绕一点，可忽略。

#### 方案 B：完整双栈，IPv6 也进代理

只有确认「宽带下发 PD 前缀」+「节点有 v6 出口」之后才值得做。五个环节缺一不可。

**1. PPPoE 与内核转发（这里有个必踩的坑）**

```text
# /etc/ppp/peers/dsl-provider
+ipv6
```

```conf
# /etc/sysctl.d/99-router.conf
net.ipv6.conf.all.forwarding = 1
net.ipv6.conf.ppp0.accept_ra = 2      # 关键
net.ipv6.conf.lan0.accept_ra = 0
```

`accept_ra=2` 这一条最容易漏：**内核一旦开启 IPv6 转发，`accept_ra` 的默认值 1 就失效了**，`ppp0` 收不到 ISP 的 RA，表现为「ppp0 只有链路本地地址、没有全局地址」。设成 2 表示「即使转发也接受 RA」。

**2. 拿 PD 前缀并分给 LAN**

PPPoE 上的 IPv6 通常要靠 DHCPv6-PD 才能拿到可下发的网段，PPPoE 的 RA 只给一个 /64。装 `wide-dhcpv6-client`：

```text
# /etc/wide-dhcpv6/dhcp6c.conf
interface ppp0 {
    send ia-pd 0;
    script "/etc/wide-dhcpv6/dhcp6c-script";
};

id-assoc pd 0 {
    prefix-interface lan0 {
        sla-id 1;
        sla-len 0;
    };
};
```

```bash
systemctl restart wide-dhcpv6-client
ip -6 addr show lan0        # 应看到运营商前缀下的 ::1 之类地址
```

`sla-len` 要和运营商给的 PD 长度匹配：给了 /64 就 `sla-len 0`；给了 /60 且想切出多个子网，就用 `sla-len 4` 配合不同的 `sla-id`。拿到什么长度，看 `journalctl -u wide-dhcpv6-client` 或 `ip -6 route` 里的前缀。

**3. LAN 发 RA + 下发 DNS**

用 dnsmasq 一起做（它已经在跑，`port=0` 只关 DNS，不影响 DHCPv6 和 RA）：

```conf
# /etc/dnsmasq.d/lan.conf 追加
enable-ra
dhcp-range=::1,::400,constructor:lan0,ra-stateless,64
```

`constructor:lan0` 表示「用 lan0 上现成的前缀」，前缀变了不用改配置。客户端通过 RA 自动拿到地址（stateless），不跑 DHCPv6 也能上网。

**4. 防火墙补一张 ip6 表**

前面第五节写的 `table inet` 其实同时管 v4/v6，如果你用的是 `inet` 家族就不用另写；用了 `table ip` 的话 v6 完全没被过滤，等于裸奔。给 v6 的转发放行、并且**不做 NAT**（v6 地址是全局的，不需要伪装）：

```nft
table ip6 filter {
    chain forward {
        type filter hook forward priority 0; policy drop;
        ct state established,related accept
        iifname "lan0" accept
        iifname "ppp0" oifname "lan0" accept
    }
}
```

**5. mihomo 与 DNS：最容易漏的一环**

- 配置里 `ipv6: true`，TUN 需要 v6 地址（如 `inet6-address: fdfe:dcba:9876::1/126`），规则里增加 `IP-CIDR6` 与 `GEOIP,CN,国内` 的 v6 分支。
- **DNS 必须两边都能问到 mihomo**。RA 里下发的 DNS 如果是公网 v6 地址（比如 `2400:3200::1`），客户端对 AAAA 的查询就绕过了 fake-ip，等于给了一条直连通道。所以要么把 RDNSS 指向 7040 的 v6 地址，要么同时下发 IPv4 的 `192.168.1.10`。
- 配完用 `ss -lnup | grep ':53'` 确认 mihomo 同时在 v4 和 v6 上监听。只监听 `0.0.0.0` 的话，v6 查询会走系统默认解析器，分流失效。

**方案 B 的现实结论**：只有当你的节点真的能出 v6，这一步才带来收益；否则最典型的症状是「国内网站正常、国外网站全部超时」，而你会以为是规则写错了。

#### 怎么在两套之间切换

| 从 → 到 | 要改的地方 |
| --- | --- |
| A → B | 打开 v6 转发、`accept_ra=2`、起 PD 客户端、开 RA、补 ip6 防火墙、mihomo 开 v6 |
| B → A | 删 RA 与 PD 配置、`disable_ipv6=1` 打回 lan0、转发置 0、mihomo 关 v6 |

**建议顺序**：先按方案 A 上线，把 IPv4 的路由、分流、共享全部跑稳一两周；确认节点支持 v6、且有真实需求之后，再升 B。**IPv4 的稳定性不应该拿 IPv6 去换**——B 出问题时，最省事的排查法就是临时改回 A，看症状是否消失。

## 参考资料

- [RFC 2516：PPPoE 封装与 8 字节开销的来源](https://www.rfc-editor.org/rfc/rfc2516)
- [systemd.network 手册（.link / .network 配置项）](https://www.freedesktop.org/software/systemd/man/systemd.network.html)
- [nftables wiki：NAT 与 mangle 语句](https://wiki.nftables.org/wiki-nftables/index.php/Main_Page)
- [Linux 内核文档：反向路径过滤 rp_filter](https://www.kernel.org/doc/Documentation/networking/ip-sysctl.txt)
- [旁路由与软路由的区别：单臂路由数据流、网关指向与 DNS 劫持两种实现](../../tech/network/2026-10-30-旁路由与软路由的区别-单臂路由数据流与网关指向和DNS劫持两种实现.md)
- [7040 家庭主路由与 NAS 落地清单：硬件升级、端口与地址规划、加网卡后直接做主路由的阶段划分与回退](2026-10-31-7040-家庭主路由与NAS落地清单-硬件升级-交换机端口地址规划-加I210网卡直接做主路由的阶段划分与回退.md)

## 一句话总结

这七块配置每块都对应一个具体的故障模式，而它们的症状几乎都指向别处——不能上网可能是 `rp_filter`、页面卡死可能是 MSS 位置、DNS 失效可能是 53 端口被占；所以配完之后的第一件事不是看服务有没有起来，而是照第九节那张分层表从 L1 往上逐层验证一遍，把每一层单独钉死。
