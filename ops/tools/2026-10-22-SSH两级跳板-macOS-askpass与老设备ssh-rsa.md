---
title: SSH 两级跳板：macOS 上免 sshpass 传密码，以及老设备只提供 ssh-rsa 主机密钥时的连接参数
date: 2026-10-22
category: ops/tools
tags: [SSH, 跳板, macOS, ssh-rsa, 自动化, dropbear]
status: resolved
---

## 问题

需要在脚本里完成「本机 → 一台 Mac → Mac 所在局域网里的设备」两跳 SSH，全程无人值守。踩到两个卡点：

1. Mac 上通常没有 `sshpass`（Homebrew 也不建议装），密码没法用参数直接喂；
2. 老设备（路由器、嵌入式、老 OpenSSH/dropbear）只提供 `ssh-rsa` 主机密钥，新版 OpenSSH 直接拒绝：`no matching host key type found. Their offer: ssh-rsa`。

## 结论

- **免交互传密码**：用 `SSH_ASKPASS` 指向一个输出密码的脚本，并设置 `SSH_ASKPASS_REQUIRE=force`，再加 `-n` 让 SSH 不占用 stdin。OpenSSH 8.4+ 都支持，Mac 自带的 9.x/10.x 没问题。
- **放行 ssh-rsa**：需要同时加两个参数——`HostKeyAlgorithms=+ssh-rsa`（协商主机密钥，握手阶段）和 `PubkeyAcceptedAlgorithms=+ssh-rsa`（认证阶段的公钥签名），少一个都会失败。
- 长期方案是把两跳写进 `~/.ssh/config`（`ProxyJump`）并改用公钥认证，彻底摆脱密码。

## 详细分析

### 一、为什么要分两个参数

SSH 连接里 RSA/SHA-1 出现在两个完全不同的环节，OpenSSH 8.8 起默认禁用 SHA-1 签名，两处都要单独放行：

| 环节 | 作用 | 对应参数 |
| --- | --- | --- |
| 主机密钥协商 | 客户端验证「服务器是不是真的」 | `HostKeyAlgorithms=+ssh-rsa` |
| 用户公钥认证 | 客户端用私钥向服务器证明身份 | `PubkeyAcceptedAlgorithms=+ssh-rsa` |

只用密码认证时，第二项理论上用不到，但很多客户端配置里会一并写上，避免切到密钥登录时再踩一次。

### 二、macOS 上的 askpass 写法

```bash
# 密码写到只有自己能读的文件里
printf '#!/bin/sh\necho "你的密码"\n' > /tmp/ap.sh
chmod 700 /tmp/ap.sh

SSH_ASKPASS=/tmp/ap.sh SSH_ASKPASS_REQUIRE=force \
ssh -n \
    -o PreferredAuthentications=password \
    -o PubkeyAuthentication=no \
    -o StrictHostKeyChecking=no \
    -o UserKnownHostsFile=/dev/null \
    root@目标地址
```

三个细节缺一不可：

- **`SSH_ASKPASS_REQUIRE=force`**：默认情况下 askpass 只有在「没有 tty 且有 DISPLAY」时才生效；`force` 强制使用，不依赖这两个条件；
- **`-n`**：把 stdin 指向 `/dev/null`，否则 ssh 会优先从终端读密码；
- **`PreferredAuthentications=password` + `PubkeyAuthentication=no`**：避免先尝试公钥（多一次无谓往返，且有些服务端会因此触发失败计数）。

密码写在脚本里仍是明文，脚本权限要 `700`，用完删除。生产环境更推荐密钥。

### 三、两跳的三种组织方式

**方式 A：本机命令直接嵌套**（适合一次性脚本）

```bash
ssh 第一跳 "ssh 第二跳 '要执行的命令'"
```

嵌套引号会变成噩梦，尤其是命令里还有引号时。更稳的写法是把命令通过 stdin 传进去：

```bash
ssh 第一跳 'ssh -T 第二跳 sh -s' <<'EOF'
uname -a
ip addr show
EOF
```

`sh -s` 表示「从标准输入读脚本」，省掉一整层引号转义。

**方式 B：ProxyJump（推荐长期使用）**

```sshconfig
Host jump
    HostName 跳板地址
    Port 自定义端口
    User 用户名

Host target
    HostName 目标地址
    User 用户名
    ProxyJump jump
    HostKeyAlgorithms +ssh-rsa
    PubkeyAcceptedAlgorithms +ssh-rsa
```

之后 `ssh target` 等价于自动两跳，scp/rsync 也能直接用。

**方式 C：`-J` 命令行参数**：`ssh -J jump target`，适合临时一次。

### 四、改造为公钥认证（摆脱密码）

在 Mac 上生成或使用现有密钥，把公钥交给目标设备：

```bash
ssh-copy-id target          # 走 ProxyJump，自动两跳
```

嵌入式设备（dropbear）的注意点：

- 公钥写到 `~/.ssh/authorized_keys`，目录 `700`、文件 `600`，否则 dropbear 可能静默拒绝；
- 部分固件把 `/root` 放在内存盘（tmpfs），重启后公钥丢失——需要写进持久化分区或启动脚本；
- dropbear 默认不读 `authorized_keys2`，只认 `authorized_keys`。

### 五、验证步骤

```bash
# 1. 第一跳通不通
ssh -p <端口> <用户>@<跳板> 'echo OK'

# 2. 从第一跳看第二跳的端口
ssh 第一跳 'nc -z -w 3 <目标> 22 && echo open'

# 3. 两跳合并执行
ssh 第一跳 'ssh -T <目标> sh -s' <<'EOF'
hostname
uptime
EOF

# 4. 看实际用了哪种认证/主机密钥（排错时打开）
ssh -vvv ... 2>&1 | grep -E 'Authentications that can continue|Server host key|Offering'
```

`-vvv` 输出里 `Server host key: ssh-rsa` 说明靠 `HostKeyAlgorithms` 放行成功；`Authenticated using "password"` 说明 askpass 生效。

## 参考资料

- OpenSSH 发布说明（8.8 起默认禁用 ssh-rsa/SHA-1）：https://www.openssh.com/releasenotes.html
- `ssh_config(5)`：`ProxyJump`、`HostKeyAlgorithms`、`PubkeyAcceptedAlgorithms`
- Dropbear SSH 文档：https://dropbear.nl/dropbear/dropbear.html
- 相关笔记：[mihomo 内核源码导读](../../tech/network/proxy/clash/2026-10-22-mihomo内核源码导读-从启动到一条连接走完.md)（同一次排查中顺带积累）
