"""Batch & streaming parser for OpenUI Lang 1.0."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .ast_nodes import ASTNode, is_ast_node, is_element_node, walk_ast
from .builtins import ACTION_DEF_NAMES, BUILTIN_CALLS, CallDef, ParamDef, is_builtin, is_reserved_call
from .expressions import parse_expression
from .lexer import tokenize
from .materialize import materialize_expr, materialize_value, with_statement, with_statement_id
from .schema_validation import (
    ComponentDef,
    MaterializeCtx,
    ParamMap,
    get_schema_default,
    push_validation_issue,
)
from .statements import RawStmt, auto_close, split
from .tokens import T

_DEFAULT_ROOT_ID = "root"
_STATEMENT_START = re.compile(r"^\s*\$?[A-Za-z_]\w*\s*=(?!=)")
_FENCE_LINE = re.compile(r"^[ \t]*```[ \t]*([\w.+-]*)[ \t]*(.*?)[ \t]*\r?$")
_LEADING_COMMENTS = re.compile(r"^(\s*(?://|#)[^\n]*\n)+")
_SCHEMA_HOISTED = re.compile(r"^__schema\d+$")
_TAIL_STATE_VAR = re.compile(r"\$\w+$")


@dataclass
class ParseMeta:
    incomplete: bool = True
    unresolved: list[str] = field(default_factory=list)
    orphaned: list[str] = field(default_factory=list)
    statement_count: int = 0
    errors: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class ParseResult:
    root: dict[str, Any] | None = None
    root_expression: ASTNode | None = None
    meta: ParseMeta = field(default_factory=ParseMeta)
    state_declarations: dict[str, Any] = field(default_factory=dict)
    query_statements: list[dict[str, Any]] = field(default_factory=list)
    mutation_statements: list[dict[str, Any]] = field(default_factory=list)
    _statements: dict[str, ASTNode] = field(default_factory=dict, repr=False)


def _empty_result(incomplete: bool = True) -> ParseResult:
    return ParseResult(meta=ParseMeta(incomplete=incomplete))


def collect_query_deps(node: Any) -> list[str]:
    if not is_ast_node(node):
        return []
    refs: list[str] = []
    seen: set[str] = set()

    def _visit(cur: ASTNode) -> None:
        if cur.get("k") == "StateRef" and cur["n"] not in seen:
            seen.add(cur["n"])
            refs.append(cur["n"])

    walk_ast(node, _visit)
    return refs


def _collect_query_reads(nodes: list[ASTNode | None]) -> list[str]:
    reads: list[str] = []
    seen: set[str] = set()
    for node in nodes:
        if not node:
            continue

        def _visit(cur: ASTNode) -> None:
            if cur.get("k") == "RuntimeRef" and cur.get("refType") == "query":
                n = cur["n"]
                if n not in seen:
                    seen.add(n)
                    reads.append(n)

        walk_ast(node, _visit)
    return reads


def _find_query_cycles(queries: list[dict[str, Any]]) -> list[list[str]]:
    order = {q["statementId"]: i for i, q in enumerate(queries)}
    reads = {q["statementId"]: q.get("waitFor") or [] for q in queries}
    done: set[str] = set()
    path: list[str] = []
    cycles: list[list[str]] = []

    def visit(sid: str) -> None:
        path.append(sid)
        for dep in reads.get(sid, ()):
            if dep in path:
                at = path.index(dep)
                cycles.append(sorted(path[at:], key=lambda x: order[x]))
            elif dep in reads and dep not in done:
                visit(dep)
        path.pop()
        done.add(sid)

    for q in queries:
        if q["statementId"] not in done:
            visit(q["statementId"])
    return cycles


def _only_builtin_functions(node: ASTNode) -> bool:
    ok = True

    def _visit(cur: ASTNode) -> None:
        nonlocal ok
        if cur.get("k") == "Comp":
            cdef = BUILTIN_CALLS.get(cur["name"])
            if cdef is None or cdef.kind != "function":
                ok = False

    walk_ast(node, _visit)
    return ok


def _state_default(value: Any, declared: dict[str, Any]) -> Any:
    if is_ast_node(value):
        if not _only_builtin_functions(value):
            return None
        from .evaluator import EvaluationContext, evaluate

        ctx = EvaluationContext(
            get_state=lambda name: declared.get(name, None),
            resolve_ref=lambda _name: None,
        )
        return evaluate(value, ctx)
    if isinstance(value, list):
        return [_state_default(x, declared) for x in value]
    if isinstance(value, dict) and not is_element_node(value):
        return {k: _state_default(v, declared) for k, v in value.items()}
    return value


def _classify_statement(raw: RawStmt, expr: ASTNode) -> dict[str, Any]:
    if expr.get("k") == "Comp" and expr["name"] == "Query":
        return {"kind": "query", "id": raw.id, "call": {"callee": "Query", "args": expr["args"]}, "expr": expr}
    if expr.get("k") == "Comp" and expr["name"] == "Mutation":
        return {"kind": "mutation", "id": raw.id, "call": {"callee": "Mutation", "args": expr["args"]}, "expr": expr}
    if raw.id_token_type == T.StateVar:
        return {"kind": "state", "id": raw.id, "init": expr}
    return {"kind": "value", "id": raw.id, "expr": expr}


def _is_component_call(node: Any) -> bool:
    return (
        isinstance(node, dict)
        and node.get("k") == "Comp"
        and not node.get("fn")
        and not is_builtin(node["name"])
        and not is_reserved_call(node["name"])
    )


def _pick_entry(stmt_map: dict[str, dict[str, Any]], root_name: str | None) -> tuple[str, bool] | None:
    if _DEFAULT_ROOT_ID in stmt_map:
        return _DEFAULT_ROOT_ID, False
    for stmt in stmt_map.values():
        if stmt["kind"] == "value" and _is_component_call(stmt["expr"]) and stmt["expr"]["name"] == root_name:
            return stmt["id"], True
    return None


def _resolves_to_component_call(node: ASTNode | None, syms: dict[str, ASTNode]) -> bool:
    seen: set[str] = set()
    while isinstance(node, dict) and node.get("k") == "Ref" and node["n"] not in seen:
        seen.add(node["n"])
        node = syms.get(node["n"])
    return _is_component_call(node)


def _contains_component(node: ASTNode) -> bool:
    found = False

    def _visit(cur: ASTNode) -> None:
        nonlocal found
        if _is_component_call(cur):
            found = True

    walk_ast(node, _visit)
    return found


def _extract_statements(
    stmts: list[dict[str, Any]],
    ctx: MaterializeCtx,
    partial_ref_name: str | None = None,
    partial_stmt_ids: set[int] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    state_decls: dict[str, Any] = {}
    queries: list[dict[str, Any]] = []
    mutations: list[dict[str, Any]] = []

    for stmt in stmts:
        kind = stmt["kind"]
        if kind == "state":
            state_decls[stmt["id"]] = _state_default(materialize_value(stmt["init"], ctx), state_decls)
        elif kind == "query":
            args = with_statement(
                ctx, stmt["id"], lambda s=stmt: [materialize_expr(a, ctx) for a in s["call"]["args"]]
            )
            deps = collect_query_deps(args[1] if len(args) > 1 else None)
            wait_for = _collect_query_reads([args[0] if len(args) > 0 else None, args[1] if len(args) > 1 else None])
            q: dict[str, Any] = {
                "statementId": stmt["id"],
                "toolAST": args[0] if len(args) > 0 else None,
                "argsAST": args[1] if len(args) > 1 else None,
                "defaultsAST": args[2] if len(args) > 2 else None,
                "refreshAST": args[3] if len(args) > 3 else None,
                "complete": True,
            }
            if deps:
                q["deps"] = deps
            if wait_for:
                q["waitFor"] = wait_for
            queries.append(q)
        elif kind == "mutation":
            args = with_statement(
                ctx, stmt["id"], lambda s=stmt: [materialize_expr(a, ctx) for a in s["call"]["args"]]
            )
            mutations.append({
                "statementId": stmt["id"],
                "toolAST": args[0] if len(args) > 0 else None,
                "argsAST": args[1] if len(args) > 1 else None,
            })

    for cycle in _find_query_cycles(queries):
        with_statement(ctx, cycle[0], lambda c=cycle: push_validation_issue(ctx, "Query", "", {"code": "query-cycle", "cycle": c}))

    for stmt in stmts:
        kind = stmt["kind"]
        if kind == "state":
            nodes = [stmt["init"]]
        elif kind == "value":
            nodes = [stmt["expr"]]
        elif kind in ("query", "mutation"):
            nodes = stmt["call"]["args"]
        else:
            nodes = []
        for node in nodes:
            for dep in collect_query_deps(node):
                if partial_ref_name and dep == partial_ref_name and partial_stmt_ids and id(stmt) in partial_stmt_ids:
                    continue
                if dep not in state_decls:
                    state_decls[dep] = None

    return state_decls, queries, mutations


def _build_result(
    stmt_map: dict[str, dict[str, Any]],
    typed_stmts: list[dict[str, Any]],
    was_incomplete: bool,
    stmt_count: int,
    cat: ParamMap | None,
    root_name: str | None = None,
    partial_ref_name: str | None = None,
    partial_stmt_ids: set[int] | None = None,
) -> ParseResult:
    entry = _pick_entry(stmt_map, root_name)
    entry_id = entry[0] if entry else None
    entry_fallback = entry[1] if entry else False

    syms: dict[str, ASTNode] = {}
    for sid, stmt in stmt_map.items():
        expr = stmt["init"] if stmt["kind"] == "state" else stmt["expr"]
        syms[sid] = expr
        if not expr.get("_stamped"):
            expr["_stamped"] = True
            counter = [0]

            def _stamp(n: ASTNode, _sid: str = sid, _expr: ASTNode = expr, _c: list[int] = counter) -> None:
                if _is_component_call(n):
                    if n is _expr:
                        n["componentId"] = _sid
                    else:
                        n["componentId"] = f"{_sid}.{_c[0]}"
                        _c[0] += 1

            walk_ast(expr, _stamp)

    unres: list[str] = []
    errors: list[dict[str, Any]] = []
    unreached: set[str] = {
        sid
        for sid, stmt in stmt_map.items()
        if sid != entry_id and stmt["kind"] not in ("state", "query", "mutation")
    }
    ctx = MaterializeCtx(
        syms=syms,
        cat=cat,
        errors=errors,
        unres=unres,
        visited=set(),
        partial=was_incomplete,
        current_statement_id=entry_id,
        unreached=unreached,
    )

    root: dict[str, Any] | None = None
    root_expr: ASTNode | None = None
    if entry_id is not None:
        mat = materialize_value(syms[entry_id], ctx)
        if is_element_node(mat):
            root = with_statement_id(mat, entry_id)
        elif is_ast_node(mat) and _contains_component(mat):
            root_expr = mat

    state_decls, queries, mutations = _extract_statements(
        typed_stmts, ctx, partial_ref_name, partial_stmt_ids
    )

    ctx.current_statement_id = entry_id
    comp_name = root_name or ""
    if entry is None:
        push_validation_issue(ctx, comp_name, "", {"code": "no-root", "reason": "missing"})
    elif root is None and root_expr is None and not _resolves_to_component_call(syms.get(entry_id), syms):
        push_validation_issue(ctx, comp_name, "", {"code": "no-root", "reason": "not-component"})
    elif entry_fallback:
        push_validation_issue(
            ctx,
            comp_name,
            "",
            {"code": "no-root", "reason": "fallback" if root is not None else "missing"},
        )

    orphaned = list(unreached) if entry is not None else []
    return ParseResult(
        root=root,
        root_expression=root_expr,
        meta=ParseMeta(
            incomplete=was_incomplete,
            unresolved=unres,
            orphaned=orphaned,
            statement_count=stmt_count,
            errors=errors,
        ),
        state_declarations=state_decls,
        query_statements=queries,
        mutation_statements=mutations,
        _statements=syms,
    )


def _opener_code(tag: str, rest: str) -> str | None:
    if _STATEMENT_START.search(rest):
        return rest
    if tag and re.match(r"^=(?!=)", rest):
        return f"{tag} {rest}"
    return None


def _scan_code(line: str, state: dict[str, Any]) -> None:
    i = 0
    n = len(line)
    while i < n:
        c = line[i]
        if state["open"]:
            if c == "\\":
                i += 2
                continue
            if c == '"':
                state["open"] = False
        elif c == '"':
            state["open"] = True
        elif c in ("(", "[", "{"):
            state["depth"] += 1
        elif c in (")", "]", "}") and state["depth"] > 0:
            state["depth"] -= 1
        i += 1


def _starts_program(block: str) -> bool:
    stripped = _LEADING_COMMENTS.sub("", block)
    return bool(_STATEMENT_START.search(stripped))


def strip_fences(text: str) -> str:
    if "```" not in text:
        return text
    blocks: list[str] = []
    outside: list[str] = []
    body: list[str] | None = None
    script = False
    scan = {"open": False, "depth": 0}
    for line in text.split("\n"):
        fence = None if scan["open"] else _FENCE_LINE.match(line)
        if not fence:
            if script:
                continue
            (body if body is not None else outside).append(line)
            if scan["open"] or scan["depth"] > 0 or body is not None or _STATEMENT_START.search(line):
                _scan_code(line, scan)
            continue
        scan["depth"] = 0
        tag = fence.group(1) or ""
        rest = fence.group(2) or ""
        if body is not None:
            if not script:
                blocks.append("\n".join(body))
            body = None
            script = False
            continue
        if "```" in rest:
            continue
        code = _opener_code(tag, rest)
        script = tag.lower() == "openui-js"
        body = [] if code is None else [code]
    if body is not None and not script:
        blocks.append("\n".join(body))
    if any(_starts_program(b) for b in blocks):
        return "\n".join(blocks)
    unfenced = any(_STATEMENT_START.search(l) for l in outside)
    if unfenced or all(b.strip() == "" for b in blocks):
        return "\n".join(outside)
    return "\n".join(blocks)


def strip_comments(text: str) -> str:
    in_str: str | None = None
    out_lines: list[str] = []
    for line in text.split("\n"):
        i = 0
        n = len(line)
        cut: int | None = None
        while i < n:
            c = line[i]
            if in_str is not None:
                if c == "\\" and i + 1 < n:
                    i += 2
                    continue
                if c == in_str:
                    in_str = None
                i += 1
                continue
            if c in ('"', "'"):
                in_str = c
                i += 1
                continue
            if (c == "/" and i + 1 < n and line[i + 1] == "/") or c == "#":
                cut = i
                break
            i += 1
        out_lines.append(line[:cut].rstrip() if cut is not None else line)
    return "\n".join(out_lines)


def preprocess(text: str) -> str:
    return strip_comments(strip_fences(text.strip())).strip()


def _inline_data_refs(node: Any, defs: dict[str, Any], inlining: frozenset[str] = frozenset()) -> Any:
    if not isinstance(node, (dict, list)):
        return node
    if isinstance(node, list):
        return [_inline_data_refs(x, defs, inlining) for x in node]
    ref = node.get("$ref")
    if isinstance(ref, str):
        if ref not in defs or ref in inlining:
            return node
        body = _inline_data_refs(defs[ref], defs, inlining | {ref})
        beside = {k: v for k, v in node.items() if k != "$ref"}
        if isinstance(body, dict):
            return {**body, **beside}
        return body
    return {k: _inline_data_refs(v, defs, inlining) for k, v in node.items()}


def _compile_params(defn: dict[str, Any], defs: dict[str, Any]) -> list[ParamDef]:
    properties = defn.get("properties") or {}
    required = set(defn.get("required") or ())
    out: list[ParamDef] = []
    for key, raw_schema in properties.items():
        schema = _inline_data_refs(raw_schema, defs) if defs else raw_schema
        has_def, dval = get_schema_default(schema)
        out.append(
            ParamDef(
                name=key,
                required=key in required,
                default_value=dval,
                has_default=has_def,
                schema=schema,
            )
        )
    return out


def compile_schema(schema: dict[str, Any]) -> ParamMap:
    pm = ParamMap()
    props = schema.get("properties")
    components = set(props.keys()) if isinstance(props, dict) else None
    defs: dict[str, Any] = {}
    action_names = set(ACTION_DEF_NAMES) | set((schema.get("actions") or {}).keys())
    raw_defs = schema.get("$defs") or {}
    for name, body in raw_defs.items():
        if _SCHEMA_HOISTED.match(name):
            continue
        is_data = (name not in components) if components is not None else (name in action_names)
        if is_data:
            defs[f"#/$defs/{name}"] = body
    for name, body in raw_defs.items():
        if components is not None:
            if name not in components:
                continue
        elif f"#/$defs/{name}" in defs:
            continue
        pm.components[name] = ComponentDef(params=_compile_params(body, defs))

    call_defs = dict(BUILTIN_CALLS)
    for name, fn_def in (schema.get("functions") or {}).items():
        call_defs[name] = CallDef(kind="function", params=_compile_params(fn_def.get("params") or {}, defs))
    for name, act_def in (schema.get("actions") or {}).items():
        call_defs[name] = CallDef(kind="action", params=_compile_params(act_def.get("params") or {}, defs))
    pm.call_defs = call_defs
    return pm


def parse(text: str, cat: ParamMap, root_name: str | None = None) -> ParseResult:
    trimmed = preprocess(text)
    if not trimmed:
        return _empty_result()
    closed, was_incomplete = auto_close(trimmed)
    stmts = split(tokenize(closed))
    if not stmts:
        return _empty_result(was_incomplete)

    stmt_map: dict[str, dict[str, Any]] = {}
    for s in stmts:
        expr = parse_expression(s.tokens)
        stmt_map[s.id] = _classify_statement(s, expr)
    typed_stmts = list(stmt_map.values())
    return _build_result(stmt_map, typed_stmts, was_incomplete, len(stmt_map), cat, root_name)


class Parser:
    def __init__(self, schema: dict[str, Any], root_name: str | None = None) -> None:
        self.param_map = compile_schema(schema)
        self.root_name = root_name

    def parse(self, text: str) -> ParseResult:
        return parse(text, self.param_map, self.root_name)


class StreamParser:
    def __init__(self, param_map: ParamMap, root_name: str | None = None) -> None:
        self.cat = param_map
        self.root_name = root_name
        self._buf = ""
        self._cleaned = ""
        self._completed_end = 0
        self._completed_stmt_map: dict[str, dict[str, Any]] = {}
        self._completed_count = 0

    def reset(self) -> None:
        self._buf = ""
        self._cleaned = ""
        self._completed_end = 0
        self._completed_stmt_map.clear()
        self._completed_count = 0

    def _add_stmt(self, text: str) -> None:
        t = text.strip()
        if not t:
            return
        for s in split(tokenize(t)):
            expr = parse_expression(s.tokens)
            self._completed_stmt_map[s.id] = _classify_statement(s, expr)
            self._completed_count += 1

    def _refresh_cleaned(self) -> None:
        nxt = preprocess(self._buf)
        if not nxt.startswith(self._cleaned[: self._completed_end]):
            self._completed_end = 0
            self._completed_stmt_map.clear()
            self._completed_count = 0
        self._cleaned = nxt

    def _scan_new_completed(self) -> int:
        depth = 0
        ternary_depth = 0
        in_str: str | None = None
        esc = False
        stmt_start = self._completed_end
        cleaned = self._cleaned
        n = len(cleaned)

        for i in range(self._completed_end, n):
            c = cleaned[i]
            if esc:
                esc = False
                continue
            if c == "\\" and in_str is not None:
                esc = True
                continue
            if in_str is not None:
                if c == in_str:
                    in_str = None
                continue
            if c in ('"', "'"):
                in_str = c
                continue
            if c in ("(", "[", "{"):
                depth += 1
            elif c in (")", "]", "}"):
                depth = max(0, depth - 1)
            elif c == "?" and depth == 0:
                ternary_depth += 1
            elif c == ":" and depth == 0 and ternary_depth > 0:
                ternary_depth -= 1
            elif c == "\n" and depth <= 0 and ternary_depth <= 0:
                peek = i + 1
                while peek < n and cleaned[peek] in (" ", "\t", "\r", "\n"):
                    peek += 1
                if peek < n and (cleaned[peek] == "?" or (cleaned[peek] == ":" and ternary_depth > 0)):
                    continue
                t = cleaned[stmt_start:i].strip()
                if t:
                    self._add_stmt(t)
                stmt_start = i + 1
                self._completed_end = i + 1

        return stmt_start

    def get_result(self, complete: bool = False) -> ParseResult:
        self._refresh_cleaned()
        pending_start = self._scan_new_completed()
        pending_text = self._cleaned[pending_start:].strip()

        if not pending_text:
            if self._completed_count == 0:
                return _empty_result()
            return _build_result(
                self._completed_stmt_map,
                list(self._completed_stmt_map.values()),
                False,
                self._completed_count,
                self.cat,
                self.root_name,
            )

        closed, was_incomplete = auto_close(pending_text)
        stmts = split(tokenize(closed))
        if not stmts:
            if self._completed_count == 0:
                return _empty_result(was_incomplete)
            return _build_result(
                self._completed_stmt_map,
                list(self._completed_stmt_map.values()),
                was_incomplete,
                self._completed_count,
                self.cat,
                self.root_name,
            )

        all_map = dict(self._completed_stmt_map)
        pending_stmt_ids: set[int] = set()
        for s in stmts:
            if s.id in self._completed_stmt_map and was_incomplete:
                continue
            expr = parse_expression(s.tokens)
            stmt = _classify_statement(s, expr)
            all_map[s.id] = stmt
            pending_stmt_ids.add(id(stmt))

        tail_name: str | None = None
        if not complete:
            m = _TAIL_STATE_VAR.search(self._buf)
            if m:
                tail = m.group(0)
                if pending_text.endswith(tail):
                    prefix = pending_text[: -len(tail)]
                    if not re.search(re.escape(tail) + r"(?!\w)", prefix):
                        tail_name = tail

        return _build_result(
            all_map,
            list(all_map.values()),
            was_incomplete,
            self._completed_count + len(stmts),
            self.cat,
            self.root_name,
            partial_ref_name=tail_name,
            partial_stmt_ids=pending_stmt_ids if tail_name else None,
        )

    def push(self, chunk: str, complete: bool = False) -> ParseResult:
        self._buf += chunk
        return self.get_result(complete)

    def set(self, full_text: str, complete: bool = False) -> ParseResult:
        if len(full_text) < len(self._buf) or not full_text.startswith(self._buf):
            self.reset()
        delta = full_text[len(self._buf) :]
        if delta:
            self._buf += delta
        return self.get_result(complete)


def create_parser(schema: dict[str, Any], root_name: str | None = None) -> Parser:
    return Parser(schema, root_name)


def create_streaming_parser(schema: dict[str, Any], root_name: str | None = None) -> StreamParser:
    return StreamParser(compile_schema(schema), root_name)
