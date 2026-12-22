"""Resolve KunetskaLeaderboard HUD assets split across JS modules and SCSS partials.

`app.vue` stays the single SFC entry: `<template>`, `<script setup>` with relative
ESM imports under `hud/`, and `<style scoped lang="scss">` importing partials
under `styles/`. Static tests read the combined script/style/whole bundle through
these helpers, and node syntax checks run per real module file.
"""
import re
import shutil
import subprocess
import tempfile
from collections import namedtuple
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HUD_DIR = (ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'ui' / 'modules'
           / 'apps' / 'KunetskaLeaderboard')
APP_VUE = HUD_DIR / 'app.vue'

_SCRIPT_RE = re.compile(r'<script setup>([\s\S]*?)</script>')
_STYLE_RE = re.compile(
    r'<style\s+scoped\s+lang="scss">([\s\S]*?)</style>')
_JS_IMPORT_RE = re.compile(
    r"""^\s*import\s+(?:[^'"]*?\s+from\s+)?['"]([^'"]+)['"]""", re.M)
_SCSS_IMPORT_RE = re.compile(
    r"""^\s*@(?:import|use|forward)\s+(?:url\()?['"]([^'"]+)['"]""", re.M)

HudAssets = namedtuple('HudAssets', (
    'app_vue', 'template', 'script', 'style', 'vue',
    'script_sources', 'modules', 'style_files',
))


def read(path):
    return Path(path).read_text(encoding='utf-8')


def _resolve_relative(spec, base_dir):
    if not spec.startswith('./') and not spec.startswith('../'):
        return None
    target = (base_dir / spec).resolve()
    if target.is_file():
        return target
    if not target.suffix:
        for suffix in ('.js', '.mjs', '.scss', '.css'):
            candidate = target.with_suffix(suffix)
            if candidate.is_file():
                return candidate
    raise FileNotFoundError(f'missing relative import {spec!r} from {base_dir}')


def _collect_js_imports(source, base_dir, seen):
    for spec in _JS_IMPORT_RE.findall(source):
        target = _resolve_relative(spec, base_dir)
        if target is None or target in seen:
            continue
        seen.add(target)
        yield target
        yield from _collect_js_imports(read(target), target.parent, seen)


def _collect_style_imports(source, base_dir, seen):
    for spec in _SCSS_IMPORT_RE.findall(source):
        target = _resolve_relative(spec, base_dir)
        if target is None or target in seen:
            continue
        seen.add(target)
        yield target
        yield from _collect_style_imports(read(target), target.parent, seen)


def _split_sfc(app_vue):
    script_match = _SCRIPT_RE.search(app_vue)
    style_match = _STYLE_RE.search(app_vue)
    if not script_match or not style_match:
        raise ValueError(f'{APP_VUE} needs one script setup and one scoped scss style')
    template_start = app_vue.index('<template>') + len('<template>')
    template_end = app_vue.rindex('</template>', 0, script_match.start())
    template = app_vue[template_start:template_end].strip('\n')
    return template, script_match.group(1), style_match.group(1)


def hud_assets(app_vue=None):
    app_vue = read(APP_VUE) if app_vue is None else app_vue
    template, app_script, style_block = _split_sfc(app_vue)
    seen_js = set()
    modules = list(_collect_js_imports(app_script, HUD_DIR, seen_js))
    module_sources = [(str(path.relative_to(HUD_DIR)).replace('\\', '/'),
                       read(path)) for path in modules]
    script_sources = [('app.vue:<script setup>', app_script)] + module_sources
    script = '\n\n'.join(source for _, source in module_sources + [
        ('app.vue:<script setup>', app_script)])

    seen_style = set()
    style_files = list(_collect_style_imports(style_block, HUD_DIR, seen_style))
    style = ''.join(read(path) for path in style_files)

    vue = '\n'.join([app_vue] + [source for _, source in module_sources] +
                    [style])
    return HudAssets(
        app_vue=app_vue,
        template=template,
        script=script,
        style=style,
        vue=vue,
        script_sources=script_sources,
        modules=tuple(modules),
        style_files=tuple(style_files),
    )


def check_node_syntax(testcase, sources=None):
    """Run `node --check` on each JS module separately (ESM requires .mjs)."""
    node = shutil.which('node')
    if not node:
        testcase.skipTest('node is required')
    if sources is None:
        sources = hud_assets().script_sources
    with tempfile.TemporaryDirectory(prefix='ke-hud-node-') as tmp:
        for index, (name, source) in enumerate(sources):
            stem = re.sub(r'[^A-Za-z0-9_.-]+', '-', name).strip('-') or 'module'
            path = Path(tmp) / f'{index}-{stem}.mjs'
            path.write_text(source, encoding='utf-8')
            result = subprocess.run([node, '--check', str(path)],
                                    capture_output=True, text=True)
            testcase.assertEqual(
                0, result.returncode,
                f'{name} failed node --check: {result.stderr}{result.stdout}')
