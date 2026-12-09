"""AST and element-tree evaluator for OpenUI Lang 1.0."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from .ast_nodes import ASTNode, is_ast_node, is_element_node, to_literal_ast
from .builtins import (
    ACTION_STEPS,
    BUILTIN_CALLS,
    BUILTIN_STEPS,
    BUILTINS,
    ParamDef,
    is_step,
    js_loose_eq,
    js_str,
    to_number,
)
from .materialize import name_args
from .schema_validation import (
    INVALID,
    MaterializeCtx,
    get_schema_default,
    validate_schema_value,
)


def _js_truthy(val: Any) -> bool:
    if val is None or val is False:
        return False
    if val is True:
        return True
    if isinstance(val, (int, float)):
        return val != 0 and val == val  # false for 0 and NaN
    if isinstance(val, str):
        return len(val) > 0
    # In JS, arrays and objects (even empty [] or {}) are truthy!
    return True


@dataclass
class EvaluationContext:
    get_state: Callable[[str], Any]
    resolve_ref: Callable[[str], Any]
    extra_scope: dict[str, Any] | None = None
    functions: dict[str, dict[str, Any]] | None = None
    actions: dict[str, dict[str, Any]] | None = None
    report_error: Callable[[str], None] | None = None


@dataclass
class SchemaContext:
    """Maps component_name -> set of bindable prop names."""
    bindable_props: dict[str, set[str]] = field(default_factory=dict)

    def is_reactive(self, comp_name: str, prop_key: str) -> bool:
        return prop_key in self.bindable_props.get(comp_name, ())


# Track custom action step object IDs created by real @CustomAction(...) calls
_CUSTOM_STEP_IDS: set[int] = set()


def is_reactive_assign(value: Any) -> bool:
    return isinstance(value, dict) and value.get("__reactive") == "assign"


def is_action_plan(value: Any) -> bool:
    return isinstance(value, dict) and isinstance(value.get("steps"), list)


def own_steps(plan: dict[str, Any]) -> dict[str, Any]:
    steps = plan["steps"]
    filtered = [
        s
        for s in steps
        if not (isinstance(s, dict) and s.get("type") == "custom_action") or id(s) in _CUSTOM_STEP_IDS
    ]
    if len(filtered) == len(steps):
        return plan
    return {**plan, "steps": filtered}


def _flatten_plans(values: list[Any]) -> dict[str, Any]:
    steps: list[dict[str, Any]] = []
    for v in values:
        if is_action_plan(v):
            steps.extend(v["steps"])
        elif isinstance(v, dict) and "type" in v:
            steps.append(v)
    return own_steps({"steps": steps})


def _evaluate_args(
    node: ASTNode,
    ctx: EvaluationContext,
    params: list[ParamDef] | None = None,
) -> dict[str, Any]:
    if params is None:
        cdef = BUILTIN_CALLS.get(node["name"])
        params = cdef.params if cdef else []
    named = node.get("mappedProps") or name_args(node["args"], params)
    return {k: evaluate(v, ctx) for k, v in named.items()}


def _call_args(
    node: ASTNode,
    ctx: EvaluationContext,
    params_schema: dict[str, Any],
) -> dict[str, Any]:
    props = params_schema.get("properties") or {}
    required = set(params_schema.get("required") or ())
    pdefs = [ParamDef(name) for name in props.keys()]
    args = _evaluate_args(node, ctx, pdefs)
    for k in list(args.keys()):
        if args[k] is None and k not in required:
            del args[k]
    return args


def _check_value(
    value: Any,
    schema: Any,
    name: str,
    path: str,
    ctx: EvaluationContext,
    strict: bool = False,
) -> Any:
    mctx = MaterializeCtx(syms={}, cat=None, errors=[], unres=[], visited=set(), partial=False)
    checked = validate_schema_value(value, schema, name, path, mctx)
    if ctx.report_error:
        for e in mctx.errors:
            ctx.report_error(f"@{name}: {e['message']}")
    if strict and mctx.errors:
        return INVALID
    return checked


def _misses_required(args: dict[str, Any], params_schema: dict[str, Any]) -> bool:
    props = params_schema.get("properties") or {}
    for key in params_schema.get("required") or ():
        if args.get(key) is None:
            has_def, _ = get_schema_default(props.get(key))
            if not has_def:
                return True
    return False


def _call_function(
    name: str,
    fdef: dict[str, Any],
    node: ASTNode,
    ctx: EvaluationContext,
) -> Any:
    params_schema = fdef.get("params") or {}
    raw = _call_args(node, ctx, params_schema)
    if _misses_required(raw, params_schema):
        return None
    checked_args = _check_value(raw, params_schema, name, "", ctx)
    if checked_args is INVALID:
        return None
    fn = fdef.get("fn")
    if fn is None:
        return None
    try:
        res = fn(checked_args)
    except Exception as exc:
        if ctx.report_error:
            ctx.report_error(f"@{name} threw: {exc}")
        return None
    ret_schema = fdef.get("returns")
    if not ret_schema:
        return res
    checked = _check_value(res, ret_schema, name, "/returns", ctx)
    return None if checked is INVALID else checked


def _evaluate_lazy_step(name: str, args: list[ASTNode]) -> dict[str, Any] | None:
    if name == "Run":
        if args and args[0].get("k") == "RuntimeRef":
            return {
                "type": ACTION_STEPS["Run"],
                "statementId": args[0]["n"],
                "refType": args[0]["refType"],
            }
        return None
    if name == "Set":
        if len(args) >= 2 and args[0].get("k") == "StateRef":
            return {
                "type": ACTION_STEPS["Set"],
                "target": args[0]["n"],
                "valueAST": args[1],
            }
        return None
    if name == "Reset":
        targets = [a["n"] for a in args if a.get("k") == "StateRef"]
        if targets:
            return {"type": ACTION_STEPS["Reset"], "targets": targets}
        return None
    return None


def _evaluate_action_call(node: ASTNode, ctx: EvaluationContext) -> dict[str, Any]:
    name = node["name"]
    args = node["args"]
    if name == "Action":
        lst = evaluate(args[0], ctx) if args else []
        return _flatten_plans(lst if isinstance(lst, list) else [])
    sdef = BUILTIN_STEPS[name]
    step = sdef.step(_evaluate_args(node, ctx)) if sdef.step else _evaluate_lazy_step(name, args)
    return {"steps": [step] if step is not None else []}


def _substitute_ref(node: ASTNode, var_name: str, value: Any) -> ASTNode:
    k = node.get("k")
    if k == "Ref":
        return to_literal_ast(value) if node["n"] == var_name else node
    if k == "Member":
        obj = node["obj"]
        if is_ast_node(obj):
            sub_obj = _substitute_ref(obj, var_name, value)
            if sub_obj.get("k") == "Obj":
                for ek, ev in sub_obj["entries"]:
                    if ek == node["field"]:
                        return ev
            return {**node, "obj": sub_obj}
        return node
    if k == "Index":
        return {
            **node,
            "obj": _substitute_ref(node["obj"], var_name, value) if is_ast_node(node["obj"]) else node["obj"],
            "index": _substitute_ref(node["index"], var_name, value) if is_ast_node(node["index"]) else node["index"],
        }
    if k == "BinOp":
        return {
            **node,
            "left": _substitute_ref(node["left"], var_name, value),
            "right": _substitute_ref(node["right"], var_name, value),
        }
    if k == "UnaryOp":
        return {**node, "operand": _substitute_ref(node["operand"], var_name, value)}
    if k == "Ternary":
        return {
            **node,
            "cond": _substitute_ref(node["cond"], var_name, value),
            "then": _substitute_ref(node["then"], var_name, value),
            "else": _substitute_ref(node["else"], var_name, value),
        }
    if k == "Arr":
        return {**node, "els": [_substitute_ref(e, var_name, value) for e in node["els"]]}
    if k == "Obj":
        return {**node, "entries": [(ek, _substitute_ref(ev, var_name, value)) for ek, ev in node["entries"]]}
    if k == "Comp":
        res = {**node, "args": [_substitute_ref(a, var_name, value) for a in node["args"]]}
        if node.get("mappedProps"):
            res["mappedProps"] = {mk: _substitute_ref(mv, var_name, value) for mk, mv in node["mappedProps"].items()}
        return res
    if k == "Assign":
        return {**node, "value": _substitute_ref(node["value"], var_name, value)}
    return node


def _evaluate_lazy_builtin(
    name: str,
    args: list[ASTNode],
    ctx: EvaluationContext,
    schema_ctx: SchemaContext | None = None,
) -> Any:
    if name == "Each":
        if len(args) < 3:
            return []
        arr = evaluate(args[0], ctx)
        if not isinstance(arr, list):
            return []
        var_arg = args[1]
        if var_arg.get("k") == "Ref":
            var_name = var_arg["n"]
        elif var_arg.get("k") == "Str":
            var_name = var_arg["v"]
        else:
            return []
        template = args[2]
        out = []
        for item in arr:
            substituted = _substitute_ref(template, var_name, item)
            child_ctx = EvaluationContext(
                get_state=ctx.get_state,
                resolve_ref=lambda rname, _vn=var_name, _it=item, _orig=ctx.resolve_ref: (
                    _it if rname == _vn else _orig(rname)
                ),
                extra_scope=ctx.extra_scope,
                functions=ctx.functions,
                actions=ctx.actions,
                report_error=ctx.report_error,
            )
            res = evaluate(substituted, child_ctx, schema_ctx)
            if schema_ctx is not None and is_element_node(res):
                res = _evaluate_element_inline(res, child_ctx, schema_ctx)
            out.append(res)
        return out
    return None


def _evaluate_prop_core(
    value: Any,
    ctx: EvaluationContext,
    schema_ctx: SchemaContext | None,
    is_reactive: bool,
    recurse_element: Callable[[dict[str, Any]], dict[str, Any]],
    recurse: Callable[[Any, bool], Any],
) -> Any:
    res = _evaluate_prop_value(value, ctx, schema_ctx, is_reactive, recurse_element, recurse)
    return own_steps(res) if is_action_plan(res) else res


def _evaluate_prop_value(
    value: Any,
    ctx: EvaluationContext,
    schema_ctx: SchemaContext | None,
    is_reactive: bool,
    recurse_element: Callable[[dict[str, Any]], dict[str, Any]],
    recurse: Callable[[Any, bool], Any],
) -> Any:
    if value is None or not isinstance(value, (dict, list)):
        return value

    if is_reactive_assign(value):
        return value if is_reactive else ctx.get_state(value["target"])

    if is_ast_node(value):
        if value.get("k") == "StateRef" and is_reactive:
            return {
                "__reactive": "assign",
                "target": value["n"],
                "expr": {"k": "StateRef", "n": "$value"},
            }
        res = evaluate(value, ctx, schema_ctx)
        if is_element_node(res):
            return recurse_element(res)
        if isinstance(res, list):
            return [recurse_element(item) if is_element_node(item) else item for item in res]
        if is_reactive_assign(res) and not is_reactive:
            return ctx.get_state(res["target"])
        return res

    if isinstance(value, list):
        return [recurse(v, is_reactive) for v in value]

    if is_element_node(value):
        return recurse_element(value)

    if is_action_plan(value):
        return value

    if isinstance(value, dict):
        needs_eval = any(isinstance(v, (dict, list)) for v in value.values())
        if needs_eval:
            return {k: recurse(v, is_reactive) for k, v in value.items()}
    return value


def _evaluate_element_inline(
    el: dict[str, Any],
    ctx: EvaluationContext,
    schema_ctx: SchemaContext,
) -> dict[str, Any]:
    if el.get("hasDynamicProps") is False:
        return el
    evaluated: dict[str, Any] = {}
    for key, val in el["props"].items():
        reactive = schema_ctx.is_reactive(el["typeName"], key)
        evaluated[key] = _evaluate_prop_core(
            val,
            ctx,
            schema_ctx,
            reactive,
            lambda child: _evaluate_element_inline(child, ctx, schema_ctx),
            lambda v, r: _evaluate_prop_core(
                v,
                ctx,
                schema_ctx,
                r,
                lambda child: _evaluate_element_inline(child, ctx, schema_ctx),
                lambda v2, r2: _evaluate_prop_core(
                    v2,
                    ctx,
                    schema_ctx,
                    r2,
                    lambda child: _evaluate_element_inline(child, ctx, schema_ctx),
                    lambda v3, r3: v3,
                ),
            ),
        )
    return {**el, "props": evaluated}


def evaluate(
    node: ASTNode,
    ctx: EvaluationContext,
    schema_ctx: SchemaContext | None = None,
) -> Any:
    k = node.get("k")
    if k in ("Str", "Num", "Bool"):
        return node["v"]
    if k in ("Null", "Ph"):
        return None
    if k == "StateRef":
        if ctx.extra_scope is not None and node["n"] in ctx.extra_scope:
            return ctx.extra_scope[node["n"]]
        return ctx.get_state(node["n"])
    if k in ("Ref", "RuntimeRef"):
        return ctx.resolve_ref(node["n"])
    if k == "Arr":
        return [evaluate(el, ctx) for el in node["els"]]
    if k == "Obj":
        return {ek: evaluate(ev, ctx) for ek, ev in node["entries"]}

    if k == "Comp":
        name = node["name"]
        builtin = BUILTINS.get(name)
        if builtin is not None:
            if builtin.lazy:
                return _evaluate_lazy_builtin(name, node["args"], ctx, schema_ctx)
            return builtin.fn(_evaluate_args(node, ctx))  # type: ignore[misc]
        if is_step(name):
            return _evaluate_action_call(node, ctx)
        if ctx.functions and name in ctx.functions:
            return _call_function(name, ctx.functions[name], node, ctx)
        if ctx.actions and name in ctx.actions:
            adef = ctx.actions[name]
            params_schema = adef.get("params") or {}
            args = _call_args(node, ctx, params_schema)
            if _misses_required(args, params_schema):
                return {"steps": []}
            params = _check_value(args, params_schema, name, "", ctx, strict=True)
            if params is INVALID:
                return {"steps": []}
            step: dict[str, Any] = {
                "type": "custom_action",
                "name": name,
                "params": params,
            }
            _CUSTOM_STEP_IDS.add(id(step))
            return {"steps": [step]}

        mapped = node.get("mappedProps")
        if mapped is not None:
            props: dict[str, Any] = {}
            for key, val in mapped.items():
                if val.get("k") == "StateRef" and schema_ctx is not None and schema_ctx.is_reactive(name, key):
                    props[key] = {
                        "__reactive": "assign",
                        "target": val["n"],
                        "expr": {"k": "StateRef", "n": "$value"},
                    }
                elif val.get("k") == "StateRef":
                    props[key] = ctx.get_state(val["n"]) if schema_ctx is not None else val
                else:
                    props[key] = evaluate(val, ctx, schema_ctx)
            res: dict[str, Any] = {
                "type": "element",
                "typeName": name,
                "props": props,
                "partial": False,
                "hasDynamicProps": True,
            }
            if node.get("componentId"):
                res["componentId"] = node["componentId"]
            if schema_ctx is not None:
                for key, val in list(props.items()):
                    if is_element_node(val):
                        props[key] = _evaluate_element_inline(val, ctx, schema_ctx)
                    elif isinstance(val, list):
                        props[key] = [
                            _evaluate_element_inline(it, ctx, schema_ctx) if is_element_node(it) else it
                            for it in val
                        ]
            return res
        return None

    if k == "BinOp":
        op = node["op"]
        if op == "&&":
            left = evaluate(node["left"], ctx)
            return evaluate(node["right"], ctx) if _js_truthy(left) else left
        if op == "||":
            left = evaluate(node["left"], ctx)
            return left if _js_truthy(left) else evaluate(node["right"], ctx)

        left = evaluate(node["left"], ctx)
        right = evaluate(node["right"], ctx)
        if op == "+":
            if isinstance(left, str) or isinstance(right, str):
                return js_str(left) + js_str(right)
            total = to_number(left) + to_number(right)
            return int(total) if isinstance(total, float) and total.is_integer() else total
        if op == "-":
            val = to_number(left) - to_number(right)
            return int(val) if isinstance(val, float) and val.is_integer() else val
        if op == "*":
            val = to_number(left) * to_number(right)
            return int(val) if isinstance(val, float) and val.is_integer() else val
        if op == "/":
            r = to_number(right)
            if r == 0:
                return 0
            val = to_number(left) / r
            return int(val) if isinstance(val, float) and val.is_integer() else val
        if op == "%":
            r = to_number(right)
            if r == 0:
                return 0
            val = to_number(left) % r
            return int(val) if isinstance(val, float) and val.is_integer() else val
        if op == "==":
            return js_loose_eq(left, right)
        if op == "!=":
            return not js_loose_eq(left, right)
        if op == ">":
            return to_number(left) > to_number(right)
        if op == "<":
            return to_number(left) < to_number(right)
        if op == ">=":
            return to_number(left) >= to_number(right)
        if op == "<=":
            return to_number(left) <= to_number(right)
        return None

    if k == "UnaryOp":
        if node["op"] == "!":
            return not _js_truthy(evaluate(node["operand"], ctx))
        if node["op"] == "-":
            val = -to_number(evaluate(node["operand"], ctx))
            return int(val) if isinstance(val, float) and val.is_integer() else val
        return None

    if k == "Ternary":
        cond = evaluate(node["cond"], ctx)
        return evaluate(node["then"], ctx) if _js_truthy(cond) else evaluate(node["else"], ctx)

    if k == "Member":
        obj = evaluate(node["obj"], ctx)
        if obj is None:
            return None
        fld = node["field"]
        if isinstance(obj, list):
            if fld == "length":
                return len(obj)
            out = []
            for item in obj:
                if isinstance(item, dict):
                    out.append(item.get(fld))
                elif isinstance(item, list) and fld.isdigit():
                    idx = int(fld)
                    out.append(item[idx] if 0 <= idx < len(item) else None)
                else:
                    out.append(None)
            return out
        if isinstance(obj, dict):
            return obj.get(fld)
        return None

    if k == "Index":
        obj = evaluate(node["obj"], ctx)
        idx = evaluate(node["index"], ctx)
        if obj is None or idx is None:
            return None
        if isinstance(obj, list):
            i = int(to_number(idx))
            return obj[i] if 0 <= i < len(obj) else None
        if isinstance(obj, dict):
            return obj.get(js_str(idx))
        return None

    if k == "Assign":
        return {"__reactive": "assign", "target": node["target"], "expr": node["value"]}

    return None


def evaluate_element_props(
    el: dict[str, Any],
    ctx: EvaluationContext,
    schema_ctx: SchemaContext,
    errors: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    if el.get("hasDynamicProps") is False:
        return el

    evaluated: dict[str, Any] = {}
    current_key = [""]

    def _report(msg: str) -> None:
        if errors is not None:
            errors.append({
                "source": "runtime",
                "code": "runtime-error",
                "component": el["typeName"],
                "statementId": el.get("statementId"),
                "message": f'Evaluating prop "{current_key[0]}" on {el["typeName"]} failed: {msg}',
                "hint": f'Check the expression used for prop "{current_key[0]}"',
            })

    prop_ctx = (
        EvaluationContext(
            get_state=ctx.get_state,
            resolve_ref=ctx.resolve_ref,
            extra_scope=ctx.extra_scope,
            functions=ctx.functions,
            actions=ctx.actions,
            report_error=_report,
        )
        if (ctx.functions or ctx.actions)
        else ctx
    )

    def _eval_prop(val: Any, reactive: bool) -> Any:
        return _evaluate_prop_core(
            val,
            prop_ctx,
            schema_ctx,
            reactive,
            lambda child: evaluate_element_props(child, ctx, schema_ctx, errors),
            _eval_prop,
        )

    for prop_key, val in el["props"].items():
        current_key[0] = prop_key
        reactive = schema_ctx.is_reactive(el["typeName"], prop_key)
        try:
            evaluated[prop_key] = _eval_prop(val, reactive)
        except Exception as exc:
            evaluated[prop_key] = val
            _report(str(exc))

    return {**el, "props": evaluated}


def evaluate_root(
    result: Any,
    ctx: EvaluationContext,
    schema_ctx: SchemaContext,
    errors: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    if result.root is not None:
        return evaluate_element_props(result.root, ctx, schema_ctx, errors)
    if result.root_expression is None:
        return None
    val = evaluate(result.root_expression, ctx, schema_ctx)
    if is_element_node(val):
        return evaluate_element_props(val, ctx, schema_ctx, errors)
    if errors is not None:
        errors.append({
            "source": "runtime",
            "code": "no-root",
            "statementId": "root",
            "message": "root does not evaluate to a component",
        })
    return None
