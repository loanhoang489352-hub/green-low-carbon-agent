"""Deliver the versioned, public UI in one response, without embedding any account data."""
from functools import lru_cache
import gzip
import hashlib
from pathlib import Path
import re


# Only the static application's literal, versioned script/stylesheet tags qualify.
# The reference is read from index.html, never the URL or request parameters.
_ASSET = re.compile(
    r'^\s*?(?:<script src="/(?P<js>[a-z0-9-]+\.js)\?v=(?P<jv>[0-9.]+)"></script>'
    r'|<link rel="stylesheet" href="/(?P<css>[a-z0-9-]+\.css)\?v=(?P<cv>[0-9.]+)">)[ \t]*$',
    re.MULTILINE,
)


@lru_cache(maxsize=2)
def _render(index, version):
    root = index.parent
    def inline(match):
        name = match['js'] or match['css']
        filename = root / name
        if filename.is_symlink() or not filename.is_file():
            return match.group()
        tag = 'script' if match['js'] else 'style'
        source = filename.read_text(encoding='utf-8')
        # HTML parsing detects end tags even in JavaScript comments and strings.
        source = re.sub(r'</(?=' + tag + r'\b)', lambda _: '<\\/', source, flags=re.I)
        asset = name + '?v=' + (match['jv'] or match['cv'])
        return f'<{tag} data-asset="/{asset}">\n{source}\n</{tag}>'

    html = _ASSET.sub(inline, index.read_text(encoding='utf-8')).encode('utf-8')
    return html, gzip.compress(html, compresslevel=6, mtime=0), hashlib.sha256(html).hexdigest()


def _gzip_accepted(header):
    for token in header.lower().split(','):
        name, *params = token.strip().split(';')
        if name.strip() != 'gzip':
            continue
        for param in params:
            key, _, value = param.partition('=')
            if key.strip() == 'q':
                try:
                    return 0 < float(value) <= 1
                except ValueError:
                    return False
        return True
    return False


def serve_index(handler, index: Path):
    # Published directories are immutable. In development changes to the template
    # (including version bumps) or to a local module must invalidate the cache.
    root = index.parent
    version = (index.stat().st_mtime_ns, tuple(sorted(
        (p.name, p.stat().st_mtime_ns) for p in root.iterdir() if p.suffix in ('.js', '.css')
    )))
    plain, compressed, digest = _render(index, version)
    headers = getattr(handler, 'headers', {}) or {}
    use_gzip = _gzip_accepted(headers.get('Accept-Encoding', ''))
    etag = f'W/"{digest}"'
    cached = etag in [item.strip() for item in headers.get('If-None-Match', '').split(',')]
    handler.send_response(304 if cached else 200)
    handler.send_header('Vary', 'Accept-Encoding')
    handler.send_header('ETag', etag)
    handler.send_header('Cache-Control', 'private, no-cache')
    if cached:
        handler.end_headers()
        return
    body = compressed if use_gzip else plain
    handler.send_header('Content-Type', 'text/html; charset=utf-8')
    handler.send_header('Content-Length', str(len(body)))
    if use_gzip:
        handler.send_header('Content-Encoding', 'gzip')
    handler.end_headers()
    handler.wfile.write(body)
