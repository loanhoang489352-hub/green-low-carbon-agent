from agent.travel import reading


def test_explicit_request_and_public_city_only():
    assert reading.wants_reading('推荐一些相关游记')
    assert not reading.wants_reading('我要去两天')
    assert reading.search_url('合成城')
    assert reading.search_url('当前位置：39.9,116.4') is None


def test_rss_filters_unrelated_and_unsafe_links():
    xml = '''<rss><channel>
      <item><title>合成城绿色旅行攻略</title><link>https://example.org/a</link></item>
      <item><title>合成城旅行攻略</title><link>javascript:alert(1)</link></item>
      <item><title>其他城市游记</title><link>https://example.org/b</link></item>
      <item><title>合成城绿色旅行攻略</title><link>https://example.org/a</link></item>
    </channel></rss>'''.encode()
    assert reading.parse_rss(xml, '合成城') == [
        {'title': '合成城绿色旅行攻略', 'url': 'https://example.org/a', 'source': 'example.org'}]
    assert reading.parse_rss(b'<bad', '合成城') == []
