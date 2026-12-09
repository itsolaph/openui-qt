"""Built-in functions, action steps, and reserved calls for OpenUI Lang 1.0."""

from __future__ import annotations

import functools
import math
import unicodedata
from dataclasses import dataclass
from typing import Any, Callable

ACTION_STEPS = {
    "Run": "run",
    "ToAssistant": "continue_conversation",
    "OpenUrl": "open_url",
    "Set": "set",
    "Reset": "reset",
}

BUILTIN_ACTION_TYPE = {
    "ContinueConversation": "continue_conversation",
    "OpenUrl": "open_url",
}

RESERVED_CALLS = frozenset({"Query", "Mutation"})


def is_reserved_call(name: str) -> bool:
    return name in RESERVED_CALLS


def to_number(val: Any) -> int | float:
    if isinstance(val, bool):
        return 1 if val else 0
    if isinstance(val, (int, float)):
        return val
    if isinstance(val, str):
        s = val.strip()
        if not s:
            return 0
        try:
            f = float(s)
            if math.isnan(f):
                return 0
            return int(f) if f.is_integer() and "." not in s and "e" not in s.lower() else f
        except ValueError:
            return 0
    return 0


def js_str(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, float) and val.is_integer():
        return str(int(val))
    return str(val)


def js_loose_eq(a: Any, b: Any) -> bool:
    if a is None and b is None:
        return True
    if a is None or b is None:
        return False
    if type(a) is type(b):
        return a == b
    if isinstance(a, bool):
        return js_loose_eq(1 if a else 0, b)
    if isinstance(b, bool):
        return js_loose_eq(a, 1 if b else 0)
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if isinstance(a, (int, float)) and isinstance(b, str):
        s = b.strip()
        if s == "":
            return a == 0
        try:
            return a == float(s)
        except ValueError:
            return False
    if isinstance(a, str) and isinstance(b, (int, float)):
        return js_loose_eq(b, a)
    return a == b


def _resolve_field(obj: Any, path: str) -> Any:
    if not path or obj is None:
        return None
    if "." not in path:
        return obj.get(path) if isinstance(obj, dict) else None
    cur = obj
    for part in path.split("."):
        if cur is None or not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


def _is_numeric_value(v: Any) -> bool:
    if isinstance(v, bool):
        return False
    if isinstance(v, (int, float)):
        return not math.isnan(v)
    if isinstance(v, str) and v != "":
        try:
            return not math.isnan(float(v))
        except ValueError:
            return False
    return False


def _elementwise(value: Any, fn: Callable[[float], int | float]) -> Any:
    if isinstance(value, list):
        return [_elementwise(item, fn) for item in value]
    res = fn(float(to_number(value)))
    if isinstance(res, float) and res.is_integer():
        return int(res)
    return res


def _js_round(x: float) -> int:
    # JS Math.round rounds half towards +infinity (e.g. Math.round(-0.5) == 0, Math.round(0.5) == 1)
    return math.floor(x + 0.5)


def _strip_accents(s: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFD", s) if unicodedata.category(ch) != "Mn")


def _locale_compare(a: str, b: str) -> int:
    """Approximates JS String.prototype.localeCompare (UCA base letter -> accent -> case)."""
    ab, bb = _strip_accents(a).lower(), _strip_accents(b).lower()
    if ab != bb:
        return -1 if ab < bb else 1
    al, bl = a.lower(), b.lower()
    if al != bl:
        return -1 if al < bl else 1
    if a != b:
        # In en-US localeCompare, lowercase sorts before uppercase ('a' < 'A')
        return -1 if a > b else 1
    return 0


def _fn_count(args: dict[str, Any]) -> int:
    arr = args.get("array")
    return len(arr) if isinstance(arr, list) else 0


def _fn_first(args: dict[str, Any]) -> Any:
    arr = args.get("array")
    return arr[0] if isinstance(arr, list) and len(arr) > 0 else None


def _fn_last(args: dict[str, Any]) -> Any:
    arr = args.get("array")
    return arr[-1] if isinstance(arr, list) and len(arr) > 0 else None


def _fn_sum(args: dict[str, Any]) -> int | float:
    nums = args.get("numbers")
    if not isinstance(nums, list):
        return 0
    total = sum(to_number(x) for x in nums)
    return int(total) if isinstance(total, float) and total.is_integer() else total


def _fn_avg(args: dict[str, Any]) -> int | float:
    nums = args.get("numbers")
    if not isinstance(nums, list) or not nums:
        return 0
    total = sum(to_number(x) for x in nums) / len(nums)
    return int(total) if isinstance(total, float) and total.is_integer() else total


def _fn_min(args: dict[str, Any]) -> int | float:
    nums = args.get("numbers")
    if not isinstance(nums, list) or not nums:
        return 0
    vals = [to_number(x) for x in nums]
    return min(vals)


def _fn_max(args: dict[str, Any]) -> int | float:
    nums = args.get("numbers")
    if not isinstance(nums, list) or not nums:
        return 0
    vals = [to_number(x) for x in nums]
    return max(vals)


def _fn_sort(args: dict[str, Any]) -> Any:
    arr = args.get("array")
    if not isinstance(arr, list):
        return arr
    field = js_str(args.get("field"))
    desc = js_str(args.get("direction") or "asc") == "desc"

    def cmp(a: Any, b: Any) -> int:
        av = _resolve_field(a, field) if field else a
        bv = _resolve_field(b, field) if field else b
        if _is_numeric_value(av) and _is_numeric_value(bv):
            diff = to_number(av) - to_number(bv)
            c = -1 if diff < 0 else (1 if diff > 0 else 0)
        else:
            c = _locale_compare(js_str(av), js_str(bv))
        return -c if desc else c

    return sorted(arr, key=functools.cmp_to_key(cmp))


def _fn_filter(args: dict[str, Any]) -> list[Any]:
    arr = args.get("array")
    if not isinstance(arr, list):
        return []
    field = js_str(args.get("field"))
    op = js_str(args.get("operator") or "==")
    value = args.get("value")
    out = []
    for item in arr:
        v = _resolve_field(item, field) if field else item
        matched = False
        if op == "==":
            matched = js_loose_eq(v, value)
        elif op == "!=":
            matched = not js_loose_eq(v, value)
        elif op == ">":
            matched = to_number(v) > to_number(value)
        elif op == "<":
            matched = to_number(v) < to_number(value)
        elif op == ">=":
            matched = to_number(v) >= to_number(value)
        elif op == "<=":
            matched = to_number(v) <= to_number(value)
        elif op == "contains":
            matched = js_str(value) in js_str(v)
        if matched:
            out.append(item)
    return out


def _fn_round(args: dict[str, Any]) -> Any:
    d = to_number(args.get("decimals")) if args.get("decimals") is not None else 0
    factor = 10 ** d
    return _elementwise(args.get("number"), lambda n: _js_round(n * factor) / factor)


def _fn_abs(args: dict[str, Any]) -> Any:
    return _elementwise(args.get("number"), abs)


def _fn_floor(args: dict[str, Any]) -> Any:
    return _elementwise(args.get("number"), math.floor)


def _fn_ceil(args: dict[str, Any]) -> Any:
    return _elementwise(args.get("number"), math.ceil)


@dataclass(slots=True)
class ParamDef:
    name: str
    required: bool = False
    default_value: Any = None
    has_default: bool = False
    schema: Any = None


@dataclass(slots=True)
class CallDef:
    kind: str  # "function" | "action"
    params: list[ParamDef]
    builtin: bool = False
    lazy: bool = False


@dataclass(slots=True)
class BuiltinFn:
    name: str
    param_names: tuple[str, ...]
    fn: Callable[[dict[str, Any]], Any] | None = None
    lazy: bool = False


@dataclass(slots=True)
class BuiltinStep:
    name: str
    param_names: tuple[str, ...]
    step: Callable[[dict[str, Any]], dict[str, Any]] | None = None
    lazy: bool = False


def _step_to_assistant(args: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "type": ACTION_STEPS["ToAssistant"],
        "message": js_str(args.get("message")),
    }
    if args.get("context") is not None:
        out["context"] = args["context"]
    return out


def _step_open_url(args: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": ACTION_STEPS["OpenUrl"],
        "url": js_str(args.get("url")),
    }


BUILTINS: dict[str, BuiltinFn] = {
    b.name: b
    for b in [
        BuiltinFn("Count", ("array",), _fn_count),
        BuiltinFn("First", ("array",), _fn_first),
        BuiltinFn("Last", ("array",), _fn_last),
        BuiltinFn("Sum", ("numbers",), _fn_sum),
        BuiltinFn("Avg", ("numbers",), _fn_avg),
        BuiltinFn("Min", ("numbers",), _fn_min),
        BuiltinFn("Max", ("numbers",), _fn_max),
        BuiltinFn("Sort", ("array", "field", "direction"), _fn_sort),
        BuiltinFn("Filter", ("array", "field", "operator", "value"), _fn_filter),
        BuiltinFn("Round", ("number", "decimals"), _fn_round),
        BuiltinFn("Abs", ("number",), _fn_abs),
        BuiltinFn("Floor", ("number",), _fn_floor),
        BuiltinFn("Ceil", ("number",), _fn_ceil),
        BuiltinFn("Each", ("array", "varName", "template"), None, lazy=True),
    ]
}

BUILTIN_STEPS: dict[str, BuiltinStep] = {
    s.name: s
    for s in [
        BuiltinStep("Run", ("ref",), None, lazy=True),
        BuiltinStep("ToAssistant", ("message", "context"), _step_to_assistant),
        BuiltinStep("OpenUrl", ("url",), _step_open_url),
        BuiltinStep("Set", ("variable", "value"), None, lazy=True),
        BuiltinStep("Reset", ("variable",), None, lazy=True),
    ]
}

ACTION_DEF_NAMES = frozenset({"ActionExpression", "OpenUrl", "ToAssistant"})

BUILTIN_CALLS: dict[str, CallDef] = {
    **{
        b.name: CallDef(
            kind="function",
            params=[ParamDef(p) for p in b.param_names],
            builtin=True,
            lazy=b.lazy,
        )
        for b in BUILTINS.values()
    },
    **{
        s.name: CallDef(
            kind="action",
            params=[ParamDef(p) for p in s.param_names],
            builtin=True,
            lazy=s.lazy,
        )
        for s in BUILTIN_STEPS.values()
    },
    "Action": CallDef(
        kind="action",
        params=[ParamDef("steps", required=True)],
        builtin=True,
        lazy=True,
    ),
}


def is_builtin(name: str) -> bool:
    return name in BUILTIN_CALLS


def is_step(name: str, actions: dict[str, Any] | None = None) -> bool:
    cdef = BUILTIN_CALLS.get(name)
    if cdef is not None and cdef.kind == "action":
        return True
    return bool(actions and name in actions)
