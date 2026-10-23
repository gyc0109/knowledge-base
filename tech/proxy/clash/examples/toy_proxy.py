#!/usr/bin/env python3
"""最小教学代理：HTTP CONNECT -> 规则匹配 -> 拨号 -> 双向转发。

只用标准库，故意砍掉 TLS 解密、UDP、fake-ip、规则集和负载均衡，
把 mihomo 的主干压到一百行左右：

    入站适配器  ->  Metadata  ->  Dispatcher.Match  ->  outbound.Dial  ->  relay

用法：
    python3 examples/toy_proxy.py            # 监听 127.0.0.1:18080
    curl -x http://127.0.0.1:18080 -I https://example.com
"""

import socket
import sys
import threading

LISTEN = ("127.0.0.1", 18080)

# 顺序匹配，第一条命中即返回。真实的 mihomo 支持 DOMAIN / DOMAIN-SUFFIX /
# DOMAIN-KEYWORD / GEOIP / IP-CIDR / RULE-SET 等，这里只保留三种。
RULES = [
    ("DOMAIN-SUFFIX", "blocked.example", "REJECT"),
    ("DOMAIN-SUFFIX", "example.com", "DIRECT"),
    ("MATCH", "", "DIRECT"),
]


def match(host: str) -> str:
    """返回命中规则的动作。等价于 mihomo 的 Dispatcher.Match 顺序遍历。"""
    host = host.lower()
    for kind, value, action in RULES:
        if kind == "MATCH":
            return action
        if kind == "DOMAIN-SUFFIX" and (host == value or host.endswith("." + value)):
            return action
        if kind == "DOMAIN-KEYWORD" and value in host:
            return action
    return "DIRECT"


def read_request(conn: socket.socket) -> tuple[str, bytes] | None:
    """读到 \\r\\n\\r\\n 为止。返回 (请求行, 头部之后残留的字节)。

    CONNECT 之后客户端可能立刻发 TLS ClientHello，和请求头挤在同一个包里，
    这部分必须原样转给上游，不能丢——这也是真实代理容易踩的坑。
    """
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = conn.recv(4096)
        if not chunk or len(data) > 65536:
            return None
        data += chunk
    head, _, rest = data.partition(b"\r\n\r\n")
    request_line = head.split(b"\r\n", 1)[0].decode("latin1")
    return request_line, rest


def relay(client: socket.socket, upstream: socket.socket) -> None:
    """两个方向各一个线程，任一方向 EOF 后关闭对端的写方向。

    mihomo 里对应 tunnel 的 relay 双协程 + 半关闭（CloseWrite）语义。
    """

    def pump(src: socket.socket, dst: socket.socket) -> None:
        try:
            while True:
                data = src.recv(65536)
                if not data:
                    break
                dst.sendall(data)
        except OSError:
            pass
        finally:
            try:
                dst.shutdown(socket.SHUT_WR)
            except OSError:
                pass

    back = threading.Thread(target=pump, args=(upstream, client), daemon=True)
    back.start()
    pump(client, upstream)
    back.join()


def handle(conn: socket.socket, addr: tuple[str, int]) -> None:
    try:
        parsed = read_request(conn)
        if parsed is None:
            return
        request_line, rest = parsed

        # ---- 1. 解析请求，构造 Metadata ----
        parts = request_line.split(" ")
        if len(parts) != 3:
            conn.sendall(b"HTTP/1.1 400 Bad Request\r\n\r\n")
            return
        method, target, _ = parts
        if method != "CONNECT":
            conn.sendall(b"HTTP/1.1 501 Not Implemented\r\n\r\nonly CONNECT is supported")
            return
        host, _, port_text = target.rpartition(":")
        if not host:
            conn.sendall(b"HTTP/1.1 400 Bad Request\r\n\r\n")
            return
        port = int(port_text)
        metadata = {
            "source": addr,
            "host": host,
            "port": port,
            "network": "tcp",
        }

        # ---- 2. 规则匹配 ----
        action = match(host)
        print(f"[{addr[0]}:{addr[1]}] {host}:{port} -> {action}", flush=True)

        if action == "REJECT":
            conn.sendall(b"HTTP/1.1 403 Forbidden\r\n\r\n")
            return

        # ---- 3. 拨号。DIRECT 是直接 connect，换成代理出站就是先连节点、
        #         再把目标地址写进协议报文（trojan/anytls 都是这么做的）。----
        upstream = socket.create_connection((host, port), timeout=10)
        conn.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        if rest:
            upstream.sendall(rest)

        # ---- 4. 双向转发 ----
        relay(conn, upstream)
        upstream.close()
    except (OSError, ValueError) as exc:
        print(f"[{addr[0]}:{addr[1]}] error: {exc}", file=sys.stderr)
    finally:
        conn.close()


def main() -> None:
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(LISTEN)
    server.listen(128)
    print(f"listening on {LISTEN[0]}:{LISTEN[1]}", flush=True)
    try:
        while True:
            conn, addr = server.accept()
            threading.Thread(target=handle, args=(conn, addr), daemon=True).start()
    except KeyboardInterrupt:
        pass
    finally:
        server.close()


if __name__ == "__main__":
    main()
