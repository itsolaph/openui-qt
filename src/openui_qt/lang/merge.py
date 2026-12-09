"""Incremental edit-merge and unreachable statement GC for OpenUI Lang 1.0."""

from __future__ import annotations

from .ast_nodes import ASTNode, walk_ast
from .expressions import parse_expression
from .lexer import tokenize
from .parser import strip_fences
from .statements import split


def _parse_statements(src: str) -> list[tuple[str, ASTNode, str]]:
    out = []
    for stmt in split(tokenize(src)):
        ast = parse_expression(stmt.tokens)
        raw = src[stmt.start : stmt.end].rstrip()
        out.append((stmt.id, ast, raw))
    return out


def _collect_refs(node: ASTNode) -> set[str]:
    out: set[str] = set()

    def _visit(cur: ASTNode) -> None:
        if cur.get("k") in ("Ref", "RuntimeRef"):
            out.add(cur["n"])

    walk_ast(node, _visit)
    return out


def _gc_unreachable(
    order: list[str],
    merged: dict[str, str],
    asts: dict[str, ASTNode],
    root_id: str = "root",
) -> None:
    if root_id not in asts:
        return
    reachable: set[str] = {root_id}
    queue = [root_id]
    while queue:
        sid = queue.pop()
        ast = asts.get(sid)
        if ast is None:
            continue
        for ref in _collect_refs(ast):
            if ref not in reachable and ref in asts:
                reachable.add(ref)
                queue.append(ref)

    for sid in order:
        if sid.startswith("$"):
            reachable.add(sid)

    for i in range(len(order) - 1, -1, -1):
        sid = order[i]
        if sid not in reachable:
            merged.pop(sid, None)
            order.pop(i)


def merge_statements(existing: str, patch: str, root_id: str = "root") -> str:
    """Merge an existing OpenUI Lang program with a partial patch and GC unreachable statements."""
    existing_stmts = _parse_statements(existing)
    patch_stmts = _parse_statements(strip_fences(patch))

    if not existing_stmts:
        return "\n".join(raw for _, _, raw in patch_stmts)
    if not patch_stmts:
        return existing

    merged: dict[str, str] = {}
    asts: dict[str, ASTNode] = {}
    order: list[str] = []

    for sid, ast, raw in existing_stmts:
        if sid not in merged:
            order.append(sid)
        merged[sid] = raw
        asts[sid] = ast

    for sid, ast, raw in patch_stmts:
        if ast.get("k") == "Null":
            merged.pop(sid, None)
            asts.pop(sid, None)
            if sid in order:
                order.remove(sid)
            continue
        if sid not in merged:
            order.append(sid)
        merged[sid] = raw
        asts[sid] = ast

    _gc_unreachable(order, merged, asts, root_id)
    return "\n".join(merged[sid] for sid in order if sid in merged)
