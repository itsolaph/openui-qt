"""Form field validation rules for OpenUI Lang 1.0."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import urlparse

_NUMERIC_RULES = frozenset({"min", "max", "minLength", "maxLength"})
_EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


@dataclass(slots=True)
class ParsedRule:
    type: str
    arg: int | float | str | None = None


def parse_rule(rule: str) -> ParsedRule:
    if ":" not in rule:
        return ParsedRule(type=rule)
    rtype, raw_arg = rule.split(":", 1)
    if rtype in _NUMERIC_RULES:
        try:
            f = float(raw_arg)
            if not math.isnan(f):
                return ParsedRule(type=rtype, arg=int(f) if f.is_integer() and "." not in raw_arg else f)
        except ValueError:
            pass
    return ParsedRule(type=rtype, arg=raw_arg)


def parse_rules(rules: Any) -> list[ParsedRule]:
    if not isinstance(rules, list):
        return []
    return [parse_rule(r) for r in rules if isinstance(r, str)]


def parse_structured_rules(rules: Any) -> list[ParsedRule]:
    if not isinstance(rules, dict):
        return []
    out: list[ParsedRule] = []
    for key, val in rules.items():
        if val is False or val is None:
            continue
        if val is True:
            out.append(ParsedRule(type=key))
        else:
            out.append(ParsedRule(type=key, arg=val))
    return out


def _is_empty(value: Any) -> bool:
    if value is None or value == "":
        return True
    if isinstance(value, list) and len(value) == 0:
        return True
    if isinstance(value, dict) and "value" in value:
        return _is_empty(value["value"])
    if isinstance(value, dict) and len(value) == 0:
        return True
    return False


def _v_required(value: Any, _arg: Any = None) -> str | None:
    if _is_empty(value):
        return "This field is required"
    if isinstance(value, dict):
        vals = list(value.values())
        if vals and all(isinstance(v, bool) for v in vals) and not any(vals):
            return "At least one option is required"
    return None


def _v_email(value: Any, _arg: Any = None) -> str | None:
    if _is_empty(value):
        return None
    if not isinstance(value, str):
        return "Please enter a valid email"
    return None if _EMAIL_RE.match(value) else "Please enter a valid email"


def _v_url(value: Any, _arg: Any = None) -> str | None:
    if _is_empty(value):
        return None
    if not isinstance(value, str):
        return "Please enter a valid URL"
    try:
        parsed = urlparse(value)
        if parsed.scheme and (parsed.netloc or parsed.path):
            # Reject spaces or bare schemes without proper authority for http/https
            if parsed.scheme in ("http", "https") and not parsed.netloc:
                return "Please enter a valid URL"
            if any(ch.isspace() for ch in value):
                return "Please enter a valid URL"
            return None
        return "Please enter a valid URL"
    except Exception:
        return "Please enter a valid URL"


def _v_numeric(value: Any, _arg: Any = None) -> str | None:
    if _is_empty(value):
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool) and not math.isnan(value):
        return None
    if isinstance(value, str) and value.strip() != "":
        # JS parseFloat accepts leading number like "12px" — match JS behavior carefully
        m = re.match(r"^\s*[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?", value)
        if m:
            return None
    return "Must be a number"


def _extract_float(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return None if math.isnan(value) else float(value)
    if isinstance(value, str):
        m = re.match(r"^\s*[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?", value)
        if m:
            try:
                return float(m.group(0))
            except ValueError:
                return None
    return None


def _v_min(value: Any, arg: Any = None) -> str | None:
    if _is_empty(value):
        return None
    n = _extract_float(value)
    if n is None:
        return None
    m = float(arg)
    return None if n >= m else f"Must be at least {arg}"


def _v_max(value: Any, arg: Any = None) -> str | None:
    if _is_empty(value):
        return None
    n = _extract_float(value)
    if n is None:
        return None
    m = float(arg)
    return None if n <= m else f"Must be no more than {arg}"


def _v_min_length(value: Any, arg: Any = None) -> str | None:
    if _is_empty(value):
        return None
    if not isinstance(value, str):
        return None
    m = int(arg)
    return None if len(value) >= m else f"Must be at least {m} characters"


def _v_max_length(value: Any, arg: Any = None) -> str | None:
    if _is_empty(value):
        return None
    if not isinstance(value, str):
        return None
    m = int(arg)
    return None if len(value) <= m else f"Must be no more than {m} characters"


def _v_pattern(value: Any, arg: Any = None) -> str | None:
    if _is_empty(value):
        return None
    if not isinstance(value, str) or not isinstance(arg, str):
        return None
    try:
        return None if re.search(arg, value) else "Invalid format"
    except re.error:
        return None


BUILT_IN_VALIDATORS: dict[str, Callable[[Any, Any], str | None]] = {
    "required": _v_required,
    "email": _v_email,
    "url": _v_url,
    "numeric": _v_numeric,
    "min": _v_min,
    "max": _v_max,
    "minLength": _v_min_length,
    "maxLength": _v_max_length,
    "pattern": _v_pattern,
}


def validate(
    value: Any,
    rules: list[ParsedRule],
    custom_validators: dict[str, Callable[[Any, Any], str | None]] | None = None,
) -> str | None:
    for rule in rules:
        fn = (custom_validators or {}).get(rule.type) or BUILT_IN_VALIDATORS.get(rule.type)
        if fn is None:
            continue
        err = fn(value, rule.arg)
        if err:
            return err
    return None
