"""
统一出站网络 Egress / SSRF 零信任守卫 (P0-1 + CE-8.3)

所有对外 HTTP/URL 请求（工具调用、OCR、Playwright、MCP URL 传输等）在发包前
必须经过 `validate_egress_url` / `resolve_and_pin_egress_url` 校验：
1. 严格限制协议为 `http` / `https`，显式阻断 `file://`、`ftp://`、`gopher://`、`data:` 等危险协议；
2. 拦截本机回环、私网 RFC1918、链路本地 / 云元数据 (`169.254.169.254`)、CGNAT (`100.64.0.0/10`)、
   未指定地址 (`0.0.0.0/8`)、IPv6 loopback (`::1`) / ULA (`fc00::/7`) / link-local (`fe80::/10`) /
   IPv4-mapped IPv6 (`::ffff:0:0/96`, 还原为 IPv4 按同规则拦截)；
3. 显式解析并拦截整数 IP (`2130706433`)、八进制 IP (`0177.0.0.1`)、十六进制 IP (`0x7f000001`) 与简写 IP (`127.1`)；
4. 对域名执行 DNS 解析（支持测试注入 `resolver`），逐条校验全部解析结果并支持 vetted IP 钉扎
   (`resolve_and_pin_egress_url`) 与重定向逐跳校验 (`validate_redirect_url` / `safe_egress_request`)，
   防止 DNS 重绑定与 HTTP 302 跳转至私网/元数据地址。
"""
from __future__ import annotations

from dataclasses import dataclass
import http.client
import ipaddress
import re
import socket
import ssl
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple
import urllib.error
from urllib.parse import urljoin, urlsplit
import urllib.request

_ALLOWED_SCHEMES = frozenset({"http", "https"})

_BLOCKED_HOSTNAMES = frozenset({
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "ip6-loopback",
    "metadata.google.internal",
    "metadata",
})

_BLOCKED_IPV4_NETS = (
    ipaddress.ip_network("127.0.0.0/8"),      # Loopback
    ipaddress.ip_network("10.0.0.0/8"),       # RFC 1918 private
    ipaddress.ip_network("172.16.0.0/12"),    # RFC 1918 private
    ipaddress.ip_network("192.168.0.0/16"),   # RFC 1918 private
    ipaddress.ip_network("169.254.0.0/16"),   # Link-local & cloud metadata (169.254.169.254)
    ipaddress.ip_network("0.0.0.0/8"),        # "This" network / unspecified
    ipaddress.ip_network("100.64.0.0/10"),    # CGNAT (RFC 6598)
    ipaddress.ip_network("224.0.0.0/4"),      # Multicast
    ipaddress.ip_network("240.0.0.0/4"),      # Reserved / broadcast
)

_BLOCKED_IPV6_NETS = (
    ipaddress.ip_network("::1/128"),          # Loopback
    ipaddress.ip_network("::/128"),           # Unspecified
    ipaddress.ip_network("fc00::/7"),         # Unique Local Address (ULA)
    ipaddress.ip_network("fe80::/10"),        # Link-local
    ipaddress.ip_network("ff00::/8"),         # Multicast
    ipaddress.ip_network("fec0::/10"),        # Deprecated site-local
)

_INT_PART_RE = re.compile(r"^(?:0[xX][0-9a-fA-F]+|0[0-7]*|[1-9][0-9]*)$")


class EgressBlockedError(ValueError):
    """出站 URL 触发 SSRF / 零信任 Egress 拦截时抛出。"""


@dataclass(frozen=True)
class ValidatedEgressTarget:
    """校验通过且已钉扎公网 IP 的出站目标（防止二次解析 DNS 重绑定）。"""
    url: str
    scheme: str
    host: str
    port: int
    pinned_ip: str
    resolved_ips: Tuple[str, ...]


def _parse_int_component(part: str) -> Optional[int]:
    if not part or not _INT_PART_RE.match(part):
        return None
    try:
        if part.startswith(("0x", "0X")):
            return int(part, 16)
        if part.startswith("0") and len(part) > 1:
            return int(part, 8)
        return int(part, 10)
    except ValueError:
        return None


def _parse_obfuscated_ipv4(host: str) -> Optional[ipaddress.IPv4Address]:
    """解析标准/整数/八进制/十六进制/简写 IPv4 字面量（POSIX inet_aton 规则）。"""
    raw = host.strip()
    if not raw or ":" in raw:
        return None
    # Fast path: standard dotted-quad
    try:
        return ipaddress.IPv4Address(raw)
    except ValueError:
        pass

    parts = raw.split(".")
    if not (1 <= len(parts) <= 4):
        return None
    vals: List[int] = []
    for p in parts:
        v = _parse_int_component(p)
        if v is None or v < 0:
            return None
        vals.append(v)

    if len(vals) == 1:
        val = vals[0]
        if val > 0xFFFFFFFF:
            return None
        return ipaddress.IPv4Address(val)
    if len(vals) == 2:
        a, b = vals
        if a > 0xFF or b > 0xFFFFFF:
            return None
        return ipaddress.IPv4Address((a << 24) | b)
    if len(vals) == 3:
        a, b, c = vals
        if a > 0xFF or b > 0xFF or c > 0xFFFF:
            return None
        return ipaddress.IPv4Address((a << 24) | (b << 16) | c)
    # len == 4
    a, b, c, d = vals
    if any(x > 0xFF for x in (a, b, c, d)):
        return None
    return ipaddress.IPv4Address((a << 24) | (b << 16) | (c << 8) | d)


def _is_blocked_ipv4(ip: ipaddress.IPv4Address) -> bool:
    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    ):
        return True
    return any(ip in net for net in _BLOCKED_IPV4_NETS)


def _is_blocked_ipv6(ip: ipaddress.IPv6Address) -> bool:
    if ip.ipv4_mapped is not None:
        return _is_blocked_ipv4(ip.ipv4_mapped)
    if ip.sixtofour is not None and _is_blocked_ipv4(ip.sixtofour):
        return True
    if ip.teredo is not None:
        server, client = ip.teredo
        if _is_blocked_ipv4(server) or _is_blocked_ipv4(client):
            return True
    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    ):
        return True
    return any(ip in net for net in _BLOCKED_IPV6_NETS)


def is_private_or_blocked_ip(ip_str: str) -> bool:
    """判断 IP 字符串（含整数/八进制/十六进制 IPv4 与 IPv4-mapped IPv6）是否属于被阻断地址。

    对非法 IP 字符串采取 fail-closed（返回 True）。
    """
    if not isinstance(ip_str, str):
        return True
    raw = ip_str.strip()
    if not raw:
        return True
    if raw.startswith("[") and raw.endswith("]"):
        raw = raw[1:-1]
    if "%" in raw:
        raw = raw.split("%", 1)[0]

    obf_v4 = _parse_obfuscated_ipv4(raw)
    if obf_v4 is not None:
        return _is_blocked_ipv4(obf_v4)

    try:
        addr = ipaddress.ip_address(raw)
    except ValueError:
        return True
    if isinstance(addr, ipaddress.IPv4Address):
        return _is_blocked_ipv4(addr)
    return _is_blocked_ipv6(addr)


def _host_matches_allowlist(host: str, allowed_hosts: Iterable[str]) -> bool:
    normalized = host.strip().rstrip(".").lower()
    for pattern in allowed_hosts:
        p = str(pattern or "").strip().rstrip(".").lower()
        if not p:
            continue
        if p.startswith("*."):
            suffix = p[1:]
            if normalized.endswith(suffix) and len(normalized) > len(suffix):
                return True
        elif normalized == p:
            return True
    return False


def _extract_ips_from_resolver_result(results: Any) -> List[str]:
    ips: List[str] = []
    if not results:
        return ips
    for item in results:
        if isinstance(item, str):
            ips.append(item)
        elif isinstance(item, (tuple, list)) and len(item) >= 5:
            sockaddr = item[4]
            if isinstance(sockaddr, (tuple, list)) and sockaddr:
                ips.append(str(sockaddr[0]))
        elif isinstance(item, (tuple, list)) and item:
            ips.append(str(item[0]))
    return ips


def _resolve_host_ips(
    host: str,
    port: int,
    resolver: Optional[Callable[..., Any]],
) -> List[str]:
    if resolver is None:
        raw = socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM)
        return _extract_ips_from_resolver_result(raw)
    try:
        raw = resolver(host, port)
    except TypeError:
        raw = resolver(host)
    return _extract_ips_from_resolver_result(raw)


def resolve_and_pin_egress_url(
    url: str,
    *,
    allowed_hosts: Optional[Sequence[str]] = None,
    resolver: Optional[Callable[..., Any]] = None,
) -> ValidatedEgressTarget:
    """校验出站 URL 并返回已钉扎公网 IP 的 `ValidatedEgressTarget`。"""
    if not isinstance(url, str) or not url.strip():
        raise EgressBlockedError("empty_url")
    cleaned = url.strip()
    if any(ch in cleaned for ch in ("\r", "\n", "\x00")):
        raise EgressBlockedError("control_char_in_url")

    parsed = urlsplit(cleaned)
    scheme = (parsed.scheme or "").lower()
    if scheme not in _ALLOWED_SCHEMES:
        raise EgressBlockedError(f"blocked_scheme:{scheme or 'missing'}")

    hostname = parsed.hostname
    if not hostname:
        raise EgressBlockedError("missing_hostname")

    host = hostname.strip().rstrip(".").lower()
    if not host:
        raise EgressBlockedError("missing_hostname")

    if host in _BLOCKED_HOSTNAMES or host.endswith(".localhost"):
        raise EgressBlockedError(f"blocked_hostname:{host}")

    if allowed_hosts is not None:
        if not _host_matches_allowlist(host, allowed_hosts):
            raise EgressBlockedError(f"host_not_allowed:{host}")

    try:
        port = parsed.port or (443 if scheme == "https" else 80)
    except ValueError as exc:
        raise EgressBlockedError(f"invalid_port:{exc}") from exc

    # Direct IP literal check (standard IPv4, integer/octal/hex IPv4, IPv6, ::ffff:127.0.0.1)
    host_no_zone = host.split("%", 1)[0]
    obf_v4 = _parse_obfuscated_ipv4(host_no_zone)
    if obf_v4 is not None:
        if _is_blocked_ipv4(obf_v4):
            raise EgressBlockedError(f"blocked_ip:{host_no_zone}->{obf_v4}")
        canonical_ip = str(obf_v4)
        return ValidatedEgressTarget(
            url=cleaned,
            scheme=scheme,
            host=host,
            port=port,
            pinned_ip=canonical_ip,
            resolved_ips=(canonical_ip,),
        )

    try:
        literal_addr = ipaddress.ip_address(host_no_zone)
    except ValueError:
        literal_addr = None

    if literal_addr is not None:
        if is_private_or_blocked_ip(host_no_zone):
            raise EgressBlockedError(f"blocked_ip:{host_no_zone}")
        canonical_ip = str(literal_addr)
        return ValidatedEgressTarget(
            url=cleaned,
            scheme=scheme,
            host=host,
            port=port,
            pinned_ip=canonical_ip,
            resolved_ips=(canonical_ip,),
        )

    # DNS resolution check (fail-closed; inspect every resolved IP)
    try:
        resolved_ips = _resolve_host_ips(host, port, resolver)
    except EgressBlockedError:
        raise
    except Exception as exc:
        raise EgressBlockedError(f"dns_resolution_failed:{host}:{exc}") from exc

    if not resolved_ips:
        raise EgressBlockedError(f"dns_empty_result:{host}")

    canonical_ips: List[str] = []
    for ip in resolved_ips:
        if is_private_or_blocked_ip(ip):
            raise EgressBlockedError(f"blocked_resolved_ip:{host}->{ip}")
        obf = _parse_obfuscated_ipv4(ip)
        canonical_ips.append(str(obf) if obf is not None else ip.strip())

    return ValidatedEgressTarget(
        url=cleaned,
        scheme=scheme,
        host=host,
        port=port,
        pinned_ip=canonical_ips[0],
        resolved_ips=tuple(canonical_ips),
    )


def validate_egress_url(
    url: str,
    *,
    allowed_hosts: Optional[Sequence[str]] = None,
    resolver: Optional[Callable[..., Any]] = None,
) -> str:
    """校验出站 URL，阻断非 http/https 协议、私网/回环/元数据 IP 与 DNS 重绑定。"""
    target = resolve_and_pin_egress_url(
        url,
        allowed_hosts=allowed_hosts,
        resolver=resolver,
    )
    return target.url


def validate_redirect_url(
    current_url: str,
    location: str,
    *,
    allowed_hosts: Optional[Sequence[str]] = None,
    resolver: Optional[Callable[..., Any]] = None,
) -> ValidatedEgressTarget:
    """解析并校验 HTTP 3xx 重定向目标，阻断跳转到私网/元数据/file:// 等危险地址。"""
    if not isinstance(location, str) or not location.strip():
        raise EgressBlockedError("empty_redirect_location")
    next_url = urljoin(current_url, location.strip())
    return resolve_and_pin_egress_url(
        next_url,
        allowed_hosts=allowed_hosts,
        resolver=resolver,
    )


def safe_egress_request(
    url: str,
    *,
    opener: Callable[[ValidatedEgressTarget], Tuple[int, Mapping[str, str], Any]],
    allowed_hosts: Optional[Sequence[str]] = None,
    resolver: Optional[Callable[..., Any]] = None,
    max_redirects: int = 5,
) -> Tuple[int, Mapping[str, str], Any, ValidatedEgressTarget]:
    """执行带 IP 钉扎与逐跳重定向守卫的安全出站请求（纯协议无关，支持离线 stub 注入）。"""
    target = resolve_and_pin_egress_url(url, allowed_hosts=allowed_hosts, resolver=resolver)
    hops = 0
    while True:
        status, headers, body = opener(target)
        if status in (301, 302, 303, 307, 308):
            loc = None
            for k, v in (headers or {}).items():
                if str(k).lower() == "location":
                    loc = v
                    break
            if not loc:
                return status, headers, body, target
            hops += 1
            if hops > max_redirects:
                raise EgressBlockedError(f"too_many_redirects:{hops}")
            target = validate_redirect_url(
                target.url,
                loc,
                allowed_hosts=allowed_hosts,
                resolver=resolver,
            )
            continue
        return status, headers, body, target


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Disable urllib automatic redirects so every hop is vetted before dialing."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class _PinnedHTTPConnection(http.client.HTTPConnection):
    """HTTPConnection that dials a pre-validated pinned IP instead of re-resolving DNS."""

    def __init__(
        self,
        host: str,
        port: Optional[int] = None,
        *,
        pinned_ip: str,
        pinned_port: int,
        timeout: Any = socket._GLOBAL_DEFAULT_TIMEOUT,
        **kwargs: Any,
    ) -> None:
        super().__init__(host, port=port, timeout=timeout, **kwargs)
        self._pinned_ip = pinned_ip
        self._pinned_port = pinned_port

    def connect(self) -> None:
        self.sock = socket.create_connection(
            (self._pinned_ip, self._pinned_port),
            self.timeout,
            self.source_address,
        )
        if self._tunnel_host:
            self._tunnel()


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPSConnection that dials a pre-validated pinned IP while preserving TLS SNI/cert validation."""

    def __init__(
        self,
        host: str,
        port: Optional[int] = None,
        *,
        pinned_ip: str,
        pinned_port: int,
        sni_host: str,
        timeout: Any = socket._GLOBAL_DEFAULT_TIMEOUT,
        context: Optional[ssl.SSLContext] = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(host, port=port, timeout=timeout, context=context, **kwargs)
        self._pinned_ip = pinned_ip
        self._pinned_port = pinned_port
        self._sni_host = sni_host

    def connect(self) -> None:
        raw_sock = socket.create_connection(
            (self._pinned_ip, self._pinned_port),
            self.timeout,
            self.source_address,
        )
        if self._tunnel_host:
            self.sock = raw_sock
            self._tunnel()
            server_hostname = self._tunnel_host
        else:
            server_hostname = self._sni_host
        self.sock = self._context.wrap_socket(raw_sock, server_hostname=server_hostname)


class _PinnedHTTPHandler(urllib.request.HTTPHandler):
    def __init__(self, target: ValidatedEgressTarget) -> None:
        super().__init__()
        self._target = target

    def http_open(self, req: urllib.request.Request) -> Any:
        target = self._target

        def _factory(host: str, **kwargs: Any) -> _PinnedHTTPConnection:
            return _PinnedHTTPConnection(
                host,
                pinned_ip=target.pinned_ip,
                pinned_port=target.port,
                **kwargs,
            )

        return self.do_open(_factory, req)


class _PinnedHTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self, target: ValidatedEgressTarget, context: Optional[ssl.SSLContext] = None) -> None:
        super().__init__(context=context)
        self._target = target

    def https_open(self, req: urllib.request.Request) -> Any:
        target = self._target
        ctx = self._context or ssl.create_default_context()

        def _factory(host: str, **kwargs: Any) -> _PinnedHTTPSConnection:
            kwargs.pop("context", None)
            return _PinnedHTTPSConnection(
                host,
                pinned_ip=target.pinned_ip,
                pinned_port=target.port,
                sni_host=target.host,
                context=ctx,
                **kwargs,
            )

        return self.do_open(_factory, req)


def safe_urllib_urlopen(
    url: str,
    *,
    method: str = "GET",
    headers: Optional[Mapping[str, str]] = None,
    data: Optional[bytes] = None,
    timeout: float = 8.0,
    allowed_hosts: Optional[Sequence[str]] = None,
    max_redirects: int = 5,
    resolver: Optional[Callable[..., Any]] = None,
    opener: Optional[Callable[[ValidatedEgressTarget], Tuple[int, Mapping[str, str], Any]]] = None,
) -> Tuple[int, Dict[str, str], Any, ValidatedEgressTarget]:
    """基于 `safe_egress_request` 的真实 pinned-IP HTTP/HTTPS 请求辅助函数。

    特性：
    - 禁用 urllib 自动重定向；
    - 每一跳在建立 socket 连接前先完成 DNS/IP/协议/白名单校验；
    - 直接拨号 `target.pinned_ip`（防 DNS rebinding），同时保留 Host 与 HTTPS SNI 校验证书。
    """
    if opener is not None:
        status, resp_headers, body, final_target = safe_egress_request(
            url,
            opener=opener,
            allowed_hosts=allowed_hosts,
            resolver=resolver,
            max_redirects=max_redirects,
        )
        return status, dict(resp_headers or {}), body, final_target

    req_headers = dict(headers or {})
    req_method = str(method or "GET").upper()

    def _pinned_opener(target: ValidatedEgressTarget) -> Tuple[int, Dict[str, str], bytes]:
        hop_headers = dict(req_headers)
        if not any(k.lower() == "host" for k in hop_headers):
            default_port = 443 if target.scheme == "https" else 80
            hop_headers["Host"] = (
                target.host if target.port == default_port else f"{target.host}:{target.port}"
            )
        req = urllib.request.Request(
            target.url,
            data=data,
            headers=hop_headers,
            method=req_method,
        )
        url_opener = urllib.request.build_opener(
            _NoRedirectHandler(),
            _PinnedHTTPHandler(target),
            _PinnedHTTPSHandler(target),
        )
        try:
            with url_opener.open(req, timeout=timeout) as resp:
                return int(resp.status), dict(resp.headers.items()), resp.read()
        except urllib.error.HTTPError as err:
            err_headers = dict(err.headers.items()) if err.headers is not None else {}
            try:
                err_body = err.read()
            except Exception:
                err_body = b""
            return int(err.code), err_headers, err_body

    status, resp_headers, body, final_target = safe_egress_request(
        url,
        opener=_pinned_opener,
        allowed_hosts=allowed_hosts,
        resolver=resolver,
        max_redirects=max_redirects,
    )
    return status, dict(resp_headers or {}), body, final_target


__all__ = [
    "EgressBlockedError",
    "ValidatedEgressTarget",
    "is_private_or_blocked_ip",
    "resolve_and_pin_egress_url",
    "validate_egress_url",
    "validate_redirect_url",
    "safe_egress_request",
    "safe_urllib_urlopen",
]
