"""Optional per-socket AMap egress; verified TLS, no global network changes."""
from contextlib import contextmanager
import ctypes
import http.client
import ipaddress
import os
import secrets
import socket
import ssl
import struct
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

_HOST = 'restapi.amap.com'
_DNS = '223.5.5.5'
_CACHE = {}
_LOCK = threading.Lock()


def _native_index_for_alias(alias):
    """Resolve the current Windows interface index using IP Helper."""
    api = ctypes.WinDLL('Iphlpapi.dll')
    luid = ctypes.c_uint64()
    index = ctypes.c_uint32()
    alias_to_luid = api.ConvertInterfaceAliasToLuid
    alias_to_luid.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_uint64)]
    alias_to_luid.restype = ctypes.c_ulong
    luid_to_index = api.ConvertInterfaceLuidToIndex
    luid_to_index.argtypes = [ctypes.POINTER(ctypes.c_uint64), ctypes.POINTER(ctypes.c_uint32)]
    luid_to_index.restype = ctypes.c_ulong
    if alias_to_luid(alias, ctypes.byref(luid)) or luid_to_index(ctypes.byref(luid), ctypes.byref(index)):
        raise OSError('AMap interface alias unavailable')
    return index.value


def _interface_index(configured, alias):
    """Use a named Windows adapter or the legacy explicit numeric index."""
    if not alias:
        if not configured.isdecimal() or not 0 < int(configured) < 2**32:
            raise OSError('Invalid AMap interface configuration')
        return int(configured)
    if os.name != 'nt' or len(alias) > 128 or any(ord(char) < 32 for char in alias):
        raise OSError('Invalid AMap interface alias')
    try:
        index = _native_index_for_alias(alias)
    except (OSError, AttributeError) as exc:
        raise OSError('AMap interface alias lookup failed') from exc
    if type(index) is not int or not 0 < index < 2**32:
        raise OSError('AMap interface alias unavailable')
    return index


def _name(packet, offset):
    labels, visited, end = [], set(), None
    for _ in range(128):
        if offset >= len(packet) or offset in visited:
            raise OSError('Invalid AMap DNS response')
        visited.add(offset)
        size = packet[offset]
        if size == 0:
            return '.'.join(labels).lower(), end if end is not None else offset + 1
        if size & 0xc0 == 0xc0:
            if offset + 1 >= len(packet):
                raise OSError('Invalid AMap DNS response')
            if end is None:end = offset + 2
            offset = (size & 0x3f) << 8 | packet[offset+1]
            continue
        if size > 63 or offset + size + 1 > len(packet):
            raise OSError('Invalid AMap DNS response')
        try:labels.append(packet[offset+1:offset+size+1].decode('ascii'))
        except UnicodeError:raise OSError('Invalid AMap DNS response') from None
        offset += size + 1
    raise OSError('Invalid AMap DNS response')


def _answers(packet, transaction, question):
    if len(packet) < 12:
        raise OSError('Invalid AMap DNS response')
    tx, flags, qd, an, _, _ = struct.unpack('!6H', packet[:12])
    if (tx != transaction or not flags & 0x8000 or flags & 0x7a0f or qd != 1
            or packet[12:12+len(question)] != question):
        raise OSError('Invalid AMap DNS response')
    offset = 12 + len(question)
    addresses, ttls, records, aliases = [], [], [], {}
    for _ in range(an):
        owner, offset = _name(packet, offset)
        if offset + 10 > len(packet):
            raise OSError('Invalid AMap DNS response')
        kind, cls, ttl, size = struct.unpack('!HHIH', packet[offset:offset+10])
        offset += 10
        if offset + size > len(packet):
            raise OSError('Invalid AMap DNS response')
        if kind == 1 and cls == 1 and size == 4:
            address = socket.inet_ntoa(packet[offset:offset+4])
            ip = ipaddress.ip_address(address)
            if (not ip.is_global or ip.is_multicast or ip.is_reserved
                    or ip.is_unspecified or ip.is_loopback or ip.is_link_local):
                raise OSError('AMap DNS returned a non-public address')
            records.append((owner,address,ttl))
        elif kind == 5 and cls == 1:
            target, end = _name(packet, offset)
            if end > offset + size or owner in aliases:
                raise OSError('Invalid AMap DNS alias')
            aliases[owner] = (target,ttl)
        offset += size
    allowed, current = {_HOST}, _HOST
    for _ in range(16):
        if current not in aliases:break
        current, ttl = aliases[current]
        if current in allowed:raise OSError('Invalid AMap DNS alias cycle')
        allowed.add(current);ttls.append(min(ttl,300))
    else:raise OSError('Invalid AMap DNS alias chain')
    for owner,address,ttl in records:
        if owner in allowed:
            addresses.append(address);ttls.append(min(ttl,300))
    if not addresses:
        raise OSError('AMap public DNS returned no address')
    return tuple(dict.fromkeys(addresses)), min(ttls)


def _bind_interface(sock, index):
    sock.setsockopt(socket.IPPROTO_IP, getattr(socket, 'IP_UNICAST_IF', 31), struct.pack('!I', index))


def _resolve(index, timeout):
    now = time.monotonic()
    with _LOCK:
        entry = _CACHE.get(index)
        if entry and entry[0] > now:
            return entry[1]
    transaction = secrets.randbelow(65536)
    question = b''.join(bytes([len(label)]) + label.encode('ascii') for label in _HOST.split('.')) + b'\0' + struct.pack('!HH', 1, 1)
    query = struct.pack('!6H', transaction, 0x0100, 1, 0, 0, 0) + question
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        _bind_interface(sock, index)
        sock.settimeout(min(2.0, timeout))
        sock.sendto(query, (_DNS, 53))
        packet, peer = sock.recvfrom(4096)
    if peer != (_DNS, 53):
        raise OSError('Invalid AMap DNS peer')
    addresses, ttl = _answers(packet, transaction, question)
    with _LOCK:
        if ttl > 0:_CACHE[index] = (time.monotonic() + ttl, addresses)
        # Interface changes cannot grow the cache indefinitely.
        if len(_CACHE) > 8:
            del _CACHE[next(iter(_CACHE))]
    return addresses


class _BoundedResponse:
    def __init__(self, response):
        self._response = response
        self._remaining = 8 * 1024 * 1024
        length = response.headers.get('Content-Length')
        if length is not None:
            try:valid = 0 <= int(length) <= self._remaining
            except (TypeError,ValueError):valid = False
            if not valid:raise OSError('AMap response exceeds size limit')

    def read(self, amount=None):
        amount = self._remaining + 1 if amount is None or amount < 0 else min(amount, self._remaining + 1)
        data = self._response.read(amount)
        self._remaining -= len(data)
        if self._remaining < 0:
            raise OSError('AMap response exceeds size limit')
        return data

    def __getattr__(self, name):
        return getattr(self._response, name)


@contextmanager
def urlopen(request, timeout=8, **kwargs):
    """Use the configured interface only for fixed-host HTTPS AMap GET calls.

    Other providers and the default configuration retain urllib's behavior.
    The explicit route never honors an unverified SSL context or redirects.
    """
    raw = request.full_url if isinstance(request, urllib.request.Request) else str(request)
    parsed = urllib.parse.urlsplit(raw)
    configured = os.environ.get('AMAP_INTERFACE_INDEX', '').strip()
    alias = os.environ.get('AMAP_INTERFACE_ALIAS', '').strip()
    if (not configured and not alias) or parsed.hostname != _HOST:
        with urllib.request.urlopen(request, timeout=timeout, **kwargs) as response:
            yield response
        return
    if (parsed.scheme != 'https' or parsed.port not in (None, 443) or parsed.username
            or parsed.password or parsed.fragment or '\r' in raw or '\n' in raw):
        raise OSError('Invalid AMap transport URL')
    if isinstance(request, urllib.request.Request) and request.get_method() != 'GET':
        raise OSError('AMap transport supports GET only')
    index = _interface_index(configured, alias)
    budget = max(.2, min(float(timeout), 12.0))
    deadline = time.monotonic() + budget
    addresses = _resolve(index, budget)
    if time.monotonic() >= deadline:
        raise TimeoutError('AMap DNS deadline exceeded')
    connection = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    tls = response = None
    holder = [connection]
    def abort():
        try:holder[0].shutdown(socket.SHUT_RDWR)
        except (OSError,AttributeError):pass
    timer = threading.Timer(max(.05,deadline-time.monotonic()),abort)
    timer.daemon = True
    timer.start()
    try:
        _bind_interface(connection, index)
        connection.settimeout(max(.05, deadline - time.monotonic()))
        connection.connect((addresses[0], 443))
        connection.settimeout(max(.05, deadline - time.monotonic()))
        tls = ssl.create_default_context().wrap_socket(connection, server_hostname=_HOST)
        holder[0] = tls
        tls.settimeout(max(.05, deadline - time.monotonic()))
        path = urllib.parse.urlunsplit(('', '', parsed.path or '/', parsed.query, ''))
        tls.sendall(('GET ' + path + ' HTTP/1.1\r\nHost: ' + _HOST + '\r\n'
                     'User-Agent: green-agent/2.0\r\nAccept-Encoding: identity\r\nConnection: close\r\n\r\n').encode('ascii'))
        response = http.client.HTTPResponse(tls)
        response.begin()
        if 300 <= response.status < 400:
            raise OSError('AMap transport redirect refused')
        if response.status >= 400:
            raise urllib.error.HTTPError('https://' + _HOST, response.status,
                                         'AMap provider error', response.headers, None)
        yield _BoundedResponse(response)
    finally:
        timer.cancel()
        if response is not None: response.close()
        if tls is not None: tls.close()
        connection.close()
