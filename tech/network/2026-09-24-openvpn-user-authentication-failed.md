---
title: OpenVPN 报 User authentication failed 是什么意思，怎么排查
date: 2026-09-24
category: tech/network
tags: [openvpn, 认证, TLS, 网络排错]
status: open
---

## 问题

连接 OpenVPN 时客户端提示：

```text
User authentication failed
```

这句话到底表示用户名密码错误、证书错误，还是网络不通？应该先看客户端还是服务端？

## 结论

这表示**连接已经进行到了认证阶段，但 OpenVPN 服务端拒绝了客户端的身份认证**。常见英文状态码是 `AUTH_FAILED`。

它不等于“网络断了”，也不一定就是“用户名或密码错了”：除了用户名密码，客户端证书、证书有效期、吊销状态、服务端的认证后端（PAM、LDAP、RADIUS）被拒绝，都可能最终表现为这条错误。最快的判断方法是同时查看客户端和服务端日志；以服务端日志的原因最可靠。

## 详细分析

### 现象

典型日志可能类似：

```text
AUTH: Received control message: AUTH_FAILED
SIGTERM[soft,auth-failure] received, exiting
```

`User authentication failed` 是客户端最终看到的结果。不同 OpenVPN 版本的文字可能略有差异，判断重点是：

- **TCP/UDP 连接已经建立**：不是普通的端口不通；
- **认证流程没有完成**：服务端拒绝了用户名密码或客户端证书等身份凭据；
- **不是普通的账号登录失败提示**：OpenVPN 服务端才是最终做决定的一方。

### 排查步骤

#### 1. 先看客户端的完整日志

Linux 命令行客户端可以临时提高详细程度：

```bash
sudo openvpn --config /path/to/client.ovpn --verb 4
```

> 上述命令未在本机实际连接 OpenVPN 服务端，仅作为排错命令参考。

在日志中搜索 `AUTH`、`AUTH_FAILED`、`TLS` 和 `cert`。如果使用 OpenVPN Connect，则直接查看其 Connection Log。

常见情况：

- 客户端配置没有 `auth-user-pass`，但服务端要求用户名密码：客户端没有提交可用的账号凭据；
- 客户端配置了 `auth-user-pass`，但没有交互输入，或凭据文件格式不对：用户名应为第一行，密码为第二行；
- 证书文件不是服务端签发的那一套，或证书与私钥不配对：服务端无法确认客户端身份；
- 证书过期、被吊销，或客户端时间明显不正确：认证材料不再有效。

命令行配置中常见写法如下：

```text
auth-user-pass /etc/openvpn/client-credentials
```

该文件需要严格限制读取权限，且不要把密码直接提交到 Git：

```bash
sudo chmod 600 /etc/openvpn/client-credentials
```

如果服务端只允许证书认证，客户端配置中就不应再配置用户名密码认证；反之，服务端必须正确配置 `auth-user-pass` 并接入相应的账号认证后端。

#### 2. 看 OpenVPN 服务端日志

服务名称因发行版和配置而不同，常见查看方式：

```bash
sudo journalctl -u openvpn-server@server -n 100 --no-pager
# 或
sudo journalctl -u openvpn-server -n 100 --no-pager
```

> 这些命令未在本机实际连接 OpenVPN 服务端，仅作为排错命令参考。

重点找服务端是否记录了：

- 用户名不存在、密码错误或 PAM/LDAP/RADIUS 拒绝；
- 客户端证书签名者不对（unknown issuer）；
- 证书不在有效期内（certificate expired/not yet valid）；
- 证书已被吊销；
- 证书的 subject、用途或 CN 不符合服务端策略；
- 账号认证服务本身不可用。

服务端配置中常见的相关项包括：

```text
verify-client-cert require
crl-verify /etc/openvpn/crl.pem
auth-user-pass
```

不要为了“暂时能连上”就把证书校验改成宽松模式，例如随意加入 `verify-client-cert none`，也不要删除吊销列表校验。那会降低安全性，且只是掩盖认证问题。

#### 3. 区分“认证失败”和其他 TLS 错误

| 日志关键词 | 更可能的问题 |
| --- | --- |
| `AUTH_FAILED` / `User authentication failed` | 账号、客户端证书或认证后端拒绝了身份 |
| `TLS handshake failed` | 协议版本、证书信任关系、加密套件或 TLS 协商问题 |
| `Connection refused` | 服务端端口没有监听或被防火墙拒绝 |
| `Connection timed out` | 网络路由、防火墙或 NAT 问题 |
| `certificate expired` / `not yet valid` | 证书有效期或系统时间问题 |

#### 4. 核对配置和证书

确认以下信息没有错配：

- 客户端连接的地址和端口是目标服务端；
- 客户端的 `ca` 是签发该证书的 CA；
- `cert` 与 `key` 来自同一对证书和私钥；
- 客户端证书的用途允许作为 TLS 客户端证书；
- 服务端启用的认证方式与客户端提供的凭据一致；
- 两端系统时间大致同步：

```bash
timedatectl status
```

时间偏差通常先影响证书有效期判断；确认时间正确后，再结合服务端日志判断是否真的是 `AUTH_FAILED`。

### 修复命令

先根据服务端日志定位原因，再修改对应的配置或凭据。常见修复后的重载方式：

```bash
# Debian/Ubuntu 常见的按实例服务名
sudo systemctl restart openvpn-server@server
sudo systemctl status openvpn-server@server --no-pager

# 如果服务名是 openvpn-server
sudo systemctl restart openvpn-server
```

如果确认是凭据文件问题，修正用户名、密码或文件格式后重试；如果是证书问题，应重新签发或替换匹配的 `cert`/`key`，并同步正确的 `ca`/CRL 文件。不要通过删除证书校验来修复。

### 验证方案

客户端成功时通常应看到类似信息：

```text
Initialization Sequence Completed
```

服务端日志则应出现客户端 peer 建立连接或完成认证的记录。随后在客户端检查：

```bash
ip addr
ip route
ping <服务端或内网地址>
```

如果仍然报错，按以下顺序保留证据：

1. 客户端从出现 `AUTH_FAILED` 前约 20 行开始的完整日志；
2. 服务端同一时间段的 OpenVPN 日志；
3. `openvpn --version`、系统发行版和使用的客户端类型；
4. 配置中的相关认证行，**删除或遮盖密码、用户名、私钥内容**。

不要把 `.ovpn` 文件中的私钥、认证文件或完整密码贴到公开日志或工单中。

## 参考资料

- [OpenVPN 2.6 官方文档：Authentication](https://openvpn.net/community-resources/related-articles/20020607-1.html)
- [OpenVPN 2.6 官方文档：SSL/TLS 加密与证书](https://openvpn.net/community-resources/related-articles/20020609-1.html)
