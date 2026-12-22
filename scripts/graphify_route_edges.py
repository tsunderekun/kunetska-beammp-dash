"""Draw calls edges between the dashboard JS and Flask handlers.

graphify's extractors cannot see an HTTP call: the browser side passes a URL
string (``api('/api/logs?lines=150')``) and the server side registers the path
in a decorator (``@app.route('/api/logs')``). Without these edges the whole
panel UI hangs off the graph as weakly connected islands.

This post-pass reads ``graphify-out/graph.json``, matches URL literals in
``dashboard/templates/index.html``, ``dashboard/static/js/app-*.js`` and
``dashboard/static/js/p0.js`` against the routes parsed from ``dashboard/app.py``,
the API domain modules (``panel_api.py``, ``server_control.py``, ``mods_api.py``,
``events_api.py``, ``track_api.py``, ``map_vote.py``) and every ``p0_*.py``
domain module (``@app.route`` and ``@app.get/post/put/patch/delete``) and adds
one ``calls`` edge per (JS function, Flask handler) pair, then rebuilds
communities, the report and the HTML view.

Run it after a graphify build (or after ``graphify --update``, which may drop
these edges when it re-extracts a changed file):

    python scripts/graphify_route_edges.py
    python scripts/graphify_route_edges.py --dry-run

It also adds a few explicit links for nodes that the extractors leave
isolated: requirement entries point at their imported package (or app.py for
the vendored tomli), and isolated semantic notes in a document point back to
the best-connected node of the same document.
"""

import argparse
import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GRAPH_PATH = ROOT / 'graphify-out' / 'graph.json'
ROUTE_FILES = (
    ROOT / 'dashboard' / 'app.py',
    ROOT / 'dashboard' / 'panel_api.py',
    ROOT / 'dashboard' / 'server_control.py',
    ROOT / 'dashboard' / 'mods_api.py',
    ROOT / 'dashboard' / 'events_api.py',
    ROOT / 'dashboard' / 'track_api.py',
    ROOT / 'dashboard' / 'map_vote.py',
) + tuple(sorted((ROOT / 'dashboard').glob('p0_*.py')))
JS_FILES = (
    'dashboard/templates/index.html',
    'dashboard/static/js/p0.js',
) + tuple(
    'dashboard/static/js/%s' % path.name
    for path in sorted((ROOT / 'dashboard' / 'static' / 'js').glob('app-*.js'))
)

ROUTE_RE = re.compile(
    r"@(?:[\w.]+\.)?app\.(?:route|get|post|put|patch|delete)\(\s*['\"]([^'\"]+)['\"]")
DEF_RE = re.compile(r'^\s*def\s+(\w+)\s*\(')
URL_RE = re.compile(r"""['"`](/api/[^'"`\s]*?)['"`]""")
FUNCTION_PATTERNS = (
    re.compile(r'(?:async\s+)?function\s+(\w+)\s*\('),
    re.compile(r'(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s*)?(?:function\s*)?\('),
    re.compile(r'(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s*)?\w+\s*=>'),
)


def parse_routes(app_path):
    """Return [(path, handler_name)] for every HTTP route decorator in one module.

    Matches @app.route plus @app.get/post/put/patch/delete.
    """
    lines = app_path.read_text(encoding='utf-8').splitlines()
    routes, pending = [], []
    for line in lines:
        match = ROUTE_RE.search(line)
        if match:
            pending.append(match.group(1))
            continue
        definition = DEF_RE.match(line)
        if definition and pending:
            for path in pending:
                routes.append((path, definition.group(1)))
            pending = []
        elif pending and line.strip() and not line.strip().startswith('@'):
            pending = []
    return routes


def parse_all_routes():
    """Return [(path, handler_name, source_file_relative)] for all route modules."""
    routes = []
    for path in ROUTE_FILES:
        if not path.exists():
            continue
        rel = path.relative_to(ROOT).as_posix()
        for rule, handler in parse_routes(path):
            routes.append((rule, handler, rel))
    return routes


def find_handler_node(by_file, rel_file, handler):
    for node in by_file.get(rel_file, []):
        label = str(node.get('label') or '').strip()
        if label == handler or label.startswith(handler + '('):
            return node
    stem = Path(rel_file).stem
    legacy = 'dashboard_app_' + handler.lower()
    guessed = 'dashboard_%s_%s' % (stem, handler.lower())
    for candidate in (guessed, legacy):
        for nodes in by_file.values():
            for node in nodes:
                if node.get('id') == candidate:
                    return node
    return None


def route_pattern(path):
    parts = []
    for part in path.split('/'):
        if part.startswith('<') and part.endswith('>'):
            parts.append('[^/]+')
        else:
            parts.append(re.escape(part))
    return '^' + '/'.join(parts) + '/?$'


def compile_routes(routes):
    compiled = []
    for item in routes:
        path, handler, rel_file = item
        compiled.append((re.compile(route_pattern(path)), handler, rel_file))
    return compiled


def match_route(compiled, url):
    url = url.split('?')[0]
    if url.endswith('/') and len(url) > 1:
        url = url[:-1]
    hits = [(handler, rel_file) for regex, handler, rel_file in compiled if regex.match(url)]
    if len(hits) == 1:
        return hits[0]
    return None


def nodes_by_file(graph):
    index = {}
    for node in graph['nodes']:
        index.setdefault(node.get('source_file') or '', []).append(node)
    return index


def line_of(node):
    return int(re.sub(r'\D', '', str(node.get('source_location') or '')) or 0)


def find_js_node(by_file, file, name, line):
    for node in by_file.get(file, []):
        label = str(node.get('label') or '')
        if label == name or label.startswith(name + '(') or label.startswith(name + ' '):
            if abs(line_of(node) - line) <= 300:
                return node
    return None


def nearest_node(by_file, file, line):
    best, best_gap = None, 10 ** 9
    for node in by_file.get(file, []):
        num = line_of(node)
        if num and num <= line and line - num < best_gap:
            best, best_gap = node, line - num
    return best if best_gap <= 220 else None


def enclosing_function(lines, idx):
    for back in range(idx - 1, max(-1, idx - 400), -1):
        for pattern in FUNCTION_PATTERNS:
            match = pattern.search(lines[back])
            if match:
                return match.group(1)
    return None


def collect_edges(graph, routes, dry_run=False):
    compiled = compile_routes(routes)
    by_file = nodes_by_file(graph)
    known_nodes = {node['id'] for node in graph['nodes']}
    existing = {(e.get('source'), e.get('target'), e.get('relation')) for e in graph['links']}
    edges = []
    for file in JS_FILES:
        full = ROOT / file
        if not full.exists():
            continue
        lines = full.read_text(encoding='utf-8', errors='replace').splitlines()
        for idx, line in enumerate(lines, 1):
            if 'api/' not in line:
                continue
            stripped = line.strip()
            if stripped.startswith('//') or stripped.startswith('href=') or '<a href="/api' in line:
                continue
            for match in URL_RE.finditer(line):
                url = match.group(1).split('${')[0]
                match = match_route(compiled, url)
                if not match:
                    continue
                handler, rel_file = match
                handler_node = find_handler_node(by_file, rel_file, handler)
                if not handler_node:
                    continue
                handler_id = handler_node['id']
                function = enclosing_function(lines, idx)
                js_node = find_js_node(by_file, file, function, idx) if function else None
                if not js_node:
                    js_node = nearest_node(by_file, file, idx)
                if not js_node:
                    continue
                key = (js_node['id'], handler_id, 'calls')
                if key in existing:
                    continue
                existing.add(key)
                edge = {
                    'source': js_node['id'],
                    'target': handler_id,
                    'relation': 'calls',
                    '_origin': 'route_match',
                    'confidence': 'EXTRACTED',
                    'confidence_score': 1.0,
                    'source_file': file,
                    'source_location': 'L%d' % idx,
                    'context': 'http ' + url,
                }
                edges.append(edge)
                if dry_run:
                    print('  %s -> %s (%s)' % (js_node['id'], handler_id, url))
    return edges


def collect_manual_edges(graph):
    """Link requirement entries and isolated doc notes to relevant nodes."""
    by_id = {node['id']: node for node in graph['nodes']}
    degree = Counter()
    for edge in graph['links']:
        degree[edge.get('source')] += 1
        degree[edge.get('target')] += 1
    existing = {(e.get('source'), e.get('target'), e.get('relation')) for e in graph['links']}
    edges = []

    def add(source, target, relation, reason):
        if source == target or source not in by_id or target not in by_id:
            return
        key = (source, target, relation)
        if key in existing:
            return
        existing.add(key)
        node = by_id[source]
        edges.append({
            'source': source,
            'target': target,
            'relation': relation,
            '_origin': 'manual_link',
            'confidence': 'EXTRACTED',
            'confidence_score': 1.0,
            'source_file': node.get('source_file') or '',
            'source_location': '',
            'context': reason,
        })

    external_by_label = {
        str(node.get('label') or '').lower(): node['id']
        for node in graph['nodes']
        if node.get('external')
    }
    for node in graph['nodes']:
        if degree[node['id']] or node.get('source_file') != 'dashboard/requirements.txt':
            continue
        label = str(node.get('label') or '').lower()
        target = external_by_label.get(label)
        if not target and label == 'tomli':
            target = 'dashboard_app' if 'dashboard_app' in by_id else None
        if target:
            add(node['id'], target, 'references',
                'requirement dependency from dashboard/requirements.txt')

    preferred_doc_hubs = {
        'AGENTS.md': 'agents_project_overview',
        'docs/README.md': 'docs_readme_english_index',
    }
    for node in graph['nodes']:
        if degree[node['id']] or node.get('_origin') != 'semantic':
            continue
        source_file = node.get('source_file') or ''
        if not source_file.endswith('.md'):
            continue
        preferred = preferred_doc_hubs.get(source_file)
        peers = [
            other for other in graph['nodes']
            if other['id'] != node['id'] and other.get('source_file') == source_file
            and degree[other['id']] > 0
        ]
        hub = None
        if preferred and any(other['id'] == preferred for other in peers):
            hub = by_id[preferred]
        elif peers:
            hub = max(peers, key=lambda other: degree[other['id']])
        if hub:
            add(node['id'], hub['id'], 'references',
                'same-document hub: ' + source_file)

    return edges


def rebuild(graph, edges, use_graphify=True):
    """Add the edges to graph.json and re-cluster, re-label, re-report."""
    old_names = {node['id']: node.get('community_name') for node in graph['nodes']}
    links = list(graph['links']) + edges
    if not use_graphify:
        graph['links'] = links
        GRAPH_PATH.write_text(json.dumps(graph, ensure_ascii=False), encoding='utf-8')
        return None

    from graphify.analyze import god_nodes, suggest_questions, surprising_connections
    from graphify.build import build_from_json
    from graphify.cluster import cluster, score_all
    from graphify.detect import detect
    from graphify.export import to_json
    from graphify.paths import out_path
    from graphify.report import generate
    from graphify.watch import _read_build_excludes, _read_build_gitignore

    os.chdir(ROOT)
    root_path = (ROOT / 'graphify-out' / '.graphify_root')
    scan_root = root_path.read_text(encoding='utf-8-sig').strip() if root_path.exists() else str(ROOT)
    extraction = {
        'nodes': graph['nodes'],
        'edges': links,
        'hyperedges': graph.get('hyperedges') or [],
        'input_tokens': 0,
        'output_tokens': 0,
    }
    built = build_from_json(extraction, root=scan_root, directed=False)
    communities = cluster(built)
    cohesion = score_all(built, communities)
    labels = {}
    for cid, members in communities.items():
        names = Counter(old_names.get(member) for member in members if old_names.get(member))
        labels[cid] = names.most_common(1)[0][0] if names else ('Community %s' % cid)
    gods = god_nodes(built)
    surprises = surprising_connections(built, communities)
    questions = suggest_questions(built, communities, labels)
    detection = detect(Path(scan_root), extra_excludes=_read_build_excludes(out_path()),
                       gitignore=_read_build_gitignore(out_path()))
    tokens = {'input': 0, 'output': 0}
    report = generate(built, communities, cohesion, labels, gods, surprises, detection, tokens,
                      scan_root, suggested_questions=questions)
    (ROOT / 'graphify-out' / 'GRAPH_REPORT.md').write_text(report, encoding='utf-8')
    wrote = to_json(built, communities, str(GRAPH_PATH), community_labels=labels)
    (ROOT / 'graphify-out' / '.graphify_labels.json').write_text(
        json.dumps({str(k): v for k, v in labels.items()}, ensure_ascii=False), encoding='utf-8')
    return built, wrote, len(communities)


def export_html():
    try:
        subprocess.run(['graphify', 'export', 'html'], cwd=str(ROOT), check=True, timeout=300)
    except Exception as exc:  # graphify CLI may be missing: the graph is still rebuilt
        print('graph.html not regenerated:', exc)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--dry-run', action='store_true', help='print matched edges only')
    parser.add_argument('--no-rebuild', action='store_true', help='skip cluster/report/html rewrite')
    args = parser.parse_args()

    if not GRAPH_PATH.exists():
        print('graphify-out/graph.json not found: run graphify first')
        return 1
    graph = json.loads(GRAPH_PATH.read_text(encoding='utf-8'))
    routes = parse_all_routes()
    route_edges = collect_edges(graph, routes, dry_run=args.dry_run)
    manual_edges = collect_manual_edges(graph)
    edges = route_edges + manual_edges
    print('routes parsed: %d | new route edges: %d | manual links: %d' % (
        len(routes), len(route_edges), len(manual_edges)))
    if args.dry_run or not edges:
        return 0
    if args.no_rebuild:
        graph['links'] = list(graph['links']) + edges
        GRAPH_PATH.write_text(json.dumps(graph, ensure_ascii=False), encoding='utf-8')
        print('graph.json updated, communities not rebuilt')
        return 0
    built, wrote, communities = rebuild(graph, edges)
    print('graph written: %s | nodes %d edges %d communities %d' % (
        wrote, built.number_of_nodes(), built.number_of_edges(), communities))
    export_html()
    return 0


if __name__ == '__main__':
    sys.exit(main())
