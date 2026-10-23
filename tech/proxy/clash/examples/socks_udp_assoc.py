#!/usr/bin/env python3
"""socks_udp_assoc.py — 最小 SOCKS5 UDP ASSOCIATE 客户端（只用标准库）

对照 mihomo 的 UDP 链路验证三件事：
  1. UDP ASSOCIATE 握手（TCP 上）会返回一个「中继端口」；
  2. 数据报按 RFC 1928 分帧（RSV/FRG/ATYP/addr/port/payload）发到中继端口；
  3. 回包仍带同样的分帧头，mihomo 侧日志会出现 [UDP] 流水。

用法:
  python3 socks_udp_assoc.py [proxy_host] [proxy_port] [dns_server] [domain]
默认: 127.0.0.1 7890  (不指定 dns_server 时发 example.com A 查询到 223.5.5.5)

结构只保留一条最小路径（无鉴权、无分片重组），与
adapter/outbound add 入站 listener 的「认协议+填表」对照看。
"""
import random
import socket
import struct
import sys


def build_dns_query(name: bytes) -> bytes:
    qid = random.randint(0, 0xFFFF)
    header = struct.pack(">HHHHHH", qid, 0x0100, 1, 0, 0, 0)
    q = b"".join(bytes([len(l)]) + l for l in name.split(b"."))
    return header + q + b"\x00" + struct.pack(">HH", 1, 1)  # A, IN


def socks5_udp_associate(proxy_host: str, proxy_port: int):
    """返回 ((relay_ip, relay_port), control_conn)。

    control_conn 必须一直保持打开：RFC 1928 的 UDP 关联挂在 TCP 控制连接上，
    控制连接关闭即关联结束（客户端一般发 0.0.0.0:0，服务器靠这条 TCP 反查客户端地址）。
    """
    c = socket.create_connection((proxy_host, proxy_port), timeout=5)
    c.sendall(b"\x05\x01\x00")                # ver=5, 1 method, no-auth
    r = c.recv(2)
    if r != b"\x05\x00":
        raise SystemExit(f"auth negotiation failed: {r!r}")
    # UDP ASSOCIATE: cmd=3, ATYP=1, 0.0.0.0:0（客户端口由内核反查）
    c.sendall(b"\x05\x03\x00\x01\x00\x00\x00\x00\x00\x00")
    reply = c.recv(262)
    if reply[1] != 0:
        raise SystemExit(f"udp associate failed: code={reply[1]}")
    atyp = reply[3]
    if atyp == 1:
        relay_ip = ".".join(map(str, reply[4:8]))
        (relay_port,) = struct.unpack(">H", reply[8:10])
        return (relay_ip, relay_port), c
    c.close()
    raise SystemExit(f"unexpected atyp={atyp}")


def udp_relay_sendto(relay: str, target_ip: str, target_port: int, payload: bytes) -> bytes:
    # RFC1928 分帧: RSV(2) FRG(1) ATYP(1) ADDR PORT payload
    ip = socket.inet_aton(target_ip)
    frame = b"\x00\x00\x00\x01" + ip + struct.pack(">H", target_port) + payload
    u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    u.settimeout(5)
    u.sendto(frame, relay)
    data, _ = u.recvfrom(65535)
    # 回包同样带 RSV(2)+FRG(1)+ATYP(1)+addr+port，全部剥掉
    assert data[2] == 0, f"奇怪的 FRG: {data[2]}"
    atyp = data[3]
    addr_len = {1: 4, 3: 1 + data[4], 4: 16}.get(atyp)
    return data[4 + addr_len + 2:]


def main():
    proxy_host = sys.argv[1] if len(sys.argv) > 1 else "127.0.0.1"
    proxy_port = int(sys.argv[2]) if len(sys.argv) > 2 else 7890
    dns_server, dns_port = ("223.5.5.5", 53)
    domain = "example.com"
    if len(sys.argv) > 3:
        host, _, port = sys.argv[3].partition(":")
        dns_server = host
        dns_port = int(port or 53)
    if len(sys.argv) > 4:
        domain = sys.argv[4]

    relay, ctrl = socks5_udp_associate(proxy_host, proxy_port)
    print(f"UDP relay: {relay}  (control conn kept open: {ctrl.getsockname()})")

    query = build_dns_query(domain.encode())
    resp = udp_relay_sendto(relay, dns_server, dns_port, query)
    answers = struct.unpack(">H", resp[6:8])[0]
    rr = struct.unpack(">H", resp[10:12])[0]

    # 极简解析：从第 12 字节扫完问题段，接着扫 answer 段
    i = 12
    while resp[i] != 0:
        i += resp[i] + 1
    i += 5  # 0 终止符 + QTYPE + QCLASS
    ips = []
    for _ in range(answers):
        if resp[i] & 0xC0 == 0xC0:
            i += 2                       # 压缩指针
        else:
            while resp[i] != 0:
                i += resp[i] + 1
            i += 1
        rtype, rclass, ttl, rlen = struct.unpack(">HHIH", resp[i:i + 10])
        i += 10
        if rtype == 1 and rlen == 4:
            ips.append(socket.inet_ntoa(resp[i:i + rlen]))
        i += rlen
    print(f"DNS over UDP proxy: {domain} -> {ips or f'{rr} 条非A RR'}")
    ctrl.close()   # 查询结束再关控制连接，UDP 关联随之结束


if __name__ == "__main__":
    main()
