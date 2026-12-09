"""Official OpenUI Lang 1.0 Conformance Suite (59 Level-1 + all Level-2 Interactions + Every-Prefix Chaos)."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any

import pytest

from openui_qt.lang import (
    EvaluationContext,
    OpenUIRuntime,
    SchemaContext,
    Store,
    create_parser,
    create_streaming_parser,
    evaluate,
    evaluate_root,
    json_to_openui,
    merge_statements,
    parse_structured_rules,
    resolve_state_field,
    validate,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures_1_0"
SPEC = json.loads((FIXTURES_DIR / "library.json").read_text(encoding="utf-8"))
SCHEMA = SPEC["schema"]
ROOT_NAME = SPEC["root"]

BINDABLE_PROPS: dict[str, set[str]] = {
    name: set(re.findall(r"(\w+)\??: \$binding<", comp["signature"]))
    for name, comp in SPEC["components"].items()
}
SCHEMA_CTX = SchemaContext(bindable_props=BINDABLE_PROPS)

FUNCTIONS = {
    name: {
        **fdef,
        "fn": (lambda args: str(args.get("text") or "").upper()) if name == "Upper" else None,
    }
    for name, fdef in (SCHEMA.get("functions") or {}).items()
}
ACTION_PARAMS = {
    name: list((adef.get("params") or {}).get("properties", {}).keys())
    for name, adef in (SCHEMA.get("actions") or {}).items()
}


def _json_norm(v: Any) -> Any:
    return json.loads(json.dumps(v))


def _same(a: Any, b: Any) -> bool:
    return _json_norm(a) == _json_norm(b)


def _summarize_action(step: dict[str, Any], ev) -> dict[str, Any]:
    t = step.get("type")
    if t == "continue_conversation":
        ctx = step.get("context")
        return {
            "action": "ToAssistant",
            "args": [step["message"]] if ctx is None else [step["message"], ctx],
        }
    if t == "open_url":
        return {"action": "OpenUrl", "args": [step["url"]]}
    if t == "set":
        val = ev(step["valueAST"]) if step.get("valueAST") is not None else None
        return {"action": "Set", "args": [step["target"], val]}
    if t == "reset":
        return {"action": "Reset", "args": step["targets"]}
    if t == "run":
        return {"action": "Run", "args": [step["statementId"]]}
    params = step.get("params") or {}
    keys = ACTION_PARAMS.get(step["name"], list(params.keys()))
    return {"action": step["name"], "args": [_summarize(params.get(k), ev) for k in keys]}


def _summarize(v: Any, ev) -> Any:
    if v is None or not isinstance(v, (dict, list)):
        return v
    if isinstance(v, list):
        return [_summarize(x, ev) for x in v]
    if v.get("type") == "element":
        props = {}
        for k, pv in v["props"].items():
            s = _summarize(pv, ev)
            if s is not None:
                props[k] = s
        return {"type": v["typeName"], "props": props}
    if isinstance(v.get("steps"), list):
        return {"actions": [_summarize_action(s, ev) for s in v["steps"]]}
    if v.get("__reactive") == "assign":
        return {"$binding": v["target"]}
    return {k: _summarize(pv, ev) for k, pv in v.items()}


def _evaluate_result(result) -> dict[str, Any]:
    store = Store()
    store.initialize(result.state_declarations or {}, {})

    def _resolve_ref(name: str) -> Any:
        for q in result.query_statements:
            if q["statementId"] == name:
                return evaluate(q["defaultsAST"], ctx) if q.get("defaultsAST") else None
        for m in result.mutation_statements:
            if m["statementId"] == name:
                return {"status": "idle", "data": None, "error": None}
        return None

    ctx = EvaluationContext(
        get_state=lambda name: store.get(name),
        resolve_ref=_resolve_ref,
        functions=FUNCTIONS,
        actions=SCHEMA.get("actions"),
    )
    runtime_errors: list[dict[str, Any]] = []
    tree = evaluate_root(result, ctx, SCHEMA_CTX, runtime_errors)
    error_objects = [
        {"source": "parser", **e, "path": e["path"] or None} for e in result.meta.errors
    ] + runtime_errors
    return {
        "tree": tree,
        "root": _summarize(tree, lambda ast: evaluate(ast, ctx)),
        "errors": [{"code": e["code"], "statementId": e.get("statementId")} for e in error_objects],
        "errorObjects": error_objects,
        "unresolved": result.meta.unresolved,
        "orphans": result.meta.orphaned,
        "incomplete": result.meta.incomplete,
        "state": _json_norm(result.state_declarations or {}),
    }


def _claims(expected: list[dict[str, Any]], actual: list[dict[str, Any]]) -> bool:
    pool = list(actual)
    for exp in sorted(expected, key=lambda x: len(x), reverse=True):
        idx = next(
            (
                i
                for i, act in enumerate(pool)
                if all(_same(v, act.get(k)) for k, v in exp.items())
            ),
            -1,
        )
        if idx == -1:
            return False
        pool.pop(idx)
    return True


def _check_case(case_id: str, expected: dict[str, Any], result, statements: list[str] | None = None) -> list[str]:
    actual = _evaluate_result(result)
    actual["statements"] = statements
    optional = {"state", "statements", "errorObjects"}
    comparators = {
        "root": _same,
        "errors": lambda w, g: len(w) == len(g) and _claims(w, g),
        "unresolved": lambda w, g: _same(sorted(set(w)), sorted(set(g))),
        "orphans": lambda w, g: _same(sorted(set(w)), sorted(set(g))),
        "incomplete": _same,
        "state": _same,
        "statements": _same,
        "errorObjects": lambda w, g: _claims(w, g),
    }
    diffs = []
    for k, ok_fn in comparators.items():
        if k in expected or k not in optional:
            if not ok_fn(expected.get(k), actual.get(k)):
                diffs.append(f"{k}: expected {json.dumps(expected.get(k))}, got {json.dumps(actual.get(k))}")

    if "-roundtrip-" in case_id and actual["tree"] is not None:
        text = json_to_openui(actual["tree"], SCHEMA)
        again = _evaluate_result(create_parser(SCHEMA, ROOT_NAME).parse(text))["root"]
        if not _same(again, expected["root"]):
            diffs.append(f"roundtrip: {text!r} parsed to {json.dumps(again)}")
    return diffs


def _discover_cases() -> list[tuple[str, Path]]:
    cases = []
    for area in sorted(p for p in FIXTURES_DIR.iterdir() if p.is_dir()):
        for case_dir in sorted(p for p in area.iterdir() if p.is_dir()):
            cases.append((f"{area.name}/{case_dir.name}", case_dir))
    return cases


ALL_CASES = _discover_cases()
INTERACTION_CASES = [(cid, cdir) for cid, cdir in ALL_CASES if (cdir / "interactions.json").exists()]


@pytest.mark.parametrize("case_id,case_dir", ALL_CASES, ids=[c[0] for c in ALL_CASES])
def test_conformance_level1(case_id: str, case_dir: Path) -> None:
    if (case_dir / "validation.json").exists():
        data = json.loads((case_dir / "validation.json").read_text(encoding="utf-8"))
        diffs = []
        for i, c in enumerate(data["cases"]):
            err = validate(c["value"], parse_structured_rules(c["rules"]))
            if (err is None) != c["valid"]:
                diffs.append(f"case {i} {c}: got {err!r}")
        assert not diffs, "\n".join(diffs)
        return

    expected = json.loads((case_dir / "expected.json").read_text(encoding="utf-8"))
    parser = create_parser(SCHEMA, ROOT_NAME)

    if (case_dir / "chunks.json").exists():
        chunks = json.loads((case_dir / "chunks.json").read_text(encoding="utf-8"))
        sp = create_streaming_parser(SCHEMA, ROOT_NAME)
        for i, chunk in enumerate(chunks):
            sp.push(chunk, complete=(i == len(chunks) - 1))
        diffs = [f"streamed {d}" for d in _check_case(case_id, expected, sp.get_result(complete=True))]
        diffs += [f"batch {d}" for d in _check_case(case_id, expected, parser.parse("".join(chunks)))]
        assert not diffs, "\n".join(diffs)
        return

    input_oui = (case_dir / "input.oui").read_text(encoding="utf-8")
    if (case_dir / "patch.oui").exists():
        patch_oui = (case_dir / "patch.oui").read_text(encoding="utf-8")
        merged = merge_statements(input_oui, patch_oui)
        stmts = [m.group(1) for line in merged.split("\n") if (m := re.match(r"^(\$?\w+)\s*=(?!=)", line))]
        diffs = _check_case(case_id, expected, parser.parse(merged), stmts)
        assert not diffs, "\n".join(diffs)
        return

    diffs = _check_case(case_id, expected, parser.parse(input_oui))
    assert not diffs, "\n".join(diffs)


def _collect_handlers(rt: OpenUIRuntime, root: dict[str, Any] | None):
    clicks: dict[str, Any] = {}
    inputs: dict[str, Any] = {}

    def visit(val: Any, form_name: str | None) -> None:
        if isinstance(val, list):
            for item in val:
                visit(item, form_name)
            return
        if not isinstance(val, dict) or val.get("type") != "element":
            return
        p = val["props"]
        sid = val.get("statementId")
        tname = val["typeName"]
        if tname == "Form":
            visit(p.get("children"), p.get("name"))
            return
        if tname == "Input" and sid:
            field = resolve_state_field(
                p.get("name", ""),
                p.get("value"),
                rt.store,
                rt.make_eval_context(),
                lambda fn: rt.get_field_value(form_name, fn),
                lambda fn, nxt: rt.set_field_value(form_name, None, fn, nxt),
            )
            inputs[sid] = (
                (lambda text, _f=field: _f.set_value(text))
                if field.is_reactive
                else (lambda text, _fn=form_name, _n=p.get("name", ""): rt.set_field_value(_fn, "input", _n, text))
            )
            return
        if tname == "Button" and sid:
            clicks[sid] = lambda _lbl=p.get("label", ""), _fn=form_name, _act=p.get("action"): rt.trigger_action(
                _lbl, _fn, _act
            )
            return
        for pv in p.values():
            visit(pv, form_name)

    visit(root, None)
    return clicks, inputs


@pytest.mark.parametrize("case_id,case_dir", INTERACTION_CASES, ids=[c[0] for c in INTERACTION_CASES])
def test_conformance_level2_interactions(case_id: str, case_dir: Path) -> None:
    program = (case_dir / "input.oui").read_text(encoding="utf-8")
    spec_inter = json.loads((case_dir / "interactions.json").read_text(encoding="utf-8"))
    steps = spec_inter["interactions"]
    expected = spec_inter["expected"]

    async def _run() -> list[str]:
        events: list[dict[str, Any]] = []
        tool_calls: list[dict[str, Any]] = []
        tools: dict[str, Any] = {}

        def set_tool(name: str, result: Any) -> None:
            async def _call(args: dict[str, Any]) -> Any:
                tool_calls.append({"tool": name, "args": _json_norm(args)})
                return _json_norm(result)

            tools[name] = _call

        idx = 0
        while idx < len(steps) and "tool" in steps[idx]:
            set_tool(steps[idx]["tool"], steps[idx]["result"])
            idx += 1

        rt = OpenUIRuntime(
            SCHEMA,
            ROOT_NAME,
            bindable_props=BINDABLE_PROPS,
            functions=FUNCTIONS,
            tool_provider=tools,
            on_action=lambda ev: events.append(ev),
        )
        diffs: list[str] = []
        try:
            rt.set_text(program, complete=True)
            await rt.query_manager.settle()
            while idx < len(steps):
                s = steps[idx]
                idx += 1
                if "tool" in s:
                    set_tool(s["tool"], s["result"])
                    continue
                clicks, inputs = _collect_handlers(rt, rt.tree)
                if "type" in s:
                    sid, text = s["type"]
                    fn = inputs.get(sid)
                    if fn is None:
                        diffs.append(f"step {idx - 1}: nothing rendered for {sid}")
                        break
                    fn(text)
                else:
                    sid = s["click"]
                    fn = clicks.get(sid)
                    if fn is None:
                        diffs.append(f"step {idx - 1}: nothing rendered for {sid}")
                        break
                    await fn()
                await rt.query_manager.settle()

            want = expected.get("events") or []
            events_ok = len(want) == len(events) and all(
                all(_same(v, events[k].get(ek)) for ek, v in w.items())
                for k, w in enumerate(want)
            )
            if not events_ok:
                diffs.append(f"events: expected {json.dumps(want)}, got {json.dumps(events)}")
            for key, val in (expected.get("state") or {}).items():
                got = rt.store.get(key)
                if not _same(val, got):
                    diffs.append(f"state {key}: expected {json.dumps(val)}, got {json.dumps(got)}")
            dedup_calls = [c for k, c in enumerate(tool_calls) if k == 0 or not _same(c, tool_calls[k - 1])]
            if "toolCalls" in expected and not _same(expected["toolCalls"], dedup_calls):
                diffs.append(f"toolCalls: expected {json.dumps(expected['toolCalls'])}, got {json.dumps(dedup_calls)}")
        finally:
            rt.dispose()
        return diffs

    diffs = asyncio.run(_run())
    assert not diffs, "\n".join(diffs)


def test_every_prefix_byte_chaos() -> None:
    """Every single character prefix 1..N of every fixture must stream-parse and evaluate without crashing."""
    total_prefixes = 0
    for case_id, case_dir in ALL_CASES:
        if (case_dir / "input.oui").exists():
            text = (case_dir / "input.oui").read_text(encoding="utf-8")
        elif (case_dir / "chunks.json").exists():
            text = "".join(json.loads((case_dir / "chunks.json").read_text(encoding="utf-8")))
        else:
            continue
        sp = create_streaming_parser(SCHEMA, ROOT_NAME)
        for i, ch in enumerate(text):
            res = sp.push(ch, complete=(i == len(text) - 1))
            _evaluate_result(res)
            total_prefixes += 1
    assert total_prefixes > 5000
