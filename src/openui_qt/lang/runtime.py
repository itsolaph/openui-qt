"""Framework-agnostic OpenUI Lang 1.0 Renderer Runtime (state, queries, mutations, actions)."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from .builtins import ACTION_STEPS, BUILTIN_ACTION_TYPE
from .evaluator import (
    EvaluationContext,
    SchemaContext,
    evaluate,
    evaluate_root,
    is_reactive_assign,
)
from .parser import ParseResult, StreamParser, create_streaming_parser
from .store import Store


class ToolNotFoundError(Exception):
    def __init__(self, tool_name: str, available: list[str] | None = None) -> None:
        super().__init__(f'Tool "{tool_name}" not found')
        self.tool_name = tool_name
        self.available_tools = available or []


def _stable_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def unwrap_field_value(v: Any) -> Any:
    if isinstance(v, dict) and "value" in v:
        return v["value"]
    return v


@dataclass
class StateField:
    name: str
    value: Any
    set_value: Callable[[Any], None]
    is_reactive: bool


def resolve_state_field(
    name: str,
    binding_value: Any,
    store: Store | None,
    eval_ctx: EvaluationContext | None,
    field_getter: Callable[[str], Any],
    field_setter: Callable[[str, Any], None],
) -> StateField:
    if is_reactive_assign(binding_value) and store is not None and eval_ctx is not None:
        target = binding_value["target"]
        expr = binding_value["expr"]

        def _set(val: Any) -> None:
            scoped = EvaluationContext(
                get_state=eval_ctx.get_state,
                resolve_ref=eval_ctx.resolve_ref,
                extra_scope={"$value": val},
                functions=eval_ctx.functions,
                actions=eval_ctx.actions,
                report_error=eval_ctx.report_error,
            )
            store.set(target, evaluate(expr, scoped))

        return StateField(name=name, value=store.get(target), set_value=_set, is_reactive=True)

    existing = field_getter(name)
    return StateField(
        name=name,
        value=existing if existing is not None else binding_value,
        set_value=lambda v: field_setter(name, v),
        is_reactive=False,
    )


ToolFn = Callable[[dict[str, Any]], Any]


class QueryManager:
    def __init__(self, tool_provider: dict[str, ToolFn] | None = None) -> None:
        self._tools: dict[str, ToolFn] = tool_provider if tool_provider is not None else {}
        self._queries: dict[str, dict[str, Any]] = {}
        self._mutations: dict[str, dict[str, Any]] = {}
        self._cache: dict[str, dict[str, Any]] = {}
        self._listeners: list[Callable[[], None]] = []
        self._statements: list[dict[str, Any]] = []
        self._ctx_getter: Callable[[], EvaluationContext] | None = None
        self._tasks: set[asyncio.Task[Any]] = set()
        self._disposed = False

    def set_tool_provider(self, tools: dict[str, ToolFn] | None) -> None:
        self._tools = tools if tools is not None else {}

    def subscribe(self, fn: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(fn)

        def unsub() -> None:
            if fn in self._listeners:
                self._listeners.remove(fn)

        return unsub

    def _notify(self) -> None:
        for fn in list(self._listeners):
            fn()

    def get_result(self, sid: str) -> Any:
        q = self._queries.get(sid)
        if q is None:
            return None
        entry = self._cache.get(q["cacheKey"])
        if entry is not None and entry.get("hasData"):
            return entry["data"]
        if q.get("prevCacheKey"):
            prev = self._cache.get(q["prevCacheKey"])
            if prev is not None and prev.get("hasData"):
                return prev["data"]
        return q.get("defaults")

    def get_mutation_result(self, sid: str) -> dict[str, Any]:
        m = self._mutations.get(sid)
        if m is None:
            return {"status": "idle", "data": None, "error": None}
        return m["result"]

    def register_mutations(self, mut_stmts: list[dict[str, Any]], ctx: EvaluationContext) -> None:
        for m in mut_stmts:
            sid = m["statementId"]
            tool_name = str(evaluate(m["toolAST"], ctx) or "") if m.get("toolAST") else ""
            if sid not in self._mutations:
                self._mutations[sid] = {
                    "toolName": tool_name,
                    "result": {"status": "idle", "data": None, "error": None},
                }
            else:
                self._mutations[sid]["toolName"] = tool_name

    def evaluate_statements(
        self,
        statements: list[dict[str, Any]],
        ctx_getter: Callable[[], EvaluationContext],
    ) -> None:
        self._statements = statements
        self._ctx_getter = ctx_getter
        self._sync_queries()

    def _sync_queries(self) -> None:
        if self._disposed or self._ctx_getter is None:
            return
        ctx = self._ctx_getter()
        for stmt in self._statements:
            sid = stmt["statementId"]
            wait_for = stmt.get("waitFor") or []
            waiting = any(
                w in self._queries and not self._queries[w].get("everFetched")
                for w in wait_for
            )
            tool_name = str(evaluate(stmt["toolAST"], ctx) or "") if stmt.get("toolAST") else ""
            args = evaluate(stmt["argsAST"], ctx) if stmt.get("argsAST") else None
            defaults = evaluate(stmt["defaultsAST"], ctx) if stmt.get("defaultsAST") else None
            deps = {d: ctx.get_state(d) for d in stmt.get("deps") or ()}
            cache_key = f"{tool_name}::{_stable_json(args)}::{_stable_json(deps)}"

            prev = self._queries.get(sid)
            if prev is None:
                self._queries[sid] = {
                    "toolName": tool_name,
                    "args": args,
                    "defaults": defaults,
                    "cacheKey": cache_key,
                    "prevCacheKey": None,
                    "everFetched": False,
                    "waiting": waiting,
                }
                if not waiting and tool_name:
                    self._schedule_fetch(sid, cache_key)
            else:
                key_changed = prev["cacheKey"] != cache_key
                prev["toolName"] = tool_name
                prev["args"] = args
                prev["defaults"] = defaults
                prev["waiting"] = waiting
                if key_changed:
                    prev["prevCacheKey"] = prev["cacheKey"]
                    prev["cacheKey"] = cache_key
                    if not waiting and tool_name:
                        self._schedule_fetch(sid, cache_key)
                elif not waiting and tool_name:
                    ce = self._cache.get(cache_key)
                    if ce is None or (not ce.get("hasData") and not ce.get("inFlight") and not ce.get("failed")):
                        self._schedule_fetch(sid, cache_key)

    def _schedule_fetch(self, sid: str, cache_key: str) -> None:
        ce = self._cache.get(cache_key)
        if ce is not None and (ce.get("inFlight") or ce.get("hasData")):
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        task = loop.create_task(self._execute_fetch(sid, cache_key))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _execute_fetch(self, sid: str, cache_key: str) -> None:
        q = self._queries.get(sid)
        if q is None or self._disposed:
            return
        tool_name = q["toolName"]
        args = q["args"] if isinstance(q["args"], dict) else {}
        entry = self._cache.setdefault(cache_key, {"hasData": False, "data": None, "inFlight": False, "failed": False})
        entry["inFlight"] = True
        try:
            fn = self._tools.get(tool_name)
            if fn is None:
                raise ToolNotFoundError(tool_name, list(self._tools.keys()))
            res = fn(args)
            if isinstance(res, Awaitable):
                res = await res
            if self._disposed:
                return
            entry["data"] = res
            entry["hasData"] = True
            entry["failed"] = False
            q["everFetched"] = True
            q["prevCacheKey"] = None
        except Exception as exc:
            entry["failed"] = True
            q["error"] = {"code": "tool-not-found" if isinstance(exc, ToolNotFoundError) else "tool-error", "message": str(exc)}
        finally:
            entry["inFlight"] = False
            self._sync_queries()
            self._notify()

    def invalidate(self, statement_ids: list[str] | None = None) -> None:
        targets = statement_ids if statement_ids is not None else list(self._queries.keys())
        for sid in targets:
            q = self._queries.get(sid)
            if q is None:
                continue
            self._cache.pop(q["cacheKey"], None)
            self._schedule_fetch(sid, q["cacheKey"])

    async def fire_mutation(self, sid: str, evaluated_args: dict[str, Any]) -> bool:
        m = self._mutations.get(sid)
        if m is None:
            return False
        tool_name = m["toolName"]
        fn = self._tools.get(tool_name)
        if fn is None:
            m["result"] = {
                "status": "error",
                "data": None,
                "error": f'Tool "{tool_name}" not found',
            }
            self._notify()
            return False
        m["result"] = {"status": "loading", "data": None, "error": None}
        self._notify()
        try:
            res = fn(evaluated_args)
            if isinstance(res, Awaitable):
                res = await res
            m["result"] = {"status": "success", "data": res, "error": None}
            self._notify()
            return True
        except Exception as exc:
            m["result"] = {"status": "error", "data": None, "error": str(exc)}
            self._notify()
            return False

    async def settle(self) -> None:
        for _ in range(10):
            if not self._tasks:
                break
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    def dispose(self) -> None:
        self._disposed = True
        for t in list(self._tasks):
            t.cancel()
        self._tasks.clear()
        self._listeners.clear()


class OpenUIRuntime:
    """Full OpenUI Lang 1.0 execution runtime: streaming parse, reactive store, queries, actions."""

    def __init__(
        self,
        schema: dict[str, Any],
        root_name: str = "Stack",
        *,
        bindable_props: dict[str, set[str]] | None = None,
        functions: dict[str, dict[str, Any]] | None = None,
        tool_provider: dict[str, ToolFn] | None = None,
        on_action: Callable[[dict[str, Any]], None] | None = None,
        on_state_update: Callable[[dict[str, Any]], None] | None = None,
        initial_state: dict[str, Any] | None = None,
    ) -> None:
        self.schema = schema
        self.root_name = root_name
        self.schema_ctx = SchemaContext(bindable_props=bindable_props or {})
        self.functions = functions or {}
        self.actions = schema.get("actions") or {}
        self.on_action = on_action
        self.on_state_update = on_state_update
        self.initial_state = initial_state

        self.parser: StreamParser = create_streaming_parser(schema, root_name)
        self.store = Store()
        self.query_manager = QueryManager(tool_provider)
        self.parse_result: ParseResult | None = None
        self.tree: dict[str, Any] | None = None
        self.runtime_errors: list[dict[str, Any]] = []
        self._initializing = False
        self._init_key: str | None = None
        self._render_listeners: list[Callable[[], None]] = []

        self.store.subscribe(self._on_store_changed)
        self.query_manager.subscribe(self._on_query_changed)

    def subscribe(self, fn: Callable[[], None]) -> Callable[[], None]:
        self._render_listeners.append(fn)
        return lambda: self._render_listeners.remove(fn) if fn in self._render_listeners else None

    def _notify_render(self) -> None:
        for fn in list(self._render_listeners):
            fn()

    def _on_store_changed(self) -> None:
        if not self._initializing and self.on_state_update:
            self.on_state_update(self.store.get_snapshot())
        if self.parse_result is not None:
            self.query_manager.evaluate_statements(
                self.parse_result.query_statements, self.make_eval_context
            )
            self._re_evaluate()
            self._notify_render()

    def _on_query_changed(self) -> None:
        if self.parse_result is not None:
            self._re_evaluate()
            self._notify_render()

    def make_eval_context(self) -> EvaluationContext:
        def _resolve_ref(name: str) -> Any:
            if self.parse_result is None:
                return None
            for q in self.parse_result.query_statements:
                if q["statementId"] == name:
                    return self.query_manager.get_result(name)
            for m in self.parse_result.mutation_statements:
                if m["statementId"] == name:
                    return self.query_manager.get_mutation_result(name)
            return None

        return EvaluationContext(
            get_state=lambda name: self.store.get(name),
            resolve_ref=_resolve_ref,
            functions=self.functions,
            actions=self.actions,
        )

    def _init_store(self, state_decls: dict[str, Any]) -> None:
        key = f"{_stable_json(state_decls)}::{_stable_json(self.initial_state)}"
        if key == self._init_key:
            return
        self._init_key = key
        self._initializing = True
        binding_defaults: dict[str, Any] = {}
        if self.initial_state:
            for k, v in self.initial_state.items():
                if k.startswith("$"):
                    binding_defaults[k] = v
                else:
                    self.store.set(k, v)
        self.store.initialize(state_decls, binding_defaults)
        self._initializing = False

    def _re_evaluate(self) -> dict[str, Any] | None:
        if self.parse_result is None:
            self.tree = None
            return None
        self.runtime_errors = []
        ctx = self.make_eval_context()
        self.tree = evaluate_root(self.parse_result, ctx, self.schema_ctx, self.runtime_errors)
        return self.tree

    def set_text(self, full_text: str, *, complete: bool = False) -> dict[str, Any] | None:
        self.parse_result = self.parser.set(full_text, complete=complete)
        self._init_store(self.parse_result.state_declarations)
        ctx = self.make_eval_context()
        self.query_manager.register_mutations(self.parse_result.mutation_statements, ctx)
        self.query_manager.evaluate_statements(
            self.parse_result.query_statements, self.make_eval_context
        )
        tree = self._re_evaluate()
        self._notify_render()
        return tree

    def push_chunk(self, chunk: str, *, complete: bool = False) -> dict[str, Any] | None:
        self.parse_result = self.parser.push(chunk, complete=complete)
        self._init_store(self.parse_result.state_declarations)
        ctx = self.make_eval_context()
        self.query_manager.register_mutations(self.parse_result.mutation_statements, ctx)
        self.query_manager.evaluate_statements(
            self.parse_result.query_statements, self.make_eval_context
        )
        tree = self._re_evaluate()
        self._notify_render()
        return tree

    def get_field_value(self, form_name: str | None, name: str) -> Any:
        if not form_name:
            return unwrap_field_value(self.store.get(name))
        form_data = self.store.get(form_name)
        if not isinstance(form_data, dict):
            return None
        return unwrap_field_value(form_data.get(name))

    def set_field_value(
        self,
        form_name: str | None,
        component_type: str | None,
        name: str,
        value: Any,
    ) -> None:
        wrapped = {"value": value, "componentType": component_type}
        if not form_name:
            self.store.set(name, wrapped)
        else:
            raw = self.store.get(form_name)
            form_data = dict(raw) if isinstance(raw, dict) else {}
            form_data[name] = wrapped
            self.store.set(form_name, form_data)

    def get_form_payload(self, form_name: str | None = None) -> dict[str, Any]:
        if form_name:
            raw = self.store.get(form_name)
            if isinstance(raw, dict):
                return {form_name: raw}
        return self.store.get_snapshot()

    async def trigger_action(
        self,
        user_message: str,
        form_name: str | None = None,
        action: dict[str, Any] | None = None,
    ) -> None:
        # Legacy action config
        if isinstance(action, dict) and "steps" not in action:
            act_type = action.get("type") or BUILTIN_ACTION_TYPE["ContinueConversation"]
            if act_type in self.actions:
                return
            params = dict(action.get("params") or {})
            if "url" in action:
                params["url"] = action["url"]
            if "context" in action:
                params["context"] = action["context"]
            if self.on_action:
                self.on_action({
                    "type": act_type,
                    "params": params,
                    "humanFriendlyMessage": user_message,
                    "formState": self.get_form_payload(form_name),
                    "formName": form_name,
                })
            return

        # ActionPlan sequential execution
        if isinstance(action, dict) and isinstance(action.get("steps"), list):
            for step in action["steps"]:
                st = step.get("type")
                if st == ACTION_STEPS["Run"]:
                    sid = step["statementId"]
                    if step.get("refType") == "mutation":
                        mn = next(
                            (
                                m
                                for m in (self.parse_result.mutation_statements if self.parse_result else [])
                                if m["statementId"] == sid
                            ),
                            None,
                        )
                        eval_args = (
                            evaluate(mn["argsAST"], self.make_eval_context())
                            if mn and mn.get("argsAST")
                            else {}
                        )
                        ok = await self.query_manager.fire_mutation(
                            sid, eval_args if isinstance(eval_args, dict) else {}
                        )
                        if not ok:
                            return
                    else:
                        self.query_manager.invalidate([sid])
                elif st == ACTION_STEPS["ToAssistant"]:
                    if self.on_action:
                        params = {"context": step["context"]} if "context" in step else {}
                        self.on_action({
                            "type": BUILTIN_ACTION_TYPE["ContinueConversation"],
                            "params": params,
                            "humanFriendlyMessage": step.get("message", ""),
                            "formState": self.get_form_payload(form_name),
                            "formName": form_name,
                        })
                elif st == ACTION_STEPS["OpenUrl"]:
                    if self.on_action:
                        self.on_action({
                            "type": BUILTIN_ACTION_TYPE["OpenUrl"],
                            "params": {"url": step.get("url", "")},
                            "humanFriendlyMessage": "",
                            "formState": self.get_form_payload(form_name),
                            "formName": form_name,
                        })
                elif st == "custom_action":
                    if self.on_action:
                        self.on_action({
                            "type": step["name"],
                            "params": step.get("params") or {},
                            "humanFriendlyMessage": "",
                            "formState": self.get_form_payload(form_name),
                            "formName": form_name,
                        })
                elif st == ACTION_STEPS["Set"]:
                    val_ast = step.get("valueAST")
                    if val_ast is not None:
                        val = evaluate(val_ast, self.make_eval_context())
                        self.store.set(step["target"], val)
                elif st == ACTION_STEPS["Reset"]:
                    decls = self.parse_result.state_declarations if self.parse_result else {}
                    for target in step.get("targets") or ():
                        self.store.set(target, decls.get(target), pristine=True)
            return

        # Default action
        if self.on_action:
            self.on_action({
                "type": BUILTIN_ACTION_TYPE["ContinueConversation"],
                "params": {},
                "humanFriendlyMessage": user_message,
                "formState": self.get_form_payload(form_name),
                "formName": form_name,
            })

    def reset(self) -> None:
        """Clear parser, state values, and cached tree while keeping active listeners intact."""
        self.parser.reset()
        self.store.clear_values()
        self._init_key = None
        self.parse_result = None
        self.tree = None
        self.runtime_errors = []

    def dispose(self) -> None:
        self.query_manager.dispose()
        self.store.dispose()
        self._render_listeners.clear()
