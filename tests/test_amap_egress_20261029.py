"""Per-socket egress retains TLS/host boundaries and never changes global DNS."""
from contextlib import contextmanager
from types import SimpleNamespace
import os
import socket
import struct
import urllib.request
import pytest
from utils import amap_http as transport


QUESTION=b'\x07restapi\x04amap\x03com\0'+struct.pack('!HH',1,1)


def packet(ip='59.82.132.217',tx=123,flags=0x8180,ttl=600):
    return struct.pack('!6H',tx,flags,1,1,0,0)+QUESTION+b'\xc0\x0c'+struct.pack('!HHIH',1,1,ttl,4)+socket.inet_aton(ip)


def test_public_dns_result_is_bounded_and_versionless():
    addresses,ttl=transport._answers(packet(),123,QUESTION)
    assert addresses==('59.82.132.217',) and ttl==300


@pytest.mark.parametrize('data',[
    b'',packet(tx=124),packet(flags=0x8380),packet(flags=0x8183),packet(flags=0x8980),
    packet('127.0.0.1'),packet('10.1.2.3'),packet('198.18.0.136'),packet()[:-1],
    packet()[:12]+b'wrong question'+packet()[12+14:]
])
def test_dns_bad_transaction_question_truncation_or_private_address_rejected(data):
    with pytest.raises(OSError):transport._answers(data,123,QUESTION)


@pytest.mark.parametrize('host,enabled',[('https://restapi.amap.com/v3/ip',False),('https://example.invalid/',True)])
def test_default_and_other_hosts_keep_original_transport(monkeypatch,host,enabled):
    if enabled:monkeypatch.setenv('AMAP_INTERFACE_INDEX','17')
    else:monkeypatch.delenv('AMAP_INTERFACE_INDEX',raising=False)
    calls=[]
    @contextmanager
    def original(*args,**kwargs):calls.append((args,kwargs));yield SimpleNamespace(read=lambda:b'original')
    monkeypatch.setattr(urllib.request,'urlopen',original)
    with transport.urlopen(host,timeout=2) as response:assert response.read()==b'original'
    assert calls[0][0][0]==host and calls[0][1]['timeout']==2


@pytest.mark.parametrize('value',['0','-1','oops','4294967296'])
def test_invalid_interface_does_not_fall_back_silently(monkeypatch,value):
    monkeypatch.setenv('AMAP_INTERFACE_INDEX',value)
    with pytest.raises(OSError):
        with transport.urlopen('https://restapi.amap.com/v3/ip'):pass


@pytest.mark.parametrize('url',[
    'http://restapi.amap.com/v3/ip','https://user:pass@restapi.amap.com/v3/ip',
    'https://restapi.amap.com:8443/v3/ip','https://restapi.amap.com/v3/ip#fragment',
    'https://restapi.amap.com/v3/ip\r\nInjected: value'
])
def test_fixed_host_verified_https_only(monkeypatch,url):
    monkeypatch.setenv('AMAP_INTERFACE_INDEX','17')
    with pytest.raises(OSError):
        with transport.urlopen(url):pass


def test_direct_socket_uses_interface_and_original_tls_name(monkeypatch):
    monkeypatch.setenv('AMAP_INTERFACE_INDEX','17')
    calls=[]
    class Connection:
        def setsockopt(self,*a):calls.append(('option',a))
        def settimeout(self,*a):pass
        def connect(self,target):calls.append(('connect',target))
        def sendall(self,data):calls.append(('request',data))
        def close(self):calls.append(('closed',True))
    connection=Connection()
    monkeypatch.setattr(transport,'_resolve',lambda *a:('59.82.132.217',))
    monkeypatch.setattr(transport.socket,'socket',lambda *a:connection)
    def wrap(sock,server_hostname):calls.append(('tls_name',server_hostname));return sock
    monkeypatch.setattr(transport.ssl,'create_default_context',lambda:SimpleNamespace(wrap_socket=wrap))
    monkeypatch.setattr(transport.http.client,'HTTPResponse',lambda *a:SimpleNamespace(
        begin=lambda:None,status=200,headers={},read=lambda size:b'{"status":"1"}',close=lambda:None))
    with transport.urlopen('https://restapi.amap.com/v3/ip?key=synthetic',context=object()) as r:
        assert r.read()==b'{"status":"1"}'
    assert ('tls_name','restapi.amap.com') in calls
    assert ('connect',('59.82.132.217',443)) in calls
    assert any(c[0]=='option' and c[1][2]==struct.pack('!I',17) for c in calls)
    request=next(c[1] for c in calls if c[0]=='request')
    assert b'Host: restapi.amap.com\r\n' in request and b'synthetic' in request
    assert ('closed',True) in calls


def test_dns_cache_skips_network_and_is_interface_specific(monkeypatch):
    monkeypatch.setattr(transport,'_CACHE',{17:(transport.time.monotonic()+10,('59.82.132.217',))})
    monkeypatch.setattr(transport.socket,'socket',lambda *a:pytest.fail('cache hit must not use network'))
    assert transport._resolve(17,1)==('59.82.132.217',)


@pytest.mark.skipif(os.name != 'nt', reason='Named IPv4 interface lookup uses Windows PowerShell')
def test_named_interface_recovers_from_stale_numeric_index(monkeypatch):
    monkeypatch.setenv('AMAP_INTERFACE_ALIAS', 'WLAN')
    monkeypatch.setenv('AMAP_INTERFACE_INDEX', '17')
    calls = []
    def lookup(alias):
        calls.append(alias)
        return 18 if len(calls) == 1 else 19
    monkeypatch.setattr(transport, '_native_index_for_alias', lookup)
    assert transport._interface_index('17', 'WLAN') == 18
    assert transport._interface_index('17', 'WLAN') == 19
    assert calls == ['WLAN', 'WLAN'], 'A changed index must be observed on the next request'


@pytest.mark.skipif(os.name != 'nt', reason='Named IPv4 interface lookup uses Windows PowerShell')
@pytest.mark.parametrize('response', [0, 2**32, 'invalid', OSError('unknown alias')])
def test_named_interface_lookup_fails_closed(monkeypatch, response):
    def lookup(alias):
        if isinstance(response, Exception):
            raise response
        return response
    monkeypatch.setattr(transport, '_native_index_for_alias', lookup)
    with pytest.raises(OSError):
        transport._interface_index('17', 'WLAN')


@pytest.mark.skipif(os.name != 'nt', reason='Windows IP Helper is required')
def test_named_interface_native_api_matches_current_system_index():
    try:
        index = transport._interface_index('', 'WLAN')
    except OSError:
        pytest.skip('This Windows runner has no WLAN alias')
    assert index in {number for number, _ in socket.if_nameindex()}


def test_response_read_has_a_size_limit():
    source=SimpleNamespace(read=lambda n:b'x'*n,headers={})
    with pytest.raises(OSError):transport._BoundedResponse(source).read()


def test_dns_a_record_must_belong_to_question_or_cname_chain():
    data=struct.pack('!6H',123,0x8180,1,1,0,0)+QUESTION+b'\x07example\x03com\0'+struct.pack('!HHIH',1,1,100,4)+socket.inet_aton('59.82.132.217')
    with pytest.raises(OSError):transport._answers(data,123,QUESTION)


@pytest.mark.parametrize('ip',['224.1.2.3','0.0.0.0','240.0.0.1'])
def test_dns_multicast_or_reserved_rejected(ip):
    with pytest.raises(OSError):transport._answers(packet(ip),123,QUESTION)


@pytest.mark.parametrize('ttl',[0,2])
def test_cname_shorter_ttl_limits_cache(ttl):
    alias=b'\x03api\x04amap\x03com\0'
    data=struct.pack('!6H',123,0x8180,1,2,0,0)+QUESTION
    data+=b'\xc0\x0c'+struct.pack('!HHIH',5,1,ttl,len(alias))+alias
    data+=alias+struct.pack('!HHIH',1,1,600,4)+socket.inet_aton('59.82.132.217')
    assert transport._answers(data,123,QUESTION)==(('59.82.132.217',),ttl)


def test_content_length_is_rejected_before_read():
    source=SimpleNamespace(headers={'Content-Length':str(9*1024*1024)},read=lambda *a:pytest.fail('oversize body must not be read'))
    with pytest.raises(OSError):transport._BoundedResponse(source)
