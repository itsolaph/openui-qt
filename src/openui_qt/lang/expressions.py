"""Pratt precedence expression parser for OpenUI Lang 1.0."""

from __future__ import annotations

from .ast_nodes import ASTNode
from .builtins import is_builtin
from .tokens import T, Token

PREC_TERNARY = 1
PREC_OR = 2
PREC_AND = 3
PREC_EQ = 4
PREC_CMP = 5
PREC_ADD = 6
PREC_MUL = 7
PREC_UNARY = 8
PREC_MEMBER = 9

_INFIX_PREC = {
    T.Question: PREC_TERNARY,
    T.Or: PREC_OR,
    T.And: PREC_AND,
    T.EqEq: PREC_EQ,
    T.NotEq: PREC_EQ,
    T.Greater: PREC_CMP,
    T.Less: PREC_CMP,
    T.GreaterEq: PREC_CMP,
    T.LessEq: PREC_CMP,
    T.Plus: PREC_ADD,
    T.Minus: PREC_ADD,
    T.Star: PREC_MUL,
    T.Slash: PREC_MUL,
    T.Percent: PREC_MUL,
    T.Dot: PREC_MEMBER,
    T.LBrack: PREC_MEMBER,
}

_BINOP_TABLE = {
    T.Plus: ("+", PREC_ADD),
    T.Minus: ("-", PREC_ADD),
    T.Star: ("*", PREC_MUL),
    T.Slash: ("/", PREC_MUL),
    T.Percent: ("%", PREC_MUL),
    T.EqEq: ("==", PREC_EQ),
    T.NotEq: ("!=", PREC_EQ),
    T.Greater: (">", PREC_CMP),
    T.Less: ("<", PREC_CMP),
    T.GreaterEq: (">=", PREC_CMP),
    T.LessEq: ("<=", PREC_CMP),
    T.And: ("&&", PREC_AND),
    T.Or: ("||", PREC_OR),
}


def parse_expression(tokens: list[Token]) -> ASTNode:
    pos = 0
    n = len(tokens)
    eof = Token(T.EOF)

    def cur() -> Token:
        return tokens[pos] if pos < n else eof

    def adv() -> Token:
        nonlocal pos
        tok = cur()
        pos += 1
        return tok

    def eat(kind: T) -> None:
        nonlocal pos
        if cur().t == kind:
            pos += 1

    def parse_expr(min_prec: int = 0) -> ASTNode:
        left = parse_prefix()
        while _INFIX_PREC.get(cur().t, 0) > min_prec:
            left = parse_infix(left)
        return left

    def parse_comp() -> ASTNode:
        name = str(cur().v)
        adv()
        eat(T.LParen)
        args: list[ASTNode] = []
        while cur().t not in (T.RParen, T.EOF):
            args.append(parse_expr(0))
            if cur().t == T.Comma:
                adv()
        eat(T.RParen)
        return {"k": "Comp", "name": name, "args": args}

    def parse_arr() -> ASTNode:
        adv()  # skip [
        els: list[ASTNode] = []
        while cur().t not in (T.RBrack, T.EOF):
            els.append(parse_expr(0))
            if cur().t == T.Comma:
                adv()
        eat(T.RBrack)
        return {"k": "Arr", "els": els}

    def parse_obj() -> ASTNode:
        adv()  # skip {
        entries: list[tuple[str, ASTNode]] = []
        while cur().t not in (T.RBrace, T.EOF):
            kt = cur()
            if kt.t in (T.Ident, T.Str, T.Type, T.Num):
                adv()
                key = str(kt.v)
            elif kt.t == T.StateVar:
                adv()
                key = str(kt.v).lstrip("$")
            else:
                adv()
                key = "?"
            eat(T.Colon)
            entries.append((key, parse_expr(0)))
            if cur().t == T.Comma:
                adv()
        eat(T.RBrace)
        return {"k": "Obj", "entries": entries}

    def parse_prefix() -> ASTNode:
        tok = cur()
        tt = tok.t

        if tt == T.Str:
            adv()
            return {"k": "Str", "v": tok.v}
        if tt == T.Num:
            adv()
            return {"k": "Num", "v": tok.v}
        if tt == T.True_:
            adv()
            return {"k": "Bool", "v": True}
        if tt == T.False_:
            adv()
            return {"k": "Bool", "v": False}
        if tt == T.Null:
            adv()
            return {"k": "Null"}
        if tt == T.LBrack:
            return parse_arr()
        if tt == T.LBrace:
            return parse_obj()

        if tt == T.StateVar:
            name = str(tok.v)
            adv()
            if cur().t == T.Equals:
                adv()
                return {"k": "Assign", "target": name, "value": parse_expr(0)}
            return {"k": "StateRef", "n": name}

        if tt == T.Type:
            name = str(tok.v)
            next_is_lparen = pos + 1 < n and tokens[pos + 1].t == T.LParen
            if next_is_lparen and (not is_builtin(name) or name == "Action"):
                return parse_comp()
            adv()
            return {"k": "Ref", "n": name}

        if tt == T.BuiltinCall:
            next_is_lparen = pos + 1 < n and tokens[pos + 1].t == T.LParen
            if next_is_lparen:
                call = parse_comp()
                if call.get("k") == "Comp" and not is_builtin(call["name"]):
                    call["fn"] = True
                return call
            adv()
            return {"k": "Ref", "n": str(tok.v)}

        if tt == T.Ident:
            adv()
            return {"k": "Ref", "n": str(tok.v)}

        if tt == T.Not:
            adv()
            return {"k": "UnaryOp", "op": "!", "operand": parse_expr(PREC_UNARY)}

        if tt == T.Minus:
            adv()
            return {"k": "UnaryOp", "op": "-", "operand": parse_expr(PREC_UNARY)}

        if tt == T.LParen:
            adv()
            inner = parse_expr(0)
            eat(T.RParen)
            return inner

        adv()
        return {"k": "Null"}

    def parse_infix(left: ASTNode) -> ASTNode:
        tok = cur()
        tt = tok.t

        binop = _BINOP_TABLE.get(tt)
        if binop is not None:
            op, prec = binop
            adv()
            return {"k": "BinOp", "op": op, "left": left, "right": parse_expr(prec)}

        if tt == T.Question:
            adv()
            then_expr = parse_expr(0)
            eat(T.Colon)
            else_expr = parse_expr(0)
            return {"k": "Ternary", "cond": left, "then": then_expr, "else": else_expr}

        if tt == T.Dot:
            adv()
            ft = cur()
            if ft.t in (T.Ident, T.Type, T.Str, T.Num):
                adv()
                field = str(ft.v)
            elif ft.t == T.StateVar:
                adv()
                field = str(ft.v).lstrip("$")
            else:
                adv()
                field = "?"
            return {"k": "Member", "obj": left, "field": field}

        if tt == T.LBrack:
            adv()
            idx = parse_expr(0)
            eat(T.RBrack)
            return {"k": "Index", "obj": left, "index": idx}

        return left

    return parse_expr(0)
