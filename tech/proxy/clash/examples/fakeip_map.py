#!/usr/bin/env python3
"""fake-ip 最小模型：域名分配到假地址，连接进来时用假地址反查域名。

mihomo 的 fake-ip 干的就是这两件事，只是实现更复杂：
    - 用池子/trie 管理 198.18.0.0/15，带 TTL 和持久化（cache.db）；
    - 有 fake-ip-filter 例外表，命中的域名照常返回真实 IP；
    - DNS 应答里的 TTL 固定为 1，逼客户端每次都来问，防止缓存过期后映射失效。

这里只保留「分配一次、之后稳定」和「反查」两个性质，方便观察。
"""

import ipaddress

POOL_START = int(ipaddress.IPv4Address("198.18.0.0"))
POOL_SIZE = 1 << 17  # 198.18.0.0/15 共 131072 个地址


class FakeIPPool:
    def __init__(self, start: int = POOL_START, size: int = POOL_SIZE) -> None:
        self._start = start
        self._size = size
        self._next = 1  # 0 留给网关/保留，真实实现也跳过首尾
        self._host_to_ip: dict[str, str] = {}
        self._ip_to_host: dict[str, str] = {}

    def allocate(self, host: str) -> str:
        """域名 -> 假 IP。同一个域名永远拿到同一个地址（幂等）。"""
        host = host.lower()
        if host in self._host_to_ip:
            return self._host_to_ip[host]
        if self._next >= self._size:
            raise RuntimeError("fake-ip pool exhausted")
        ip = str(ipaddress.IPv4Address(self._start + self._next))
        self._next += 1
        self._host_to_ip[host] = ip
        self._ip_to_host[ip] = host
        return ip

    def lookup(self, ip: str) -> str | None:
        """假 IP -> 域名。透明代理收到连接后靠它还原目标域名。"""
        return self._ip_to_host.get(ip)

    def is_fake(self, ip: str) -> bool:
        n = int(ipaddress.IPv4Address(ip))
        return self._start <= n < self._start + self._size

    def __len__(self) -> int:
        return len(self._host_to_ip)


def main() -> None:
    pool = FakeIPPool()

    print("== 分配 ==")
    for host in ["example.com", "www.example.com", "example.com", "api.github.com"]:
        ip = pool.allocate(host)
        print(f"{host:20s} -> {ip}")

    print("\n== 反查（连接到达时）==")
    for ip in ["198.18.0.1", "198.18.0.3", "198.19.255.255", "93.184.216.34"]:
        host = pool.lookup(ip)
        print(f"{ip:16s} fake={pool.is_fake(ip)!s:5s} host={host}")

    print(f"\n映射条目数：{len(pool)}（example.com 问两次只占一条）")


if __name__ == "__main__":
    main()
