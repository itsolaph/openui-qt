"""Schema-aware single-pass materialization for OpenUI Lang 1.0."""

from __future__ import annotations

from typing import Any, Callable

from .ast_nodes import (
    ASTNode,
    is_ast_node,
    is_element_node,
    is_runtime_expr,
    literal_value,
    to_literal_ast,
)
from .builtins import BUILTIN_CALLS, CallDef, ParamDef, is_reserved_call
from .schema_validation import (
    INVALID,
    OMIT,
    MaterializeCtx,
    ParamMap,
    build_params_signature,
    push_validation_issue,
    resolve_invalid_value,
    validate_schema_value,
)


def get_call_defs(cat: ParamMap | None) -> dict[str, CallDef]:
    return cat.call_defs if cat is not None and cat.call_defs else BUILTIN_CALLS


def contains_dynamic_value(v: Any) -> bool:
    if v is None or not isinstance(v, (dict, list)):
        return False
    if is_ast_node(v):
        return True
    if isinstance(v, list):
        return any(contains_dynamic_value(x) for x in v)
    if is_element_node(v):
        hdp = v.get("hasDynamicProps")
        if hdp is not None:
            return bool(hdp)
        return any(contains_dynamic_value(x) for x in v["props"].values())
    if isinstance(v.get("steps"), list):
        return True
    return any(contains_dynamic_value(x) for x in v.values())


def with_statement_id(el: dict[str, Any], stmt_id: str) -> dict[str, Any]:
    cur = el.get("statementId")
    if cur is None or cur == stmt_id:
        el["statementId"] = stmt_id
        return el
    copied = dict(el)
    copied["statementId"] = stmt_id
    return copied


def with_statement(ctx: MaterializeCtx, stmt_id: str | None, fn: Callable[[], Any]) -> Any:
    prev = ctx.current_statement_id
    ctx.current_statement_id = stmt_id
    try:
        return fn()
    finally:
        ctx.current_statement_id = prev


def _is_runtime_call(name: str, ctx: MaterializeCtx) -> bool:
    return name in get_call_defs(ctx.cat) or is_reserved_call(name)


def name_args(args: list[ASTNode], params: list[ParamDef]) -> dict[str, ASTNode]:
    return {params[i].name: args[i] for i in range(min(len(params), len(args)))}


def map_call_args(
    name: str,
    args: list[ASTNode],
    cdef: CallDef,
    ctx: MaterializeCtx,
) -> dict[str, ASTNode] | None:
    params = cdef.params
    if len(args) > len(params):
        push_validation_issue(
            ctx,
            name,
            "",
            {"code": "excess-args", "declared": len(params), "got": len(args)},
        )
    mapped = name_args(args, params)
    invalid = False
    errors_before = len(ctx.errors)
    for p in params:
        arg = mapped.get(p.name)
        if arg is not None:
            is_lit, val = literal_value(arg)
            if not is_lit:
                continue
        else:
            val = None
        if val is None:
            if not p.required or p.has_default:
                continue
            push_validation_issue(
                ctx,
                name,
                f"/{p.name}",
                {
                    "code": "null-required" if arg is not None else "missing-required",
                    "signature": build_params_signature(name, params),
                },
            )
            invalid = True
            continue
        nxt = validate_schema_value(val, p.schema, name, f"/{p.name}", ctx)
        if nxt is INVALID:
            nxt = resolve_invalid_value(p.required, p.has_default, p.default_value)
        if nxt is INVALID:
            invalid = True
        elif nxt is OMIT:
            mapped.pop(p.name, None)
        elif nxt is not val:
            mapped[p.name] = to_literal_ast(nxt)
    if cdef.kind == "action" and len(ctx.errors) > errors_before:
        invalid = True
    return None if invalid else mapped


def _materialize_call(
    node: ASTNode,
    ctx: MaterializeCtx,
    materialize_arg: Callable[[ASTNode], ASTNode],
) -> ASTNode:
    args = [materialize_arg(a) for a in node["args"]]
    cdef = get_call_defs(ctx.cat).get(node["name"])
    if cdef is None or cdef.lazy:
        return {**node, "args": args}
    mapped = (
        name_args(args, cdef.params)
        if cdef.builtin
        else map_call_args(node["name"], args, cdef, ctx)
    )
    if mapped is not None:
        return {**node, "args": args, "mappedProps": mapped}
    if cdef.kind == "action":
        return {"k": "Comp", "name": "Action", "args": [{"k": "Arr", "els": []}]}
    return {"k": "Null"}


def _materialize_lazy_builtin(
    node: ASTNode,
    ctx: MaterializeCtx,
    scoped_refs: frozenset[str],
) -> ASTNode | None:
    cdef = get_call_defs(ctx.cat).get(node["name"])
    if cdef is None or cdef.kind != "function" or not cdef.lazy or len(node["args"]) < 3:
        return None
    var_arg = node["args"][1]
    if var_arg.get("k") == "Ref":
        var_name = var_arg["n"]
    elif var_arg.get("k") == "Str":
        var_name = var_arg["v"]
    else:
        return None
    next_scoped = scoped_refs | {var_name}
    recursed = [
        a if i == 1 else _materialize_expr_internal(a, ctx, next_scoped)
        for i, a in enumerate(node["args"])
    ]
    return {**node, "args": recursed}


def _resolve_ref(name: str, ctx: MaterializeCtx, mode: str) -> Any:
    if name in ctx.visited or name not in ctx.syms:
        ctx.unres.append(name)
        return {"k": "Ph", "n": name} if mode == "expr" else None
    target = ctx.syms[name]
    if ctx.unreached is not None:
        ctx.unreached.discard(name)
    if target.get("k") == "Comp" and is_reserved_call(target["name"]):
        ref_type = "mutation" if target["name"] == "Mutation" else "query"
        return {"k": "RuntimeRef", "n": name, "refType": ref_type}
    key = f"{mode}:{name}"
    if key in ctx.memo:
        return ctx.memo[key]
    ctx.visited.add(name)
    try:
        def _do() -> Any:
            unres_before = len(ctx.unres)
            val = (
                materialize_value(target, ctx)
                if mode == "value"
                else materialize_expr(target, ctx)
            )
            if mode == "value" and is_element_node(val):
                val = with_statement_id(val, name)
            if len(ctx.unres) == unres_before:
                ctx.memo[key] = val
            return val

        return with_statement(ctx, name, _do)
    finally:
        ctx.visited.discard(name)


def _materialize_expr_internal(
    node: ASTNode,
    ctx: MaterializeCtx,
    scoped_refs: frozenset[str],
) -> ASTNode:
    k = node.get("k")
    if k == "Ref":
        return node if node["n"] in scoped_refs else _resolve_ref(node["n"], ctx, "expr")
    if k == "Ph":
        return node
    if k == "Comp":
        name = node["name"]
        if node.get("fn") and not _is_runtime_call(name, ctx):
            push_validation_issue(ctx, name, "", {"code": "unknown-function"})
            return {"k": "Null"}
        lazy = _materialize_lazy_builtin(node, ctx, scoped_refs)
        if lazy is not None:
            return lazy
        if _is_runtime_call(name, ctx):
            return _materialize_call(
                node, ctx, lambda a: _materialize_expr_internal(a, ctx, scoped_refs)
            )
        recursed_args = [_materialize_expr_internal(a, ctx, scoped_refs) for a in node["args"]]
        cdef = ctx.cat.get(name) if ctx.cat is not None else None
        if cdef is not None:
            mapped = {
                cdef.params[i].name: recursed_args[i]
                for i in range(min(len(cdef.params), len(recursed_args)))
            }
            return {**node, "args": recursed_args, "mappedProps": mapped}
        push_validation_issue(
            ctx,
            name,
            "",
            {
                "code": "unknown-component",
                "available": ctx.cat.keys() if ctx.cat is not None else None,
            },
        )
        return {**node, "args": recursed_args}
    if k == "Arr":
        return {**node, "els": [_materialize_expr_internal(e, ctx, scoped_refs) for e in node["els"]]}
    if k == "Obj":
        return {
            **node,
            "entries": [(ek, _materialize_expr_internal(ev, ctx, scoped_refs)) for ek, ev in node["entries"]],
        }
    if k == "BinOp":
        return {
            **node,
            "left": _materialize_expr_internal(node["left"], ctx, scoped_refs),
            "right": _materialize_expr_internal(node["right"], ctx, scoped_refs),
        }
    if k == "UnaryOp":
        return {**node, "operand": _materialize_expr_internal(node["operand"], ctx, scoped_refs)}
    if k == "Ternary":
        return {
            **node,
            "cond": _materialize_expr_internal(node["cond"], ctx, scoped_refs),
            "then": _materialize_expr_internal(node["then"], ctx, scoped_refs),
            "else": _materialize_expr_internal(node["else"], ctx, scoped_refs),
        }
    if k == "Member":
        return {**node, "obj": _materialize_expr_internal(node["obj"], ctx, scoped_refs)}
    if k == "Index":
        return {
            **node,
            "obj": _materialize_expr_internal(node["obj"], ctx, scoped_refs),
            "index": _materialize_expr_internal(node["index"], ctx, scoped_refs),
        }
    if k == "Assign":
        return {**node, "value": _materialize_expr_internal(node["value"], ctx, scoped_refs)}
    return node


def materialize_expr(node: ASTNode, ctx: MaterializeCtx) -> ASTNode:
    return _materialize_expr_internal(node, ctx, frozenset())


def materialize_value(node: ASTNode, ctx: MaterializeCtx) -> Any:
    k = node.get("k")
    if k == "Ref":
        return _resolve_ref(node["n"], ctx, "value")
    if k in ("Str", "Num", "Bool"):
        return node["v"]
    if k in ("Null", "Ph"):
        return None
    if k == "Arr":
        items = []
        for e in node["els"]:
            if e.get("k") == "Ph":
                continue
            val = materialize_value(e, ctx)
            if val is None and e.get("k") in ("Comp", "Ref"):
                continue
            items.append(val)
        return items
    if k == "Obj":
        return {ek: materialize_value(ev, ctx) for ek, ev in node["entries"]}
    if k == "Comp":
        name = node["name"]
        args = node["args"]
        if node.get("fn") and not _is_runtime_call(name, ctx):
            push_validation_issue(ctx, name, "", {"code": "unknown-function"})
            return None
        if is_reserved_call(name):
            push_validation_issue(ctx, name, "", {"code": "inline-reserved"})
            return None
        if _is_runtime_call(name, ctx):
            lazy = _materialize_lazy_builtin(node, ctx, frozenset())
            if lazy is not None:
                return lazy
            return _materialize_call(node, ctx, lambda a: materialize_expr(a, ctx))

        cdef = ctx.cat.get(name) if ctx.cat is not None else None
        if cdef is None:
            push_validation_issue(
                ctx,
                name,
                "",
                {
                    "code": "unknown-component",
                    "available": ctx.cat.keys() if ctx.cat is not None else None,
                },
            )
            return None

        props: dict[str, Any] = {}
        drop_component = False
        for i in range(min(len(cdef.params), len(args))):
            param = cdef.params[i]
            val = materialize_value(args[i], ctx)
            props[param.name] = val
            if param.schema is None:
                continue
            nxt = validate_schema_value(val, param.schema, name, f"/{param.name}", ctx)
            if nxt is INVALID:
                nxt = resolve_invalid_value(param.required, param.has_default, param.default_value)
                if nxt is INVALID:
                    drop_component = True
                elif nxt is OMIT:
                    props.pop(param.name, None)
            if nxt is not INVALID and nxt is not OMIT:
                props[param.name] = nxt

        if len(args) > len(cdef.params):
            push_validation_issue(
                ctx,
                name,
                "",
                {"code": "excess-args", "declared": len(cdef.params), "got": len(args)},
            )

        missing_req = [
            p for p in cdef.params if p.required and (p.name not in props or props[p.name] is None)
        ]
        if missing_req:
            still_invalid = []
            for p in missing_req:
                if p.has_default:
                    props[p.name] = p.default_value
                else:
                    still_invalid.append(p)
            if still_invalid:
                sig = build_params_signature(name, cdef.params)
                for p in still_invalid:
                    push_validation_issue(
                        ctx,
                        name,
                        f"/{p.name}",
                        {
                            "code": "null-required" if p.name in props else "missing-required",
                            "signature": sig,
                        },
                    )
                return None

        if drop_component:
            return None

        el: dict[str, Any] = {
            "type": "element",
            "typeName": name,
            "props": props,
            "partial": ctx.partial,
            "hasDynamicProps": any(contains_dynamic_value(v) for v in props.values()),
        }
        if node.get("componentId"):
            el["componentId"] = node["componentId"]
        return el

    if is_runtime_expr(node):
        return materialize_expr(node, ctx)
    return node
