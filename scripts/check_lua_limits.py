#!/usr/bin/env python3
"""Check Lua local/upvalue limits with luaparser and optionally LuaJIT.

The upvalue count is intentionally an estimate, not a byte-for-byte model of
LuaJIT's compiler. It counts unique identifiers referenced by a function that
are not parameters or locals declared anywhere in that function. This
function-wide local set can undercount when the same name is declared in a
narrow nested block, and unresolved non-global names are counted even if they
would fail at runtime. Known Lua/BeamNG/BeamMP globals are excluded. Field names
after ``.`` and method names after ``:`` are not variable references.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable


DEFAULT_FILES = (
    "plugins/client/KunetskaEvents/lua/ge/extensions/kunetskaEvents.lua",
    "plugins/server/KunetskaEvents/main.lua",
    "plugins/client/KunetskaEvents/scripts/KunetskaEvents/modScript.lua",
)

KNOWN_GLOBALS = frozenset(
    """
    _G _VERSION assert collectgarbage dofile error getfenv getmetatable ipairs
    load loadfile loadstring module next pairs pcall print rawequal rawget rawset
    select setfenv setmetatable tonumber tostring type unpack xpcall
    coroutine debug io math os package string table
    bit bit32 ffi jit
    be vec3 extensions core_environment guihooks TriggerServerEvent MP
    ColorF Engine FS jsonReadFile jsonWriteFile scenetree ui_message ui_toast
    map core_groundMarkers v powertrain fire
    """.split()
)


class CheckerError(Exception):
    """An unavailable tool, invalid input, or parser/compiler error."""


@dataclass
class FunctionLimit:
    name: str
    line: int
    upvalues: int


def _load_parser() -> tuple[Any, Any]:
    try:
        from luaparser import ast
        import luaparser.astnodes as nodes
    except ImportError as exc:
        raise CheckerError(
            "required tool 'luaparser' is missing; install it with: python -m pip install luaparser"
        ) from exc
    return ast, nodes


def _node_children(node: Any, nodes: Any) -> Iterable[Any]:
    """Yield AST children while ignoring parser metadata and comments."""
    for key, value in vars(node).items():
        if key.startswith("_") or key in {"comments", "wrapped"}:
            continue
        if isinstance(value, nodes.Node):
            yield value
        elif isinstance(value, (list, tuple)):
            for item in value:
                if isinstance(item, nodes.Node):
                    yield item


def _walk(node: Any, nodes: Any) -> Iterable[Any]:
    yield node
    for child in _node_children(node, nodes):
        yield from _walk(child, nodes)


def _name_id(node: Any, nodes: Any) -> str | None:
    return node.id if isinstance(node, nodes.Name) else None


def _line(node: Any) -> int:
    token = getattr(node, "_first_token", None)
    return int(getattr(token, "line", 1) or 1)


def _function_kind(node: Any) -> str | None:
    name = type(node).__name__
    if name in {"Function", "LocalFunction", "Method", "AnonymousFunction"}:
        return name
    return None


def _function_label(node: Any, nodes: Any) -> str:
    kind = _function_kind(node)
    if kind == "LocalFunction":
        return _name_id(node.name, nodes) or "<local function>"
    if kind == "Function":
        return _target_label(node.name, nodes) or f"<function@{_line(node)}>"
    if kind == "Method":
        source = _target_label(node.source, nodes) or "<table>"
        method = _name_id(node.name, nodes) or "<method>"
        return f"{source}:{method}"
    return f"<anonymous@{_line(node)}>"


def _target_label(node: Any, nodes: Any) -> str | None:
    if isinstance(node, nodes.Name):
        return node.id
    if isinstance(node, nodes.Index):
        base = _target_label(node.value, nodes)
        notation = str(getattr(node, "notation", ""))
        if "DOT" in notation:
            field = _name_id(node.idx, nodes)
            return f"{base}.{field}" if base and field else base
    return None


def _is_function(node: Any) -> bool:
    return _function_kind(node) is not None


def _block_references(block: Any, nodes: Any) -> set[str]:
    """Get names in this function body, excluding nested function bodies."""
    references: set[str] = set()

    def visit(node: Any, *, root: bool = False) -> None:
        if not root and _is_function(node):
            # A nested function body is checked separately. Its declaration
            # target still belongs to this enclosing scope.
            if type(node).__name__ == "Function":
                visit(node.name)
            elif type(node).__name__ == "Method":
                visit(node.source)
            return
        if isinstance(node, nodes.Name):
            references.add(node.id)
            return
        if isinstance(node, nodes.Index):
            visit(node.value)
            notation = str(getattr(node, "notation", ""))
            if "DOT" not in notation:
                visit(node.idx)
            return
        if isinstance(node, nodes.Invoke):
            visit(node.source)
            # Invoke.func is the method name, not a variable.
            return
        if type(node).__name__ == "Field":
            # ``{ field = value }`` uses field as a literal key, while
            # ``{ [key] = value }`` evaluates key as an expression.
            if getattr(node, "between_brackets", False):
                visit(node.key)
            visit(node.value)
            return
        for child in _node_children(node, nodes):
            visit(child)

    visit(block, root=True)
    return references


def _function_locals(function: Any, nodes: Any) -> set[str]:
    locals_: set[str] = set()
    for arg in getattr(function, "args", ()):
        arg_name = _name_id(arg, nodes)
        if arg_name:
            locals_.add(arg_name)
    if type(function).__name__ == "Method":
        locals_.add("self")

    body = getattr(function, "body", None)
    if body is None:
        return locals_

    def visit(node: Any, *, root: bool = False) -> None:
        if not root and _is_function(node):
            # A closure's locals belong only to that closure.
            return
        kind = type(node).__name__
        if kind == "LocalAssign":
            for target in getattr(node, "targets", ()):
                name = _name_id(target, nodes)
                if name:
                    locals_.add(name)
        elif kind == "LocalFunction":
            name = _name_id(getattr(node, "name", None), nodes)
            if name:
                locals_.add(name)
        elif kind == "Forin":
            for target in getattr(node, "targets", ()):
                name = _name_id(target, nodes)
                if name:
                    locals_.add(name)
        elif kind == "Fornum":
            name = _name_id(getattr(node, "target", None), nodes)
            if name:
                locals_.add(name)
        for child in _node_children(node, nodes):
            visit(child)

    visit(body, root=True)
    return locals_


def _all_functions(chunk: Any, nodes: Any) -> list[Any]:
    return [node for node in _walk(chunk, nodes) if _is_function(node)]


def _top_level_local_count(chunk: Any, nodes: Any) -> int:
    block = getattr(chunk, "body", None)
    if block is None:
        raise CheckerError("parser returned a chunk without a body")
    count = 0
    for statement in getattr(block, "body", ()):
        kind = type(statement).__name__
        if kind == "LocalAssign":
            count += len(getattr(statement, "targets", ()))
        elif kind == "LocalFunction":
            count += 1
    return count


def analyze_source(source: str, path: str = "<source>") -> tuple[int, FunctionLimit | None]:
    ast, nodes = _load_parser()
    try:
        chunk = ast.parse(source)
    except Exception as exc:  # parser errors may be generated by ANTLR classes
        raise CheckerError(f"{path}: Lua parse error: {exc}") from exc

    top_level_locals = _top_level_local_count(chunk, nodes)
    limits: list[FunctionLimit] = []
    for function in _all_functions(chunk, nodes):
        body = getattr(function, "body", None)
        if body is None:
            continue
        free = _block_references(body, nodes) - _function_locals(function, nodes) - KNOWN_GLOBALS
        limits.append(FunctionLimit(_function_label(function, nodes), _line(function), len(free)))
    maximum = max(limits, key=lambda item: item.upvalues, default=None)
    return top_level_locals, maximum


def _compile_luajit(path: Path, source: str) -> str:
    try:
        import lupa.luajit21 as luajit
    except ImportError as exc:
        raise CheckerError(
            "required tool 'lupa.luajit21' is missing; install it with: python -m pip install lupa"
        ) from exc
    try:
        runtime = luajit.LuaRuntime()
        runtime.compile(source, name=str(path))
    except Exception as exc:
        raise CheckerError(f"{path}: LuaJIT compile error: {exc}") from exc
    return "passed"


def _result_for_file(path: Path, locals_limit: int, upvalues_limit: int,
                     warn_upvalues: int, no_compile: bool) -> dict[str, Any]:
    try:
        source = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise CheckerError(f"{path}: cannot read file: {exc}") from exc

    top_level_locals, maximum = analyze_source(source, str(path))
    # The client targets use LuaJIT 5.1; do not try to compile the BeamMP 5.3
    # server plugin with LuaJIT.
    compile_status = "skipped"
    if not no_compile and "plugins/client/" in path.as_posix():
        compile_status = _compile_luajit(path, source)

    warnings: list[str] = []
    failures: list[str] = []
    if top_level_locals > locals_limit:
        failures.append(f"top-level locals {top_level_locals} exceed limit {locals_limit}")
    if maximum:
        if maximum.upvalues >= warn_upvalues:
            warnings.append(
                f"{maximum.upvalues} estimated upvalues in {maximum.name} (line {maximum.line})"
            )
        # LuaJIT's function limit is 60 upvalues, so reaching 60 is unsafe.
        if maximum.upvalues >= upvalues_limit:
            failures.append(
                f"{maximum.upvalues} estimated upvalues in {maximum.name} (line {maximum.line}); "
                f"limit is {upvalues_limit}"
            )

    return {
        "path": str(path),
        "top_level_locals": top_level_locals,
        "max_estimated_upvalues": (
            {"count": maximum.upvalues, "function": maximum.name, "line": maximum.line}
            if maximum else {"count": 0, "function": None, "line": None}
        ),
        "compile_status": compile_status,
        "warnings": warnings,
        "failures": failures,
    }


def _format_result(result: dict[str, Any]) -> str:
    maximum = result["max_estimated_upvalues"]
    label = maximum["function"] or "<none>"
    line = f" line {maximum['line']}" if maximum["line"] is not None else ""
    status = "FAIL" if result["failures"] else "PASS"
    lines = [
        f"{status} {result['path']}: top-level locals={result['top_level_locals']}; "
        f"max estimated upvalues={maximum['count']} ({label}{line}); "
        f"LuaJIT compile={result['compile_status']}"
    ]
    lines.extend(f"  warning: {warning}" for warning in result["warnings"])
    lines.extend(f"  error: {failure}" for failure in result["failures"])
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="*", help="Lua files; defaults to the three project targets")
    parser.add_argument("--locals", type=int, default=200, dest="locals_limit",
                        help="maximum top-level local names (default: 200)")
    parser.add_argument("--upvalues", type=int, default=60, dest="upvalues_limit",
                        help="hard estimated upvalue limit; reaching it fails (default: 60)")
    parser.add_argument("--warn-upvalues", type=int, default=50,
                        help="warn at this estimated upvalue count (default: 50)")
    parser.add_argument("--no-compile", action="store_true",
                        help="skip LuaJIT compile smoke tests")
    parser.add_argument("--json", action="store_true", help="emit JSON output")
    args = parser.parse_args(argv)

    repo_root = Path(__file__).resolve().parent.parent
    paths = [Path(path) for path in args.paths] if args.paths else [repo_root / item for item in DEFAULT_FILES]
    results: list[dict[str, Any]] = []
    errors: list[str] = []
    for path in paths:
        try:
            results.append(_result_for_file(path, args.locals_limit, args.upvalues_limit,
                                            args.warn_upvalues, args.no_compile))
        except CheckerError as exc:
            errors.append(str(exc))

    if args.json:
        print(json.dumps({"results": results, "errors": errors}, ensure_ascii=False, indent=2))
    else:
        for result in results:
            print(_format_result(result))
        for error in errors:
            print(f"ERROR {error}", file=sys.stderr)

    if errors:
        return 2
    return 1 if any(result["failures"] for result in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
