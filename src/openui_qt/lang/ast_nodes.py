"""AST nodes, typed statements, and tree walkers for OpenUI Lang 1.0."""

from __future__ import annotations

from typing import Any, Callable

ASTNode = dict[str, Any]

AST_KINDS = frozenset({
    "Comp",
    "Ref",
    "StateRef",
    "RuntimeRef",
    "BinOp",
    "UnaryOp",
    "Ternary",
    "Member",
    "Index",
    "Assign",
    "Str",
    "Num",
    "Bool",
    "Null",
    "Arr",
    "Obj",
    "Ph",
})

RUNTIME_EXPR_KINDS = frozenset({
    "StateRef",
    "RuntimeRef",
    "BinOp",
    "UnaryOp",
    "Ternary",
    "Member",
    "Index",
    "Assign",
})


def is_ast_node(value: Any) -> bool:
    return isinstance(value, dict) and value.get("k") in AST_KINDS


def is_runtime_expr(node: ASTNode) -> bool:
    return node.get("k") in RUNTIME_EXPR_KINDS


def is_element_node(value: Any) -> bool:
    return (
        isinstance(value, dict)
        and value.get("type") == "element"
        and isinstance(value.get("typeName"), str)
        and isinstance(value.get("props"), dict)
    )


def walk_ast(node: ASTNode, visit: Callable[[ASTNode], None]) -> None:
    visit(node)
    k = node.get("k")
    if k == "Comp":
        for a in node.get("args", ()):
            walk_ast(a, visit)
        mapped = node.get("mappedProps")
        if mapped:
            for v in mapped.values():
                walk_ast(v, visit)
    elif k == "Arr":
        for el in node.get("els", ()):
            walk_ast(el, visit)
    elif k == "Obj":
        for _, v in node.get("entries", ()):
            walk_ast(v, visit)
    elif k == "BinOp":
        walk_ast(node["left"], visit)
        walk_ast(node["right"], visit)
    elif k == "UnaryOp":
        walk_ast(node["operand"], visit)
    elif k == "Ternary":
        walk_ast(node["cond"], visit)
        walk_ast(node["then"], visit)
        walk_ast(node["else"], visit)
    elif k == "Member":
        walk_ast(node["obj"], visit)
    elif k == "Index":
        walk_ast(node["obj"], visit)
        walk_ast(node["index"], visit)
    elif k == "Assign":
        walk_ast(node["value"], visit)


def to_literal_ast(value: Any) -> ASTNode:
    if value is None:
        return {"k": "Null"}
    if isinstance(value, bool):
        return {"k": "Bool", "v": value}
    if isinstance(value, (int, float)):
        return {"k": "Num", "v": value}
    if isinstance(value, str):
        return {"k": "Str", "v": value}
    if isinstance(value, list):
        return {"k": "Arr", "els": [to_literal_ast(x) for x in value]}
    if isinstance(value, dict):
        return {"k": "Obj", "entries": [(k, to_literal_ast(v)) for k, v in value.items()]}
    return {"k": "Null"}


def literal_value(node: ASTNode) -> tuple[bool, Any]:
    """Return (is_literal, value). A Ref or call returns (False, None)."""
    k = node.get("k")
    if k in ("Str", "Num", "Bool"):
        return True, node["v"]
    if k == "Null":
        return True, None
    if k == "Arr":
        out = []
        for el in node["els"]:
            ok, val = literal_value(el)
            if not ok:
                return False, None
            out.append(val)
        return True, out
    if k == "Obj":
        out_dict = {}
        for key, el in node["entries"]:
            ok, val = literal_value(el)
            if not ok:
                return False, None
            out_dict[key] = val
        return True, out_dict
    return False, None
