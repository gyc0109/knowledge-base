---
title: 7040 上的服务层配置：磁盘挂载与目录规划、Samba 与 NFS 共享各自给谁用、Jellyfin 用 VAAPI 硬解的驱动与用户组、TMM 刮削与 NFO 落盘、投影仪走 DLNA 还是客户端、mihomo 的策略组与分流规则顺序及订阅自动更新、systemd 自启与依赖
date: 2026-10-31
category: ops/deploy
tags: [Samba, SMB, NFS, Jellyfin, DLNA, 投影仪, VAAPI, 硬解, tinyMediaManager, TMM, 刮削, NFO, 媒体库, mihomo, Clash, 分流规则, 订阅, systemd, 文件共享, 家庭服务器, 权限]
status: open
---

> **现行完整方案（2026-11-14）**：服务层在整体方案里的位置与验证项见 [家庭软路由与 NAS 完整实施方案](2026-11-14-家庭软路由与NAS完整实施方案-光猫桥接VLAN41与PPPoE-交换机VLAN10与trunk-nftables的NAT与MSS钳制-dnsmasq只发DHCP-mihomo的TUN与fake-ip分流-IPv6方案A-带闸门的切换Runbook与回退顺序.md)。本篇保留为各服务的细节与衔接点说明。

## 问题

主路由配好之后，7040 上还要跑四类服务：文件共享（SMB / NFS）、媒体服务（Jellyfin）、代理分流（mihomo）、以及让这些服务开机自启。四类服务互相有依赖——Jellyfin 要读磁盘、要能调用 GPU；SMB 要正确的用户和权限；mihomo 的规则如果漏掉内网直连，投影仪连自己的媒体服务器都会走代理。

要解决的是：**每类服务装哪个包、配置写成什么样、以及它们之间那些不写就会出问题的衔接点。**

## 结论

| 服务 | 装法 | 端口 | 给谁用 |
| --- | --- | --- | --- |
| Samba | `apt install samba` | 445 | Windows、Mac、电视盒子的文件浏览 |
| NFS | `apt install nfs-kernel-server` | 2049 | Linux 主机、部分播放器（Kodi） |
| Jellyfin | 官方 apt 源 | 8096 + DLNA 发现 | 投影仪、手机、浏览器 |
| mihomo | 官方二进制 + systemd | 9091（控制 + 面板 `/ui/`） | 全屋分流 |
| VAAPI 驱动 | `intel-media-va-driver-non-free` | — | Jellyfin 硬解 |
| Docker（可选） | `apt install docker.io` | — | 实验性服务 |

四个最容易漏的衔接点：

1. **mihomo 规则里内网必须直连**，且要放在规则表最前面，否则访问 `192.168.1.10` 的流量会进代理。
2. **Jellyfin 用户要加入 `render` 组**，否则 `/dev/dri/renderD128` 打不开，硬解无声降级成软解。
3. **Jellyfin 的 DLNA 必须用 host 网络**，桥接模式下 SSDP 组播出不去，投影仪发现不了。
4. **SMB 的 `valid users` 和 Linux 用户要对应**，Samba 的用户库和系统用户库是两套。

## 详细分析

### 一、磁盘与目录：所有服务的地基

先定目录，再装服务。目录定错，后面每个配置文件都要改。

```text
/srv/data/
├── media/
│   ├── movies/        电影
│   ├── tv/            剧集
│   └── music/         音乐
├── share/             通用共享（文档、软件、临时交换）
├── backup/            borg 仓库（目标盘必须与源盘不同，同盘备份无效）
└── downloads/         下载中转
```

```bash
mkdir -p /srv/data/{media/{movies,tv,music},share,backup,downloads}
```

**挂载要带 `nofail`**：

```fstab
UUID=xxxxxxxx /srv/data ext4 defaults,nofail,x-systemd.device-timeout=10s 0 2
```

**这块盘可以暂时不存在**。没有独立数据盘时，`/srv/data` 就是系统盘上的普通目录，上面所有路径立刻可用；等加盘时把新盘挂到同一路径、`rsync` 一次，Samba 共享、NFS 导出、Jellyfin 库路径一行都不用改。反过来，如果一开始把路径写成 `/mnt/sdb1/media` 之类，加盘或换盘就得改四处配置。

`nofail` 的作用是「盘不在也继续开机」。不加的话，一块盘掉线或线松了，机器会卡在开机自检，表现是「开机后连不上，插显示器一看停在 emergency mode」——而这时候你往往不在家。

`x-systemd.device-timeout=10s` 限制等待时间，默认 90 秒太长。

**数据盘建议用 ext4 而不是 btrfs/xfs**：单盘、无 RAID、以媒体文件为主，ext4 的恢复工具最成熟，出问题时 `fsck` 最容易救回来。

**目录权限统一到一个组**：

```bash
groupadd -f media
chgrp -R media /srv/data/media
chmod -R 2775 /srv/data/media     # setgid，新建文件自动继承组
```

`2775` 里的 `2` 是 setgid 位：目录下新建的文件和子目录自动归 `media` 组，不用每次手工改。多人（多服务）共写的目录都应该这么设。

---

### 二、Samba：给 Windows 和 Mac 的共享

**做什么**：把 `/srv/data` 下的目录以 SMB 协议共享出去，Windows 直接映射网络驱动器，Mac 在 Finder 里连 `smb://192.168.1.10`。

```bash
apt install samba
```

```ini
# /etc/samba/smb.conf
[global]
   workgroup = WORKGROUP
   server string = 7040
   security = user
   map to guest = never
   server min protocol = SMB2_10
   unix charset = UTF-8
   log file = /var/log/samba/log.%m
   max log size = 1000
   # Mac 兼容（Time Machine 与资源叉）
   vfs objects = fruit streams_xattr
   fruit:metadata = stream
   fruit:model = MacPro

[media]
   comment = 影音（只读）
   path = /srv/data/media
   browseable = yes
   read only = yes
   valid users = @media
   force group = media

[share]
   comment = 通用共享（可写）
   path = /srv/data/share
   browseable = yes
   read only = no
   valid users = gyc
   create mask = 0664
   directory mask = 2775
```

**逐项说明**：

| 配置 | 作用 | 不写的后果 |
| --- | --- | --- |
| `security = user` | 用 Samba 自己的用户库认证 | 默认就是它，但显式写出来便于排查 |
| `map to guest = never` | 禁止匿名映射成 guest | 认证失败的客户端会被当成 guest 静默只读，很难查 |
| `server min protocol = SMB2_10` | 最低 SMB2.1 | 放开 SMB1 会显著增加攻击面，且现代系统都不需要 |
| `vfs objects = fruit` | macOS 扩展属性支持 | Mac 上文件带 `._` 垃圾文件，Time Machine 不能用 |
| `valid users = @media` | 组授权 | 写具体用户名时加人就要改配置 |
| `read only = yes`（media） | 影音只读 | 客户端误删片源 |
| `create mask` / `directory mask` | 新建文件权限 | 默认可能变成 0600，其他服务读不到 |

**Samba 用户和系统用户是两套**，这是最常见的坑：

```bash
useradd -M -s /usr/sbin/nologin gyc   # 已有可跳过
smbpasswd -a gyc                       # 设置 SMB 密码，写入 Samba 用户库
```

系统里有 `gyc` 不代表 SMB 能登录，必须 `smbpasswd -a`。反过来，`smbpasswd -a` 要求系统用户先存在。

**媒体目录用组授权而不是给每个人加用户**：把需要写权限的人加进 `media` 组，SMB 侧一个 `@media` 就够。

**验证**：

```bash
testparm                                    # 检查配置语法
systemctl restart smbd nmbd
smbclient -L //192.168.1.10 -U gyc          # 列出共享
smbclient //192.168.1.10/share -U gyc       # 进入共享
```

Windows 上 `\\192.168.1.10\share`，Mac 上 `smb://192.168.1.10/share`。

#### 实测落地（2026-11-22）：匿名媒体共享，以及 Windows 的坑

本机最终先用一个**匿名可写的媒体共享**把流程跑通，密码账号留到需要时再加：

```ini
[global]
   map to guest = bad user
   server min protocol = SMB2

[media]
   comment = Media library (movies / tv / music)
   path = /srv/data/media
   browseable = yes
   read only = no
   guest ok = yes
   guest only = yes
   force user = gyc
   create mask = 0664
   directory mask = 0775
```

```bash
mkdir -p /srv/data/media/{movies,tv,music} /srv/data/share
chown -R gyc:gyc /srv/data && chmod -R 775 /srv/data
systemctl enable --now smbd nmbd
```

验证（`-N` 表示匿名，不输密码）：

```bash
smbclient -L localhost -N | sed -n '/Sharename/,/^$/p'
echo test > /tmp/t.txt && smbclient //127.0.0.1/media -N -c 'put /tmp/t.txt test.txt'
```

两个边界必须知道：

| 问题 | 说明 |
| --- | --- |
| Windows 默认拒绝来宾登录 | Win10/11 的「不安全的来宾登录」默认关闭，访问匿名共享会报错。要么改注册表 `AllowInsecureGuestAuth=1`，要么加一个带密码的 Samba 账号（推荐后者） |
| 匿名可写 = 内网任何设备都能删文件 | 适合「先跑通、方便拷片」的阶段；有客人网络或不可信设备时，换成 `valid users` + `smbpasswd -a` |

macOS 连接时会弹「Connect As: Guest / Registered User」，匿名共享选 **Guest**；选 Registered User 会因为 Samba 里没有对应用户而失败。

**后来补了认证用户**，用于 Windows（Windows 默认拒绝来宾登录）。做法是两条：

```bash
smbpasswd -a gyc          # 给系统用户 gyc 设置 SMB 密码（系统里有 gyc ≠ SMB 能登录）
```

再把 `[media]` 里的 `guest only = yes` 去掉（保留 `guest ok = yes`）。`guest only` 会把所有连接强制映射成 guest，即使客户端提交了用户名密码也一样——Windows 拒绝 guest 登录，所以不去掉这行，加了账号也连不上。去掉之后两种方式并存：

| 客户端 | 连接方式 |
| --- | --- |
| macOS / iPhone | Guest，免密 |
| Windows | 用户名 `gyc` + SMB 密码；资源管理器 `\\192.168.10.10\media`，勾「记住凭据」 |

密码只存在于本机 Samba 用户库（`/var/lib/samba/private/passdb.tdb`），不写入笔记。改密码用 `smbpasswd gyc`。

#### Linux 客户端怎么访问这个共享

服务端是 SMB2/3（`server min protocol = SMB2`），Linux 客户端用 `cifs-utils` 和 `smbclient`。图形界面和命令行是两套写法：**图形界面用 `smb://`，命令行用 `//`**。

图形界面：

- GNOME Files：`Ctrl+L` → `smb://192.168.10.10/media` → 选 **Anonymous / Guest**；
- KDE Dolphin：地址栏同样输入 `smb://192.168.10.10/media`；
- XFCE Thunar：需要装 `gvfs-smb`（Debian/Ubuntu：`sudo apt install gvfs-backends`）。

命令行临时访问：

```bash
sudo apt install smbclient cifs-utils        # Debian/Ubuntu
sudo dnf install samba-client cifs-utils     # Fedora
sudo pacman -S smbclient cifs-utils          # Arch

smbclient -L //192.168.10.10 -N              # 列共享
smbclient //192.168.10.10/media -N           # 进共享（匿名）
# 认证方式：smbclient //192.168.10.10/media -U gyc

smbclient //192.168.10.10/media -N -c 'ls; cd movies; ls'
```

交互模式里常用 `ls`、`cd`、`get 文件名`、`put 本地文件`、`mkdir`、`rm`。文件名带空格要加引号。

挂载成目录（临时）：

```bash
sudo mkdir -p /mnt/media
sudo mount -t cifs //192.168.10.10/media /mnt/media \
  -o guest,uid=$(id -u),gid=$(id -g),iocharset=utf8,vers=3.0
```

认证挂载把 `guest` 换成 `username=gyc`，回车后输入 SMB 密码。`uid/gid` 不写的话文件会显示成 root，普通用户写不进去。

开机自动挂载：密码放 credentials 文件，不要写进 `/etc/fstab`：

```bash
sudo install -m 600 /dev/null /etc/samba/credentials-media
sudo tee /etc/samba/credentials-media >/dev/null <<'EOF'
username=gyc
password=你的SMB密码
EOF
```

```fstab
//192.168.10.10/media  /mnt/media  cifs  credentials=/etc/samba/credentials-media,uid=1000,gid=1000,iocharset=utf8,vers=3.0,nofail,x-systemd.automount,_netdev  0 0
```

`nofail` 防止 NAS 不在线时卡住开机，`x-systemd.automount` 让第一次访问时才挂载。

常见报错：

| 报错 | 原因 | 处理 |
| --- | --- | --- |
| `mount error(13): Permission denied` | 匿名被拒或密码错 | 先用 `smbclient -L //192.168.10.10 -N` 确认；认证用 `-U gyc` |
| `mount error(112): Host is down` / 协议错误 | 客户端默认 SMB1，服务端已禁 | 加 `vers=3.0`（或 `3.1.1`） |
| `mount error(2): No such file or directory` | 把 `smb://` 写进了 mount | mount 只认 `//服务器/共享` |
| 中文文件名乱码 | 缺字符集 | 加 `iocharset=utf8` |
| 挂载后普通用户不能写 | 没映射 uid/gid | 加 `uid=$(id -u),gid=$(id -g)` |

如果 Linux 就是 7040 本机：不用挂 SMB，直接用 `/srv/data/media`，少一层网络开销。

---

### 三、NFS：给 Linux 和播放器的共享

**做什么**：同一批目录再用 NFS 共享一份，给 Linux 主机和 Kodi 这类播放器用。

```bash
apt install nfs-kernel-server
```

```conf
# /etc/exports
/srv/data/media  192.168.1.0/24(ro,sync,no_subtree_check)
/srv/data/share  192.168.1.0/24(rw,sync,no_subtree_check)
```

```bash
exportfs -ra
systemctl enable --now nfs-server
```

| 选项 | 作用 |
| --- | --- |
| `ro` / `rw` | 只读 / 读写 |
| `sync` | 写入落盘后才返回，安全但稍慢 |
| `no_subtree_check` | 不检查子目录，性能更好，现代内核推荐 |
| `192.168.1.0/24` | 限定客户端网段 |

**SMB 和 NFS 怎么选**：

| 场景 | 选哪个 |
| --- | --- |
| Windows / Mac 日常访问 | SMB |
| Linux 主机挂载 | NFS（权限模型和本地文件一致） |
| Kodi / 部分电视盒子 | NFS 更稳，SMB 在部分盒子上有兼容问题 |
| 投影仪播放 | **都不选**，用 Jellyfin 的 DLNA 或客户端 |

**客户端挂载**：

```bash
mount -t nfs 192.168.1.10:/srv/data/media /mnt/media
```

写进 `/etc/fstab` 时加 `_netdev`，避免开机时网络还没起来就挂载：

```fstab
192.168.1.10:/srv/data/media /mnt/media nfs defaults,_netdev,nofail 0 0
```

---

### 四、Jellyfin：硬解与投影仪接入

**做什么**：装媒体服务器，让投影仪、手机、浏览器都能看片；用 HD 530 的 VAAPI 做硬解，把 CPU 留给代理和其他服务。

**装法**：用官方 apt 源，比 Docker 少一层设备直通的麻烦。官方维护的是安装脚本，它会自己处理密钥、源格式和代号探测：

```bash
mkdir -p /root/jf-install && cd /root/jf-install
curl -fsSL -o install-debuntu.sh https://repo.jellyfin.org/install-debuntu.sh
bash install-debuntu.sh
```

脚本做的事只有四步，看过就放心跑：`apt install curl gnupg` → 下载签名 key 到 `/etc/apt/keyrings/jellyfin.gpg` → 写 **deb822 格式**的 `/etc/apt/sources.list.d/jellyfin.sources`（不再是老的 `.list`，顺手会删掉遗留的 `jellyfin.list`）→ `apt install jellyfin`。`jellyfin` 是元包，带 `jellyfin-server`、`jellyfin-web` 和自编译的 `jellyfin-ffmpeg`（VAAPI/QSV 都在里面编好了，不用另装 ffmpeg）。

**装完它会立刻启用并启动服务**，监听 `:8096`。还没规划好媒体库和权限的阶段，装完先停掉，等配置阶段再开：

```bash
systemctl disable --now jellyfin
```

手写源也行（想自己控制版本时用），格式和脚本等效：

```conf
# /etc/apt/sources.list.d/jellyfin.sources
Types: deb
URIs: https://repo.jellyfin.org/debian
Suites: trixie
Components: main
Architectures: amd64
Signed-By: /etc/apt/keyrings/jellyfin.gpg
```

`trixie` 这个代号由脚本从 `/etc/os-release` 里读 —— Debian 13 就是 `trixie`。如果该源里没有对应代号，就去 <https://repo.jellyfin.org/debian/dists/> 看实际存在的目录。

**硬解依赖三样东西**：

```bash
# 1. VAAPI 驱动（Skylake 用 iHD 驱动，在 non-free 里）
apt install -y intel-media-va-driver-non-free vainfo

# 2. Jellyfin 用户要能用 /dev/dri/renderD128
usermod -aG render,video jellyfin

# 3. 验证
vainfo --display drm --device /dev/dri/renderD128
```

`vainfo` 输出里能看到 `VAProfileH264High`、`VAProfileHEVCMain` 才算驱动就位。只有 `VAProfileNone` 说明驱动没装对或者 `non-free` 源没启用。正常加载的模样是先找到驱动再列能力：

```
libva info: Trying to open /usr/lib/x86_64-linux-gnu/dri/iHD_drv_video.so
libva info: va_openDriver() returns 0
vainfo: Driver version: Intel iHD driver for Intel(R) Gen Graphics - 25.2.3 ()
```

看到的是 `i965_drv_video.so` 而不是 `iHD_drv_video.so` 说明装成了老驱动 —— Skylake 及以后都该用 iHD，i965 只是回退且不支持新格式。

**non-free 源**：`intel-media-va-driver-non-free` 在 `non-free` 组件里，而 Debian 13 的默认源只有 `main non-free-firmware`，直接装会 `Unable to locate package`。Debian 13 有两种源格式并存，先确认自己是哪种（`ls /etc/apt/sources.list.d/debian.sources` 存在就是 deb822 格式；`/etc/apt/sources.list` 里有 `deb` 行就是老格式）：

```conf
# deb822 格式：/etc/apt/sources.list.d/debian.sources
Types: deb
URIs: http://deb.debian.org/debian
Suites: trixie
Components: main contrib non-free non-free-firmware
Signed-By: /usr/share/keyrings/debian-archive-keyring.gpg
```

```conf
# 老格式：/etc/apt/sources.list
deb http://deb.debian.org/debian/ trixie main contrib non-free non-free-firmware
deb http://security.debian.org/debian-security trixie-security main contrib non-free non-free-firmware
deb http://deb.debian.org/debian/ trixie-updates main contrib non-free non-free-firmware
```

老格式三条线（`trixie` / `trixie-security` / `trixie-updates`）都要改，**只改一条会装不上**——同一个包可能只在某一条上被解析到。一行 sed 补齐：

```bash
sed -i 's/ main non-free-firmware$/ main contrib non-free non-free-firmware/' /etc/apt/sources.list
apt update
```

**HD 530 实际能硬解什么（VAAPI profile 实测，Debian 13 + iHD 25.2.3）**：

| 格式 | 解码 | 编码 | 说明 |
| --- | --- | --- | --- |
| H.264 8-bit | ✅ | ✅（含 LP 低压版） | 1080p 主力格式，全绿 |
| HEVC 8-bit（Main） | ✅ | ✅ | |
| HEVC 10-bit（Main10） | ❌ | ❌ | `VAProfileHEVCMain10` 根本不存在，Kaby Lake 起才有 |
| VP9 | ❌ | ❌ | 网页流媒体用，本地片源基本不涉及 |
| AV1 | ❌ | ❌ | |
| MPEG-2 / VC-1 / JPEG | ✅ | 仅 JPEG | 老片源解码够用 |

**这条 Main10 的缺口决定了片源策略**：4K HDR 电影绝大多数是 HEVC 10-bit，HD 530 解不了，Jellyfin 只能退回 CPU 软解，而 i7-6700 软解 4K HEVC 10-bit 达不到实时，表现是缓冲、卡顿、CPU 打满。所以：

- **1080p H.264 / HEVC 8-bit** —— 转码随便开，CPU 几乎不参与。
- **4K HDR HEVC 10-bit** —— 必须让播放端 Direct Play（投影仪/盒子自己支持 HEVC 10-bit 就行），Jellyfin 只当文件服务器。要转码就先降到 1080p 版本。

验证硬编是否真的可用（只加载驱动不代表能编，跑一次空转最直接）：

```bash
/usr/lib/jellyfin-ffmpeg/ffmpeg -hide_banner -vaapi_device /dev/dri/renderD128 \
  -f lavfi -i testsrc=size=1280x720:rate=30 -frames:v 30 \
  -vf format=nv12,hwupload -c:v hevc_vaapi -b:v 2M -f null -
```

退出码 0 且无报错就是硬编链路通。`-c:v hevc_vaapi` 换成 `h264_vaapi` 再验一次，两种输出格式 Jellyfin 都会用到。

**Jellyfin 的组权限**：包已经自动把 `jellyfin` 用户加进 `video` 和 `render` 组（`id jellyfin` 能看到），`usermod -aG render,video jellyfin` 只是幂等兜底，跑一遍无害。不在这两个组里，`/dev/dri/renderD128` 是 `660 render:render`，普通用户打不开，硬解会静默退化成软解。

**网页面板里要设的几项**（`http://192.168.1.10:8096` → 控制台 → 播放）：

| 设置 | 值 | 说明 |
| --- | --- | --- |
| 硬件加速 | VAAPI | 不是 QSV，VAAPI 在 Linux 上最稳 |
| VA-API 设备 | `/dev/dri/renderD128` | `ls /dev/dri/` 确认 |
| 启用硬件解码 | H.264、HEVC | 只对 8-bit 有效，见上面的能力表 |
| 启用 10 位 HEVC 解码 | **关** | HD 530 没有 Main10 profile，开了只会让转码失败 |
| 启用硬件编码 | H.264、HEVC | 低电压 H.264 也勾上，省 CPU |
| VP9 解码 | **关** | 没有硬件解码器 |
| AV1 | **不要开** | HD 530 没有 AV1 |

**投影仪怎么接**：两条路，优先第一条。

1. **装客户端**（Android TV 系统的投影仪可装 Jellyfin 客户端）：直接填 `http://192.168.1.10:8096`，不依赖自动发现，最稳。
2. **DLNA**：在 Jellyfin 控制台 → 插件 → 安装 DLNA，重启后在投影仪的“媒体服务器”里能看到。

DLNA 的注意点：**Jellyfin 必须监听在能被组播发现的位置**。用 Docker 部署时一定要 `--network host`，桥接模式下 SSDP 的 `239.255.255.250:1900` 出不了容器，投影仪永远发现不了。

**媒体库目录直接指向挂载点**：`/srv/data/media/movies`、`/srv/data/media/tv`、`/srv/data/media/music`。不要指向 `downloads`，否则未刮削的文件会污染媒体库。

**转码策略**：投影仪能直连（Direct Play）就不要转码。1080p H.264 在千兆/5G 无线下都能直连；只有码率过高或编码不支持时才转。判断方法：播放页面 → 播放信息，显示 `Direct Play` 为佳，出现 `Transcode` 就说明带宽或编码不匹配。

#### 实测落地（2026-11-22/23）：端口、硬解、元数据与「第一次扫描」

**端口**：

| 端口 | 用途 | 本机状态 |
| --- | --- | --- |
| 8096/TCP | 网页、客户端、API | 监听 `0.0.0.0:8096` |
| 8920/TCP | HTTPS | `EnableHttps=false`，未监听 |
| 7359/UDP | 客户端自动发现 | 已监听 |
| 1900/UDP | DLNA/SSDP | 装 DLNA 插件后才有用 |

客户端填 `http://192.168.10.10:8096`，**不要勾 HTTPS**——服务器没开 TLS，勾了直接连不上。

**硬解**：`/etc/jellyfin/encoding.xml` 里两行，改完重启：

```xml
<HardwareAccelerationType>vaapi</HardwareAccelerationType>
<VaapiDevice>/dev/dri/renderD128</VaapiDevice>
```

启动日志出现下面这行才算真的启用：

```text
VAAPI device "/dev/dri/renderD128" is Intel GPU (iHD)
```

**元数据语言**：`/etc/jellyfin/system.xml`

```xml
<PreferredMetadataLanguage>zh-CN</PreferredMetadataLanguage>
<PreferredMetadataCountryCode>CN</PreferredMetadataCountryCode>
```

配合媒体库的 `PreferredMetadataLanguage=zh-cn`，新入库的片子会拉中文标题和简介。

**第一次扫描必须手动点。** 新建的媒体库在**扫描过一次之前没有基线**，实时监控不会发现新文件——把片子拷进去、重启 Jellyfin 都没用，表现是「文件明明在，库里 0 部」。点一次「控制台 → 媒体库 → 扫描媒体库」之后，`EnableRealtimeMonitor=true` 才会对后续文件生效。

**权限**：Samba 写进来的文件属主 `gyc`、权限 644，目录 775，`jellyfin` 用户可读，不需要额外 chown。

**测试片**：Big Buck Bunny 官方 4K 版（`download.blender.org/demo/movies/BBB/` 下的 zip），解压后 643 MB、3840×2160、60fps、H.264、约 8 Mbps、10 分 34 秒。国内直连约 3.6 MB/s，走机场代理只有 96 KB/s——大文件优先直连。

#### TMM（tinyMediaManager）刮削：和 Jellyfin 的分工

Jellyfin 自带 TMDB 刮削，多数情况够用；需要批量整理、统一命名、把元数据固化到文件时再用 TMM。

**分工**：TMM 负责「刮削 + 命名 + 写 NFO/图片」，Jellyfin 负责播放。Jellyfin 媒体库的 `LocalMetadataReaderOrder` 第一项是 `Nfo`，所以 TMM 写出来的 NFO 会被优先采用，不会被在线刮削覆盖。

| 项 | 值 |
| --- | --- |
| 电影数据源 | `/Volumes/media/movies`（Mac 挂载的 SMB） |
| 刮削器 | TMDB |
| 语言/地区 | `zh_CN` / `CN` |
| NFO 格式 | Kodi（Jellyfin 可直接读） |
| 图片 | poster / fanart / logo / thumb |
| 重命名 | `${title} (${year})/${title} (${year})` |

保存后目录里会出现 `movie.nfo`、`poster.jpg`、`fanart.jpg`，Jellyfin 实时监控会重新读入。**TMM 5 是付费软件**（有试用），免费替代是 MediaElch。

---

### 五、mihomo：策略组、分流规则与订阅更新

网络接通的部分（TUN、DNS、fake-ip）在[主路由配置笔记](2026-10-31-Debian-13-做主路由的完整配置-PPPoE与MTU1492-MSS钳制-nftables-NAT与rp_filter-dnsmasq只发DHCP-mihomo-TUN的fake-ip分流.md)里，这里只说**策略与规则**。

**完整骨架**：

```yaml
mixed-port: 7890
external-controller: 127.0.0.1:9091
secret: "换成随机串"
mode: rule
log-level: info
ipv6: false       # 见下方说明
unified-delay: true
tcp-concurrent: true

profile:
  store-selected: true      # 记住手选的节点
  store-fake-ip: true       # fake-ip 映射持久化，重启不丢

proxy-providers:
  airport:
    type: http
    url: "订阅链接"
    interval: 86400         # 每天更新
    path: ./providers/airport.yaml
    health-check:
      enable: true
      url: https://www.gstatic.com/generate_204
      interval: 300
      lazy: true

proxy-groups:
  - name: 节点选择
    type: select
    use: [airport]
  - name: 自动选择
    type: url-test
    use: [airport]
    url: https://www.gstatic.com/generate_204
    interval: 300
    tolerance: 50
  - name: 国外
    type: select
    proxies: [节点选择, 自动选择, DIRECT]
  - name: 国内
    type: select
    proxies: [DIRECT, 节点选择]
  - name: 广告
    type: select
    proxies: [REJECT, DIRECT]

rule-providers:
  private:
    type: http
    behavior: domain
    url: "https://raw.githubusercontent.com/MetaCubeX/meta-rules-dat/meta/geo/geosite/private.mrs"
    path: ./rules/private.mrs
    interval: 86400
    format: mrs
  cn-domain:
    type: http
    behavior: domain
    url: "https://raw.githubusercontent.com/MetaCubeX/meta-rules-dat/meta/geo/geosite/cn.mrs"
    path: ./rules/cn-domain.mrs
    interval: 86400
    format: mrs
  cn-ip:
    type: http
    behavior: ipcidr
    url: "https://raw.githubusercontent.com/MetaCubeX/meta-rules-dat/meta/geo/geoip/cn.mrs"
    path: ./rules/cn-ip.mrs
    interval: 86400
    format: mrs

rules:
  # ① 内网与保留地址：必须最先，见下方说明
  - IP-CIDR,127.0.0.0/8,DIRECT,no-resolve
  - IP-CIDR,192.168.0.0/16,DIRECT,no-resolve
  - IP-CIDR,10.0.0.0/8,DIRECT,no-resolve
  - IP-CIDR,172.16.0.0/12,DIRECT,no-resolve
  - RULE-SET,private,DIRECT
  # ② 域名后缀类本地判断
  - DOMAIN-SUFFIX,lan,DIRECT
  # ③ 国内域名直连
  - RULE-SET,cn-domain,DIRECT
  # ④ 国内 IP 直连
  - RULE-SET,cn-ip,DIRECT,no-resolve
  # ⑤ 其余全部走代理
  - MATCH,国外
```

**`ipv6: false` 是有意的，不是忘了开。** 关掉之后 mihomo 不返回 AAAA，客户端对国外域名只能用 IPv4，必然走代理；一旦打开又没配套 TUN v6 地址、`IP-CIDR6` 规则和 v6 DNS，就会出现「客户端拿到 AAAA 直连出去、绕过代理」的缺口。三种 IPv6 开法的代价见[主路由配置笔记第十二节](2026-10-31-Debian-13-做主路由的完整配置-PPPoE与MTU1492-MSS钳制-nftables-NAT与rp_filter-dnsmasq只发DHCP-mihomo-TUN的fake-ip分流.md)——结论是先把 IPv4 跑稳，内网暂不开 v6。

**规则顺序就是优先级**，这一点比规则内容更重要：

| 顺序 | 规则 | 为什么在这个位置 |
| --- | --- | --- |
| ① 内网 IP 段 | `192.168.0.0/16` 等 | **最关键**。漏了这条，投影仪访问 `192.168.1.10` 会被当成“陌生 IP”送进代理，表现为连自己的服务器超时 |
| ③ 国内域名 | `cn-domain` | 放在内网之后、兜底之前 |
| ④ 国内 IP | `cn-ip` | 域名没命中时按 IP 兜底，`no-resolve` 防止触发额外 DNS 查询 |
| ⑤ `MATCH` | 兜底 | 必须是最后一条 |

`no-resolve` 的作用：匹配 IP 类规则时，不为了判断而主动解析域名。不加的话，每个连接都会先做一次 DNS 查询，既慢又可能污染。

#### 广告拦截：一条 REJECT 规则能挡什么、挡不住什么

在规则表里加一条，位置在「内网直连」之后、域名分流之前：

```yaml
rules:
  - DOMAIN-SUFFIX,lan,DIRECT
  - IP-CIDR,192.168.0.0/16,DIRECT,no-resolve
  - GEOSITE,category-ads-all,REJECT     # ← 广告与追踪域名
  - GEOSITE,cn,DIRECT
  ...
```

`category-ads-all` 是 MetaCubeX geosite 自带的广告/追踪域名集合，命中后连接被直接拒绝。验证：

```bash
for d in doubleclick.net googlesyndication.com adservice.google.com; do
  ip=$(dig @127.0.0.1 $d +short | head -1)
  curl -s -o /dev/null -w "$d %{http_code}\n" --max-time 6 --resolve "$d:443:$ip" "https://$d/"
done
# 全部 000，日志里是 match GeoSite(category-ads-all) using REJECT
```

**能挡**：网页广告、App 里广告 SDK 的域名请求、部分智能电视的开机广告。
**挡不住**：

| 类型 | 为什么 |
| --- | --- |
| YouTube / B 站贴片广告 | 广告和视频同域，域名级规则分不开 |
| IP 直连的广告 | 没有域名，GeoSite 匹配不到 |
| 信息流广告 | 和业务内容同一个域名 |
| 开了 DoH/DoT 的客户端 | 拿到真实 IP 直连，根本不进 mihomo 的规则 |

误杀的处理办法是在 REJECT 规则**上面**加白名单，规则自上而下匹配，先命中的生效：

```yaml
  - DOMAIN-SUFFIX,某被误杀的服务.com,DIRECT
  - GEOSITE,category-ads-all,REJECT
```

**订阅自动更新**有两层：

1. `proxy-providers` 的 `interval` 让 mihomo 自己定时拉取，`health-check` 自动测延迟。
2. 节点或规则大改后不想等定时，用控制面热重载：

```bash
curl -X PUT "http://127.0.0.1:9091/configs?force=true" \
  -H "Authorization: Bearer 你的secret" \
  -d '{"path": "/etc/mihomo/config.yaml"}'
```

**验证分流**：

```bash
# 内网直连（不应该走代理）
curl -s http://192.168.1.10:8096/health

# 国外走代理
curl -s ifconfig.me          # 出口 IP 是节点地址

# 国内直连
curl -s ifconfig.me --resolve ifconfig.me:443:...
```

更直接的看日志：`journalctl -u mihomo -f`，每条连接会打出命中的规则名和去向。

#### 节点池大面积失效：为什么「B 站能开、其他网站全挂」

这是订阅型机场最常见的一种故障，症状很有辨识度：**国内站正常，境外站全部打不开或转圈**，手机还会弹出「未连接到互联网」。判据是分流结构本身决定的——`GEOSITE,cn,DIRECT` 命中 B 站、百度这类站，根本不经过节点；其余流量全部落到 `PROXY`，节点一死就整片失败。

先确认不是解析问题，再看节点：

```bash
S='你的secret'
# ① 当前选中的是谁
curl -s -H "Authorization: Bearer $S" http://127.0.0.1:9091/proxies/PROXY | jq '.now, .type'
# ② 整个订阅里到底有几个是活的
curl -s -H "Authorization: Bearer $S" http://127.0.0.1:9091/providers/proxies/sub \
  | jq '[.proxies[] | select((.history[-1].delay // 0) > 0)] | length'
# ③ 日志里失败的落点
journalctl -u mihomo --since "10 min ago" | grep -E "dial PROXY.*(timeout|refused)"
```

典型输出长这样，一眼就能对上：

```text
now = VIP-13-Hong Kong-Trojan        ← 组里选中的节点
dial tcp 54.46.49.144:26478: i/o timeout   ← 日志里连的却是这个地址，且连不上
可用 18 / 101                        ← 订阅里 83 个节点已经不通
```

**但先别急着怪机场。** 健康检查大面积失败还有另一个更常见的原因：自建配置时丢了订阅里的 `proxy-server-nameserver`，节点域名被公共 DNS 解析到已失效的边缘 IP。判据和修法见[主路由配置笔记第七节](2026-10-31-Debian-13-做主路由的完整配置-PPPoE与MTU1492-MSS钳制-nftables-NAT与rp_filter-dnsmasq只发DHCP-mihomo-TUN的fake-ip分流.md)的「自建配置最容易丢的一行」——如果换成机场自带 DoH 后健康数从个位数跳到 50+，那问题从头到尾都不是节点。

**排除了 DNS 之后，根因就是选路滞后。** `url-test` 只按健康检查结果排名，而健康检查默认 300 秒一轮；节点在这 5 分钟里死掉，组里仍然认为它「延迟 330ms」，继续把流量往上打。订阅里死节点比例越高，撞上的概率越大。

修法有两处，缺一不可：

```yaml
proxy-providers:
  sub:
    health-check:
      enable: true
      url: https://www.gstatic.com/generate_204
      interval: 120          # 原来 300，缩短一半
      timeout: 3000
      lazy: false            # 没有流量也要按时探测，否则空闲后第一波流量必踩死节点
      expected-status: 204   # 只认 204；部分网络会劫持返回 200，不能算健康

proxy-groups:
  - name: PROXY
    type: url-test
    use: [sub]
    url: https://www.gstatic.com/generate_204
    interval: 60             # 组自身的探测更勤
    timeout: 3000
    tolerance: 50            # 快 50ms 以上才切换，避免来回横跳
    lazy: false
    expected-status: 204
```

`url-test` 和 `fallback` 的差别值得记一下：

| 组类型 | 选谁 | 适用 |
| --- | --- | --- |
| `url-test` | 延迟最低的 | 节点都健康、想榨速度 |
| `fallback` | 列表里第一个**健康**的 | 节点质量参差、首要目标是「别断」 |

**两种都只是「当下最优」，真正的分水岭是节点域名解析对不对。** 机场 DNS 没配对时，健康检查大面积误报，`url-test` 会把流量打到「看起来快、实际已死」的节点上，那时 `fallback` 更稳；一旦 `proxy-server-nameserver` 换成机场自带 DoH（56/58 节点真实可用），`url-test` 就能稳定选到 80ms 的香港节点。

`fallback` 的坑是它只认「列表顺序」：实测它长期停在 269ms 的新加坡节点上，而同期香港节点只有 81ms——因为新加坡那条在列表里更靠前且健康检查通过。所以**先修 DNS，再根据结果在两者之间选**，而不是拿组类型去掩盖解析问题。

重启后 `url-test` 要等第一轮测速才会改选，急着验证时手动触发一次全组测速：

```bash
S='你的secret'
curl -s -H "Authorization: Bearer $S" \
  "http://127.0.0.1:9091/group/PROXY/delay?url=https%3A%2F%2Fwww.gstatic.com%2Fgenerate_204&timeout=5000" >/dev/null
curl -s -H "Authorization: Bearer $S" http://127.0.0.1:9091/proxies/PROXY | jq -r .now
```

改完先做语法检查再重启，然后连续打几次代理端口，确认不再间歇性失败：

```bash
mihomo -d /etc/mihomo -t
systemctl restart mihomo
for i in 1 2 3 4; do
  curl -s -o /dev/null -w "%{http_code} %{time_total}s\n" --max-time 12 \
    -x http://127.0.0.1:7890 https://www.google.com/generate_204
done
```

四次都该是 `204` 且耗时接近；如果仍然间歇 `000`，说明**健康检查判活的节点本身在抖**，那是机场线路质量问题，换订阅比继续调参有效。

---

### 六、开机自启与依赖顺序

```bash
systemctl enable --now smbd nmbd nfs-server jellyfin dnsmasq mihomo nftables
systemctl list-units --failed        # 应该为空
```

依赖顺序（单元文件里的 `After=`）：

| 服务 | 应该 `After=` | 原因 |
| --- | --- | --- |
| `pppoe` | `network-online.target` | 拨号前要有物理链路 |
| `dnsmasq` | `systemd-networkd.service` | LAN 口有地址才能提供服务 |
| `mihomo` | `network-online.target`、`pppoe.service` | `auto-detect-interface` 要找得到出口 |
| `jellyfin` | `local-fs.target` | 媒体库在数据盘上，盘没挂上扫不到 |
| `smbd`、`nfs-server` | `local-fs.target` | 同上 |

`jellyfin` 如果先于 `local-fs.target` 起来，表现是「媒体库是空的」或者「扫描后一部片子都没有」，重启 Jellyfin 就好——这是最容易误判成权限问题的一类故障。

mihomo 的单元文件：

```ini
# /etc/systemd/system/mihomo.service
[Unit]
Description=mihomo
After=network-online.target pppoe.service
Wants=network-online.target

[Service]
Type=simple
ExecStart=/usr/local/bin/mihomo -d /etc/mihomo
Restart=always
RestartSec=5
LimitNOFILE=65535

[Install]
WantedBy=multi-user.target
```

`-d /etc/mihomo` 指定工作目录，`providers/`、`rules/`、`geoip.dat` 都相对于它。不写这个参数时以当前工作目录为准，容易找不到文件。

---

### 七、验证清单

装完按顺序过一遍，每项都是一条命令：

```bash
# 磁盘
findmnt /srv/data

# SMB
testparm -s | head -5
smbclient -L //192.168.1.10 -U gyc

# NFS
showmount -e 192.168.1.10

# VAAPI
vainfo --display drm --device /dev/dri/renderD128 | grep -c VAProfile

# Jellyfin
curl -s http://192.168.1.10:8096/health
systemctl status jellyfin --no-pager

# mihomo
curl -s http://127.0.0.1:9091/version
curl -s http://192.168.1.10:8096/health      # 内网直连，不该走代理

# 自启
systemctl list-units --failed
```

投影仪侧的验证只有一条：**能直接播放并显示 Direct Play**。显示 Transcode 就要回头查带宽（见[落地清单](2026-10-31-7040-家庭主路由与NAS落地清单-硬件升级-交换机端口地址规划-加I210网卡直接做主路由的阶段划分与回退.md)第七节的码率表）。

---

### 八、常见故障对照

| 症状 | 原因 | 处理 |
| --- | --- | --- |
| SMB 能连但提示密码错 | 只建了系统用户，没 `smbpasswd -a` | 补建 SMB 用户 |
| SMB 登录后只读 | `map to guest = never` 没生效，被当 guest | 检查 `valid users` 与组 |
| NFS 挂载报 `access denied` | `/etc/exports` 改完没 `exportfs -ra` | 重新导出 |
| Jellyfin 媒体库为空 | 服务先于磁盘挂载启动，或目录权限不对 | 重启 jellyfin；查 `local-fs.target` |
| Jellyfin 硬解不生效 | 用户不在 `render` 组 | `usermod -aG render jellyfin` 后重启 |
| `vainfo` 报 `Permission denied` | `/dev/dri` 设备权限 | 加入 `video`、`render` 组 |
| 投影仪发现不了 Jellyfin | DLNA 插件没装，或容器用了桥接网络 | 装插件；Docker 用 `--network host` |
| 投影仪连自己服务器超时 | mihomo 规则里内网没直连 | 把 `192.168.0.0/16` 放到规则最前 |
| 国内网站变慢 | 规则把国内流量也代理了 | 检查 ③④ 两条规则是否生效 |
| 重启后媒体库又空了 | 数据盘没挂上就开始扫 | `nofail` 已保证开机，但要确认 `findmnt` |

## 参考资料

- [Debian 13 做主路由的完整配置：PPPoE、MTU、nftables、rp_filter 与 mihomo TUN](2026-10-31-Debian-13-做主路由的完整配置-PPPoE与MTU1492-MSS钳制-nftables-NAT与rp_filter-dnsmasq只发DHCP-mihomo-TUN的fake-ip分流.md)
- [7040 家庭主路由与 NAS 落地清单：硬件升级、端口与地址规划、加网卡后直接做主路由的阶段划分与回退](2026-10-31-7040-家庭主路由与NAS落地清单-硬件升级-交换机端口地址规划-加I210网卡直接做主路由的阶段划分与回退.md)
- [Jellyfin 官方文档：硬件加速与 VAAPI 配置](https://jellyfin.org/docs/general/administration/hardware-acceleration/)
- [Samba 官方文档：smb.conf 配置项](https://www.samba.org/samba/docs/current/man-html/smb.conf.5.html)
- [mihomo 配置文档：proxy-groups、rule-providers 与规则语法](https://wiki.metacubex.one/config/)

## 一句话总结

这四类服务单独配都不难，真正决定「装完能不能用」的是它们之间的几个衔接：内网直连规则的位置、Jellyfin 用户的 `render` 组、DLNA 的 host 网络、媒体库第一次必须手动扫描、TMM 写 NFO 而 Jellyfin 只读，以及服务与磁盘挂载的启动顺序——每一处出问题的表现都像是另一个服务坏了。
