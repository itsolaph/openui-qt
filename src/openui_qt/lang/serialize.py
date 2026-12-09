"""Serializer: ElementNode tree -> OpenUI Lang 1.0 source text."""

from __future__ import annotations

import json
import re
from typing import Any

from .ast_nodes import ASTNode, is_ast_node, is_element_node
from .builtins import CallDef
from .materialize import get_call_defs
from .parser import compile_schema
from .schema_validation import ParamMap

_PRECEDENCE = {
    "||": 2,
    "&&": 3,
    "==": 4,
    "!=": 4,
    ">": 5,
    "<": 5,
    ">=": 5,
    "<=": 5,
    "+": 6,
    "-": 6,
    "*": 7,
    "/": 7,
    "%": 7,
}

_IDENT_KEY = re.compile(r"^[A-Za-z_$][\w$]*$")


class _StatementCollector:
    def __init__(self) -> None:
        self.statements: list[tuple[str, str]] = []
        self._registered: set[str] = set()

    def register(self, sid: str, text: str) -> None:
        if sid in self._registered:
            return
        self._registered.add(sid)
        self.statements.append((sid, text))

    def has(self, sid: str) -> bool:
        return sid in self._registered


def _operand(node: ASTNode, min_prec: int, calls: dict[str, CallDef]) -> str:
    inner = serialize_ast_node(node, calls)
    k = node.get("k")
    if k == "Ternary":
        prec = 1
    elif k == "BinOp":
        prec = _PRECEDENCE.get(node["op"], 0)
    elif k == "UnaryOp":
        prec = 8
    else:
        prec = 10
    return f"({inner})" if prec < min_prec else inner


def serialize_ast_node(node: ASTNode, calls: dict[str, CallDef]) -> str:
    k = node.get("k")
    if k == "Str":
        return json.dumps(node["v"], ensure_ascii=False)
    if k == "Num":
        v = node["v"]
        return str(int(v)) if isinstance(v, float) and v.is_integer() else str(v)
    if k == "Bool":
        return "true" if node["v"] else "false"
    if k == "Null":
        return "null"
    if k in ("Ph", "StateRef", "RuntimeRef", "Ref"):
        return str(node["n"])
    if k == "Arr":
        return "[" + ", ".join(serialize_ast_node(el, calls) for el in node["els"]) + "]"
    if k == "Obj":
        parts = []
        for ek, ev in node["entries"]:
            ks = ek if _IDENT_KEY.match(ek) else json.dumps(ek, ensure_ascii=False)
            parts.append(f"{ks}: {serialize_ast_node(ev, calls)}")
        return "{" + ", ".join(parts) + "}"
    if k == "BinOp":
        prec = _PRECEDENCE.get(node["op"], 0)
        return f"{_operand(node['left'], prec, calls)} {node['op']} {_operand(node['right'], prec + 1, calls)}"
    if k == "UnaryOp":
        return f"{node['op']}{_operand(node['operand'], 8, calls)}"
    if k == "Ternary":
        return (
            f"{_operand(node['cond'], 2, calls)} ? "
            f"{_operand(node['then'], 2, calls)} : "
            f"{_operand(node['else'], 2, calls)}"
        )
    if k == "Member":
        return f"{_operand(node['obj'], 9, calls)}.{node['field']}"
    if k == "Index":
        return f"{_operand(node['obj'], 9, calls)}[{serialize_ast_node(node['index'], calls)}]"
    if k == "Assign":
        return f"{node['target']} = {serialize_ast_node(node['value'], calls)}"
    if k == "Comp":
        args = ", ".join(serialize_ast_node(a, calls) for a in node["args"])
        name = node["name"]
        if name in calls and name != "Action":
            return f"@{name}({args})"
        return f"{name}({args})"
    return "null"


def _serialize_value(value: Any, param_map: ParamMap, collector: _StatementCollector) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(int(value)) if isinstance(value, float) and value.is_integer() else str(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if is_element_node(value):
        return _serialize_element_value(value, param_map, collector)
    if is_ast_node(value):
        return serialize_ast_node(value, get_call_defs(param_map))
    if isinstance(value, list):
        return "[" + ", ".join(_serialize_value(el, param_map, collector) for el in value) + "]"
    if isinstance(value, dict):
        parts = [f"{k}: {_serialize_value(v, param_map, collector)}" for k, v in value.items()]
        return "{" + ", ".join(parts) + "}"
    return "null"


def _serialize_element_value(
    node: dict[str, Any],
    param_map: ParamMap,
    collector: _StatementCollector,
) -> str:
    sid = node.get("statementId")
    if sid:
        if not collector.has(sid):
            expr = _serialize_element_expr(node, param_map, collector)
            collector.register(sid, f"{sid} = {expr}")
        return sid
    return _serialize_element_expr(node, param_map, collector)


def _serialize_element_expr(
    node: dict[str, Any],
    param_map: ParamMap,
    collector: _StatementCollector,
) -> str:
    cdef = param_map.get(node["typeName"])
    if cdef is not None:
        args = [
            _serialize_value(node["props"].get(p.name), param_map, collector)
            for p in cdef.params
        ]
        while args and args[-1] == "null":
            p = cdef.params[len(args) - 1]
            if p.required:
                break
            args.pop()
        return f"{node['typeName']}({', '.join(args)})"
    fallback = [_serialize_value(v, param_map, collector) for v in node["props"].values()]
    return f"{node['typeName']}({', '.join(fallback)})"


def json_to_openui(
    root: dict[str, Any],
    schema: dict[str, Any],
    state_declarations: dict[str, Any] | None = None,
) -> str:
    """Convert an ElementNode tree back into OpenUI Lang 1.0 source text."""
    param_map = compile_schema(schema)
    collector = _StatementCollector()
    root_expr = _serialize_element_expr(root, param_map, collector)
    root_id = root.get("statementId") or "root"

    lines = [f"{root_id} = {root_expr}"]
    for sid, text in collector.statements:
        if sid != root_id:
            lines.append(text)
    if state_declarations:
        for name, val in state_declarations.items():
            if val is None:
                continue
            lines.append(f"{name} = {_serialize_value(val, param_map, collector)}")
    return "\n".join(lines)
