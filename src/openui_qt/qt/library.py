"""Component library schema, reactive bindings, and prompt generator for openui-qt."""

from __future__ import annotations

from typing import Any


def build_default_library_schema() -> dict[str, Any]:
    """Return a rich OpenUI Lang 1.0 JSON Schema covering standard UI + chart + form components."""
    any_comp = {"anyOf": [{"$ref": f"#/$defs/{name}"} for name in _COMPONENT_NAMES]}
    return {
        "properties": {name: {"$ref": f"#/$defs/{name}"} for name in _COMPONENT_NAMES},
        "$defs": {
            "ActionExpression": {
                "anyOf": [
                    {"type": "object", "properties": {"type": {"const": "open_url"}, "url": {"type": "string"}}, "required": ["type", "url"]},
                    {"type": "object", "properties": {"type": {"const": "continue_conversation"}, "context": {}}, "required": ["type"]},
                    {"type": "object", "properties": {"type": {"type": "string"}, "params": {"type": "object"}}, "required": ["type"]},
                ]
            },
            "Stack": {
                "type": "object",
                "properties": {
                    "children": {"type": "array", "items": any_comp},
                    "direction": {"type": "string", "enum": ["column", "row"], "default": "column"},
                    "gap": {"type": "string", "enum": ["none", "xs", "s", "m", "l", "xl"], "default": "m"},
                    "align": {"type": "string", "enum": ["start", "center", "end", "stretch"]},
                    "justify": {"type": "string", "enum": ["start", "center", "end", "between"]},
                    "wrap": {"type": "boolean"},
                },
                "required": ["children"],
            },
            "Card": {
                "type": "object",
                "properties": {
                    "children": {"type": "array", "items": any_comp},
                    "variant": {"type": "string", "enum": ["card", "sunk", "clear", "elevated", "accent"], "default": "card"},
                    "direction": {"type": "string", "enum": ["column", "row"], "default": "column"},
                    "gap": {"type": "string", "enum": ["none", "xs", "s", "m", "l", "xl"], "default": "m"},
                },
                "required": ["children"],
            },
            "CardHeader": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "subtitle": {"type": "string"},
                },
                "required": ["title"],
            },
            "Header": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "subtitle": {"type": "string"},
                },
                "required": ["title"],
            },
            "TextContent": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "size": {"type": "string", "enum": ["small", "default", "large", "large-heavy", "heavy"], "default": "default"},
                },
                "required": ["text"],
            },
            "Badge": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "variant": {"type": "string", "enum": ["neutral", "info", "success", "warning", "danger"], "default": "neutral"},
                },
                "required": ["text"],
            },
            "Metric": {
                "type": "object",
                "properties": {
                    "label": {"type": "string"},
                    "value": {},
                    "delta": {"type": "string"},
                    "trend": {"type": "string", "enum": ["up", "down", "neutral"]},
                },
                "required": ["label", "value"],
            },
            "Stat": {
                "type": "object",
                "properties": {
                    "label": {"type": "string"},
                    "value": {},
                    "delta": {"type": "string"},
                },
                "required": ["label", "value"],
            },
            "Callout": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "description": {"type": "string"},
                    "variant": {"type": "string", "enum": ["info", "success", "warning", "danger"], "default": "info"},
                },
                "required": ["title"],
            },
            "Divider": {
                "type": "object",
                "properties": {
                    "label": {"type": "string"},
                },
            },
            "Progress": {
                "type": "object",
                "properties": {
                    "value": {"type": "number"},
                    "max": {"type": "number", "default": 100},
                    "label": {"type": "string"},
                },
                "required": ["value"],
            },
            "CodeBlock": {
                "type": "object",
                "properties": {
                    "code": {"type": "string"},
                    "language": {"type": "string"},
                },
                "required": ["code"],
            },
            "Table": {
                "type": "object",
                "properties": {
                    "columns": {"type": "array", "items": {"$ref": "#/$defs/Col"}},
                    "title": {"type": "string"},
                },
                "required": ["columns"],
            },
            "Col": {
                "type": "object",
                "properties": {
                    "label": {"type": "string"},
                    "data": {"type": "array"},
                    "type": {"type": "string", "enum": ["string", "number", "action", "badge"], "default": "string"},
                },
                "required": ["label", "data"],
            },
            "BarChart": {
                "type": "object",
                "properties": {
                    "labels": {"type": "array"},
                    "series": {"type": "array"},
                    "variant": {"type": "string", "enum": ["grouped", "stacked", "horizontal"], "default": "grouped"},
                    "xLabel": {"type": "string"},
                    "yLabel": {"type": "string"},
                    "height": {"type": "number", "default": 220},
                },
                "required": ["labels", "series"],
            },
            "LineChart": {
                "type": "object",
                "properties": {
                    "labels": {"type": "array"},
                    "series": {"type": "array"},
                    "xLabel": {"type": "string"},
                    "yLabel": {"type": "string"},
                    "height": {"type": "number", "default": 220},
                },
                "required": ["labels", "series"],
            },
            "PieChart": {
                "type": "object",
                "properties": {
                    "slices": {"type": "array"},
                    "height": {"type": "number", "default": 220},
                },
                "required": ["slices"],
            },
            "Tabs": {
                "type": "object",
                "properties": {
                    "items": {"type": "array", "items": {"$ref": "#/$defs/TabItem"}},
                    "active": {},
                },
                "required": ["items"],
            },
            "TabItem": {
                "type": "object",
                "properties": {
                    "value": {"type": "string"},
                    "trigger": {"type": "string"},
                    "content": {"type": "array", "items": any_comp},
                },
                "required": ["value", "trigger", "content"],
            },
            "Form": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "buttons": {},
                    "fields": {"type": "array", "items": any_comp},
                },
                "required": ["name"],
            },
            "FormControl": {
                "type": "object",
                "properties": {
                    "label": {"type": "string"},
                    "input": any_comp,
                    "hint": {"type": "string"},
                },
                "required": ["label", "input"],
            },
            "Input": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "placeholder": {"type": "string"},
                    "type": {"type": "string", "enum": ["text", "email", "password", "number", "url"], "default": "text"},
                    "rules": {"type": "object"},
                    "value": {},
                },
                "required": ["name"],
            },
            "TextArea": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "placeholder": {"type": "string"},
                    "rows": {"type": "number", "default": 3},
                    "value": {},
                },
                "required": ["name"],
            },
            "Select": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "items": {"type": "array", "items": {"$ref": "#/$defs/SelectItem"}},
                    "placeholder": {"type": "string"},
                    "rules": {"type": "object"},
                    "value": {},
                },
                "required": ["name", "items"],
            },
            "SelectItem": {
                "type": "object",
                "properties": {
                    "value": {"type": "string"},
                    "label": {"type": "string"},
                },
                "required": ["value", "label"],
            },
            "Slider": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "min": {"type": "number", "default": 0},
                    "max": {"type": "number", "default": 100},
                    "step": {"type": "number", "default": 1},
                    "value": {},
                    "label": {"type": "string"},
                },
                "required": ["name"],
            },
            "Switch": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "label": {"type": "string"},
                    "value": {},
                },
                "required": ["name"],
            },
            "Button": {
                "type": "object",
                "properties": {
                    "label": {"type": "string"},
                    "action": {"$ref": "#/$defs/ActionExpression"},
                    "variant": {"type": "string", "enum": ["primary", "secondary", "tertiary", "danger"], "default": "primary"},
                    "type": {"type": "string", "enum": ["normal", "submit", "reset"], "default": "normal"},
                    "size": {"type": "string", "enum": ["small", "medium", "large"], "default": "medium"},
                },
                "required": ["label"],
            },
            "Buttons": {
                "type": "object",
                "properties": {
                    "buttons": {"type": "array", "items": {"$ref": "#/$defs/Button"}},
                    "direction": {"type": "string", "enum": ["row", "column"], "default": "row"},
                },
                "required": ["buttons"],
            },
            "List": {
                "type": "object",
                "properties": {
                    "items": {"type": "array", "items": any_comp},
                },
                "required": ["items"],
            },
            "ListItem": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "subtitle": {"type": "string"},
                    "badge": {"type": "string"},
                    "action": {"$ref": "#/$defs/ActionExpression"},
                },
                "required": ["title"],
            },
        },
        "functions": {
            "Upper": {
                "description": "Convert text to uppercase",
                "params": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
                "returns": {"type": "string"},
            },
            "FormatCurrency": {
                "description": "Format a number as USD currency",
                "params": {"type": "object", "properties": {"amount": {"type": "number"}}, "required": ["amount"]},
                "returns": {"type": "string"},
            },
        },
        "actions": {
            "CopyToClipboard": {
                "description": "Copy text to the OS clipboard",
                "params": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
            },
        },
    }


_COMPONENT_NAMES = (
    "Stack",
    "Card",
    "CardHeader",
    "Header",
    "TextContent",
    "Badge",
    "Metric",
    "Stat",
    "Callout",
    "Divider",
    "Progress",
    "CodeBlock",
    "Table",
    "Col",
    "BarChart",
    "LineChart",
    "PieChart",
    "Tabs",
    "TabItem",
    "Form",
    "FormControl",
    "Input",
    "TextArea",
    "Select",
    "SelectItem",
    "Slider",
    "Switch",
    "Button",
    "Buttons",
    "List",
    "ListItem",
)

DEFAULT_BINDABLE_PROPS: dict[str, set[str]] = {
    "Input": {"value"},
    "TextArea": {"value"},
    "Select": {"value"},
    "Slider": {"value"},
    "Switch": {"value"},
    "Tabs": {"active"},
}

DEFAULT_FUNCTIONS: dict[str, dict[str, Any]] = {
    "Upper": {
        "params": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
        "returns": {"type": "string"},
        "fn": lambda args: str(args.get("text") or "").upper(),
    },
    "FormatCurrency": {
        "params": {"type": "object", "properties": {"amount": {"type": "number"}}, "required": ["amount"]},
        "returns": {"type": "string"},
        "fn": lambda args: f"${float(args.get('amount') or 0):,.2f}",
    },
}


def generate_system_prompt(schema: dict[str, Any] | None = None, root_name: str = "Stack") -> str:
    """Generate a concise OpenUI Lang 1.0 system prompt from a library schema."""
    s = schema or build_default_library_schema()
    defs = s.get("$defs") or {}
    lines = [
        "Respond ONLY with OpenUI Lang 1.0 statements (one `id = Expression` per line).",
        f"Start with `root = {root_name}(...)`. Forward references are allowed.",
        "Use `$var = default` for reactive state, `@Set($var, expr)` / `@Reset($var)` / `@ToAssistant(msg)` / `@OpenUrl(url)` for actions,",
        "and `@Filter`, `@Sort`, `@Sum`, `@Avg`, `@Count`, `@Min`, `@Max`, `@Round`, `@Each` for reactive data transforms.",
        "",
        "Available components (positional arguments):",
    ]
    for name in _COMPONENT_NAMES:
        defn = defs.get(name)
        if not defn:
            continue
        props = defn.get("properties") or {}
        req = set(defn.get("required") or ())
        sig = ", ".join(f"{k}" if k in req else f"{k}?" for k in props.keys())
        lines.append(f"- {name}({sig})")
    return "\n".join(lines)
