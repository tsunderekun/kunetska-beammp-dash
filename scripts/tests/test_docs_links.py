"""Check that relative markdown links in the docs point at existing files.

The test is deliberately offline and file-only: it never follows URLs and it
does not validate anchors. Links may point at a file or a directory.
"""
import os
import re
import unittest
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[2]

LINK_RE = re.compile(r'!?\[[^\]]*\]\(([^)]*)\)')
FENCE_RE = re.compile(r'^\s{0,3}(```|~~~)')
INLINE_CODE_RE = re.compile(r'`[^`]*`')
EXTERNAL_PREFIXES = ('http://', 'https://', 'mailto:', 'tel:', 'ftp:', 'data:', '//')


def doc_files():
    """Return README files at the repo root and every markdown file in docs/."""
    files = sorted(ROOT.glob('README*.md'))
    files.extend(sorted((ROOT / 'docs').rglob('*.md')))
    return files


def link_targets(text):
    """Yield ``(line_number, raw_target)`` for markdown links outside code."""
    in_fence = False
    for number, line in enumerate(text.splitlines(), start=1):
        if FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        for match in LINK_RE.finditer(INLINE_CODE_RE.sub('', line)):
            yield number, match.group(1).strip()


def local_path(source, raw):
    """Map a relative markdown target to a path, or return None if skipped."""
    target = raw.strip()
    if not target:
        return None
    if target.startswith('<') and target.endswith('>') and len(target) >= 2:
        target = target[1:-1].strip()
    else:
        target = target.split()[0]
    if not target:
        return None
    if target.startswith(('#', '/')):
        return None
    if target.lower().startswith(EXTERNAL_PREFIXES):
        return None
    target = target.split('#', 1)[0].split('?', 1)[0]
    if not target:
        return None
    return source.parent / unquote(target)


def exists_exact(path, cache):
    """Check existence with case-sensitive path components on every platform."""
    try:
        relative = path.resolve().relative_to(ROOT.resolve())
    except ValueError:
        return path.exists()
    current = ROOT
    for part in relative.parts:
        if current not in cache:
            try:
                cache[current] = set(os.listdir(current))
            except OSError:
                return False
        if part not in cache[current]:
            return False
        current = current / part
    return True


class DocsLinkTests(unittest.TestCase):
    def test_relative_markdown_links_exist(self):
        failures = []
        checked = 0
        cache = {}
        for source in doc_files():
            text = source.read_text(encoding='utf-8')
            for number, raw in link_targets(text):
                path = local_path(source, raw)
                if path is None:
                    continue
                checked += 1
                if not exists_exact(path, cache):
                    failures.append('%s:%d -> %s' % (
                        source.relative_to(ROOT).as_posix(), number, raw))

        # Guard against a silently broken parser on a nearly empty tree.
        self.assertGreater(checked, 50)
        self.assertEqual([], failures, 'Broken relative links:\n' + '\n'.join(failures))


if __name__ == '__main__':
    unittest.main()
