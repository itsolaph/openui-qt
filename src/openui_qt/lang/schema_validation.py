"""Schema-aware value validation for OpenUI Lang 1.0."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from .ast_nodes import ASTNode, is_ast_node, is_element_node
from .builtins import CallDef, ParamDef


class _Sentinel:
    def __repr__(self) -> str:
        return "<SENTINEL>"


INVALID = _Sentinel()
OMIT = _Sentinel()

_SCALAR_TYPEOFS = frozenset({"string", "number", "boolean"})


def js_type(value: Any) -> str:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if value is None:
        return "object"
    return "object"


def _ref_name(s: dict[str, Any]) -> str | None:
    ref = s.get("$ref")
    if isinstance(ref, str):
        return ref.rsplit("/", 1)[-1]
    return None


def _is_composite_schema(s: dict[str, Any]) -> bool:
    return any(k in s for k in ("$ref", "anyOf", "oneOf", "allOf"))


def get_scalar_type_info(s: dict[str, Any]) -> tuple[str | None, list[Any] | None]:
    if isinstance(s.get("enum"), list):
        return None, s["enum"]
    if "const" in s:
        return None, [s["const"]]
    t = s.get("type")
    if t == "string":
        return "string", None
    if t in ("number", "integer"):
        return "number", None
    if t == "boolean":
        return "boolean", None
    return None, None


def get_schema_default(prop: Any) -> tuple[bool, Any]:
    if isinstance(prop, dict) and "default" in prop:
        return True, prop["default"]
    return False, None


def get_type_from_schema(prop: Any) -> str | None:
    if not isinstance(prop, dict):
        return None
    ref = _ref_name(prop)
    if ref:
        return ref
    expected_type, enum_vals = get_scalar_type_info(prop)
    if enum_vals is not None:
        return "|".join(json.dumps(v) for v in enum_vals)
    if expected_type:
        return expected_type
    t = prop.get("type")
    return t if isinstance(t, str) else None


def build_params_signature(component: str, params: list[ParamDef]) -> str:
    parts = []
    for p in params:
        t = get_type_from_schema(p.schema)
        marked = f"{p.name}*" if p.required else p.name
        parts.append(f"{marked}: {t}" if t else marked)
    return f"{component}({', '.join(parts)})"


def _check_type_mismatch(
    value: Any,
    expected_type: str | None,
    enum_vals: list[Any] | None,
) -> tuple[str, str] | None:
    actual = js_type(value)
    if enum_vals is not None:
        if actual not in _SCALAR_TYPEOFS:
            return None
        # Strict match (note: in Python True == 1, so check type too)
        for ev in enum_vals:
            if type(ev) is type(value) and ev == value:
                return None
            if (
                not isinstance(ev, bool)
                and not isinstance(value, bool)
                and isinstance(ev, (int, float))
                and isinstance(value, (int, float))
                and ev == value
            ):
                return None
        return (
            f"one of [{', '.join(json.dumps(v) for v in enum_vals)}]",
            json.dumps(value),
        )
    if expected_type and expected_type != actual:
        return expected_type, actual
    return None


@dataclass
class ComponentDef:
    params: list[ParamDef]


@dataclass
class ParamMap:
    components: dict[str, ComponentDef] = field(default_factory=dict)
    call_defs: dict[str, CallDef] = field(default_factory=dict)

    def get(self, name: str) -> ComponentDef | None:
        return self.components.get(name)

    def has(self, name: str) -> bool:
        return name in self.components

    def keys(self) -> list[str]:
        return list(self.components.keys())


@dataclass
class MaterializeCtx:
    syms: dict[str, ASTNode]
    cat: ParamMap | None
    errors: list[dict[str, Any]]
    unres: list[str]
    visited: set[str]
    partial: bool
    current_statement_id: str | None = None
    unreached: set[str] | None = None
    memo: dict[str, Any] = field(default_factory=dict)


def _validation_message(component: str, path: str, issue: dict[str, Any]) -> str:
    code = issue["code"]
    if code == "type-mismatch":
        return f'field "{path}" expects {issue["expected"]} but got {issue["actual"]}'
    if code == "missing-required":
        sig = f" — signature: {issue['signature']}" if issue.get("signature") else ""
        return f'missing required field "{path}"{sig}'
    if code == "null-required":
        sig = f" — signature: {issue['signature']}" if issue.get("signature") else ""
        return f'required field "{path}" cannot be null{sig}'
    if code == "unknown-component":
        avail = issue.get("available")
        tail = f". Available components: {', '.join(avail)}" if avail else ""
        return f'Unknown component "{component}" — not found in catalog or builtins{tail}'
    if code == "inline-reserved":
        return f"{component}() must be declared as a top-level statement, not used inline as a value"
    if code == "excess-args":
        d, g = issue["declared"], issue["got"]
        return f"{component} takes {d} arg(s), got {g} ({g - d} excess dropped)"
    if code == "unknown-function":
        return f'Unknown function "@{component}": not a built-in or action step. The call evaluates to null'
    if code == "query-cycle":
        return f"Queries {', '.join(issue['cycle'])} read each other's results, so none of them can run first. They do not run"
    if code == "no-root":
        reason = issue.get("reason")
        if reason == "not-component":
            return "root does not evaluate to a component"
        if reason == "fallback":
            return f"No root statement. Rendering the first statement that calls the root component {component}"
        return (
            f"No root statement, and no statement calls the root component {component}"
            if component
            else "No root statement"
        )
    return code


def push_validation_issue(
    ctx: MaterializeCtx,
    component: str,
    path: str,
    issue: dict[str, Any],
) -> None:
    err: dict[str, Any] = {
        "code": issue["code"],
        "component": component,
        "path": path,
        "message": _validation_message(component, path, issue),
        "statementId": ctx.current_statement_id,
    }
    if issue["code"] == "no-root" and issue.get("reason") == "fallback":
        err["severity"] = "warning"
    ctx.errors.append(err)


def resolve_invalid_value(required: bool, has_default: bool, default_value: Any) -> Any:
    if has_default:
        return default_value
    return INVALID if required else OMIT


def _slot_ref_names(s: dict[str, Any]) -> list[str | None]:
    opts = s.get("anyOf") or s.get("oneOf") or [s]
    return [_ref_name(o) if isinstance(o, dict) else None for o in opts]


def _is_only_component_slot(s: dict[str, Any], ctx: MaterializeCtx) -> bool:
    names = _slot_ref_names(s)
    return bool(names) and all(n is not None and ctx.cat is not None and ctx.cat.has(n) for n in names)


def _validate_element_position(
    element: dict[str, Any],
    s: dict[str, Any],
    component: str,
    path: str,
    ctx: MaterializeCtx,
) -> bool:
    if _is_composite_schema(s):
        return False
    if isinstance(s.get("type"), str) or isinstance(s.get("enum"), list) or "const" in s:
        push_validation_issue(
            ctx,
            component,
            path,
            {
                "code": "type-mismatch",
                "expected": s["type"] if isinstance(s.get("type"), str) else "a literal value",
                "actual": f'component "{element["typeName"]}"',
            },
        )
        return True
    return False


def _validate_object_value(
    value: Any,
    s: dict[str, Any],
    component: str,
    path: str,
    ctx: MaterializeCtx,
) -> Any:
    if not isinstance(value, dict):
        push_validation_issue(
            ctx,
            component,
            path,
            {"code": "type-mismatch", "expected": "object", "actual": js_type(value)},
        )
        return INVALID
    out: dict[str, Any] | None = None
    props = s.get("properties") if isinstance(s.get("properties"), dict) else {}
    required = s.get("required") if isinstance(s.get("required"), list) else []
    invalid = False
    if not ctx.partial:
        for key in required:
            present = key in value
            if not present or value[key] is None:
                has_def, fallback = get_schema_default(props.get(key))
                if has_def:
                    if out is None:
                        out = dict(value)
                    out[key] = fallback
                    continue
                push_validation_issue(
                    ctx,
                    component,
                    f"{path}/{key}",
                    {"code": "null-required" if present else "missing-required"},
                )
                invalid = True
    for key, sub in props.items():
        if key not in value:
            continue
        nxt = validate_schema_value(value[key], sub, component, f"{path}/{key}", ctx)
        if nxt is INVALID:
            has_def, dval = get_schema_default(sub)
            nxt = resolve_invalid_value(key in required, has_def, dval)
            if nxt is INVALID:
                invalid = True
                continue
        if nxt is value[key]:
            continue
        if out is None:
            out = dict(value)
        if nxt is OMIT:
            out.pop(key, None)
        else:
            out[key] = nxt
    return INVALID if invalid else (out if out is not None else value)


def _validate_array_value(
    value: Any,
    s: dict[str, Any],
    component: str,
    path: str,
    ctx: MaterializeCtx,
) -> Any:
    if not isinstance(value, list):
        push_validation_issue(
            ctx,
            component,
            path,
            {"code": "type-mismatch", "expected": "array", "actual": js_type(value)},
        )
        return INVALID
    items = s.get("items")
    if not isinstance(items, dict):
        return value
    out: list[Any] | None = None
    for i, item in enumerate(value):
        nxt = validate_schema_value(item, items, component, f"{path}/{i}", ctx)
        if nxt is not item and out is None:
            out = list(value[:i])
        if out is not None and nxt is not INVALID:
            out.append(nxt)
    return out if out is not None else value


def _validate_leaf_value(
    value: Any,
    s: dict[str, Any],
    component: str,
    path: str,
    ctx: MaterializeCtx,
) -> bool:
    expected_type, enum_vals = get_scalar_type_info(s)
    if expected_type is None and enum_vals is None:
        return False
    if enum_vals is not None and ctx.partial:
        return False
    mismatch = _check_type_mismatch(value, expected_type, enum_vals)
    if mismatch is not None:
        push_validation_issue(
            ctx,
            component,
            path,
            {"code": "type-mismatch", "expected": mismatch[0], "actual": mismatch[1]},
        )
        return True
    return False


def validate_schema_value(
    value: Any,
    schema: Any,
    component: str,
    path: str,
    ctx: MaterializeCtx,
) -> Any:
    if not isinstance(schema, dict):
        return value
    if value is None:
        return value
    if is_ast_node(value):
        return value
    if is_element_node(value):
        return INVALID if _validate_element_position(value, schema, component, path, ctx) else value
    if _is_composite_schema(schema):
        if not _is_only_component_slot(schema, ctx):
            return value
        actual = (
            "array"
            if isinstance(value, list)
            else ("plain object" if isinstance(value, dict) else js_type(value))
        )
        push_validation_issue(
            ctx,
            component,
            path,
            {
                "code": "type-mismatch",
                "expected": " | ".join(n or "" for n in _slot_ref_names(schema)),
                "actual": actual,
            },
        )
        return INVALID

    t = schema.get("type")
    if t == "object":
        return _validate_object_value(value, schema, component, path, ctx)
    if t == "array":
        return _validate_array_value(value, schema, component, path, ctx)
    return INVALID if _validate_leaf_value(value, schema, component, path, ctx) else value
