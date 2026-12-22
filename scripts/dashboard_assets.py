"""Resolve dashboard index.html external app CSS/JS for static tests.

The panel keeps a small inline bootstrap (Jinja role value) in index.html and
loads the rest from dashboard/static. Tests that used to inspect the old inline
<style>/<script> read the real files through these helpers instead.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DASHBOARD = ROOT / 'dashboard'
STATIC = DASHBOARD / 'static'
INDEX_HTML = DASHBOARD / 'templates' / 'index.html'

_FILENAME_RE = re.compile(r"filename\s*=\s*['\"]([^'\"]+)['\"]")
_HREF_RE = re.compile(r'href\s*=\s*["\']([^"\']+)["\']', re.I)
_SRC_RE = re.compile(r'src\s*=\s*["\']([^"\']+)["\']', re.I)
_LINK_RE = re.compile(r'<link\b[^>]*>', re.I)
_SCRIPT_TAG_RE = re.compile(r'<script\b[^>]*>.*?</script>', re.I | re.S)
_INLINE_SCRIPT_RE = re.compile(r'<script>([\s\S]*?)</script>')
_STYLE_RE = re.compile(r'<style>([\s\S]*?)</style>')


def read(path):
    return Path(path).read_text(encoding='utf-8')


def read_asset(name):
    path = STATIC / name
    if not path.is_file():
        raise FileNotFoundError(path)
    return path.read_text(encoding='utf-8')


def _static_name(tag, attr_re):
    match = _FILENAME_RE.search(tag)
    if match:
        return match.group(1)
    match = attr_re.search(tag)
    if not match:
        return None
    value = match.group(1)
    if '/static/' in value:
        value = value.split('/static/', 1)[1]
    elif value.startswith('static/'):
        value = value[len('static/'):]
    value = value.split('?', 1)[0].lstrip('/')
    return value or None


def linked_style_files(html=None):
    html = read(INDEX_HTML) if html is None else html
    files = []
    for tag in _LINK_RE.findall(html):
        if 'stylesheet' not in tag.lower():
            continue
        name = _static_name(tag, _HREF_RE)
        if name and name.startswith('css/'):
            files.append(name)
    return files


def script_files(html=None):
    html = read(INDEX_HTML) if html is None else html
    files = []
    for tag in _SCRIPT_TAG_RE.findall(html):
        name = _static_name(tag, _SRC_RE)
        if name and name.startswith('js/'):
            files.append(name)
    return files


def app_style_files(html=None):
    return [name for name in linked_style_files(html) if name.startswith('css/app')]


def app_script_files(html=None):
    return [name for name in script_files(html) if name.startswith('js/app-')]


def bootstrap_scripts(html=None):
    html = read(INDEX_HTML) if html is None else html
    return _INLINE_SCRIPT_RE.findall(html)


def bootstrap_script(html=None):
    return '\n'.join(bootstrap_scripts(html))


def inline_script(html=None):
    """Return the bootstrap plus every app-*.js file in index load order."""
    html = read(INDEX_HTML) if html is None else html
    parts = bootstrap_scripts(html)
    for name in app_script_files(html):
        parts.append(read_asset(name))
    return '\n'.join(parts)


def inline_style(html=None):
    """Return the app stylesheet, or the inline style of a small template."""
    html = read(INDEX_HTML) if html is None else html
    files = app_style_files(html)
    if files:
        return '\n'.join(read_asset(name) for name in files)
    match = _STYLE_RE.search(html)
    return match.group(1) if match else ''


def bundle_index(html=None):
    """Inline app.css and app-*.js so legacy whole-document checks stay valid."""
    html = read(INDEX_HTML) if html is None else html
    styles = app_style_files(html)
    scripts = app_script_files(html)
    if styles:
        css = '\n'.join(read_asset(name) for name in styles)
        for name in styles:
            pattern = re.compile(
                r'<link\b[^>]*filename\s*=\s*[\'"]' + re.escape(name) + r'[\'"][^>]*>',
                re.I)
            html = pattern.sub(lambda m: '<style>\n' + css + '\n</style>', html, count=1)
    if scripts:
        js = '\n'.join(read_asset(name) for name in scripts)
        for name in scripts:
            pattern = re.compile(
                r'[ \t]*<script\b[^>]*filename\s*=\s*[\'"]' + re.escape(name)
                + r'[\'"][^>]*>\s*</script>[ \t]*\r?\n?',
                re.I | re.S)
            html = pattern.sub('', html, count=1)

        def merge(match):
            body = match.group(1).rstrip()
            return '<script>\n' + body + '\n' + js + '\n</script>'

        html = _INLINE_SCRIPT_RE.sub(merge, html, count=1)
    return html
