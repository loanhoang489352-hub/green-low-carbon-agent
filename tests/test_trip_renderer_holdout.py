"""Independent renderer fixtures for the package review."""
import json
from pathlib import Path
import subprocess


def render(**fields):
    script = """const api=require('./skills/low-carbon-travel/assets/report.js');
    const data=JSON.parse(require('fs').readFileSync(0,'utf8'));
    process.stdout.write(api.build(data).html);"""
    data = dict(request_kind='itinerary',itinerary={'days':[{'day':1,'places':[],'legs':[]}],**fields})
    return subprocess.run(['node','-e',script],input=json.dumps(data),text=True,encoding='utf8',
                          capture_output=True,check=True,cwd=Path(__file__).resolve().parents[1]).stdout


def test_style_inert_markup():
    html=render(style_name='<b>风格</b>',strategies=[dict(title='择优',description='核对',
                  steps=['</details><script>bad()</script>'])])
    assert '&lt;b&gt;风格' in html and '&lt;script&gt;' in html and '<script>' not in html


def test_no_room_price_claim():
    html=render(nightly_limit=533,nightly_quote='PRIVATE_QUOTE')
    assert '533 元' in html and '实际报价待核实' in html and 'PRIVATE_QUOTE' not in html


def test_separate_transfer_gap():
    html=render(transfers=[dict(title='第二晚独立接驳',description='该站待查')])
    assert '第二晚独立接驳' in html and '该站待查' in html and '不叠加' in html
    assert '按已选站点比较交通组合' not in html

