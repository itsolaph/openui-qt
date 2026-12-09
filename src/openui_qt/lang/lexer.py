"""Lexer for OpenUI Lang 1.0."""

from __future__ import annotations

import json
import re

from .tokens import T, Token

_AFTER_VALUE = frozenset({
    T.Num,
    T.Str,
    T.Ident,
    T.Type,
    T.RParen,
    T.RBrack,
    T.True_,
    T.False_,
    T.Null,
    T.StateVar,
    T.BuiltinCall,
})

_SINGLE_CHAR = {
    "(": T.LParen,
    ")": T.RParen,
    "[": T.LBrack,
    "]": T.RBrack,
    "{": T.LBrace,
    "}": T.RBrace,
    ",": T.Comma,
    ":": T.Colon,
    ".": T.Dot,
    "?": T.Question,
    "+": T.Plus,
    "*": T.Star,
    "%": T.Percent,
}


def _parse_number(raw: str) -> int | float:
    val = float(raw)
    if val.is_integer() and "." not in raw and "e" not in raw and "E" not in raw:
        return int(raw)
    if val.is_integer():
        return int(val)
    return val


def tokenize(src: str) -> list[Token]:
    """Tokenize an OpenUI Lang source string into a flat list of tokens."""
    tokens: list[Token] = []
    i = 0
    n = len(src)

    while i < n:
        while i < n and src[i] in (" ", "\t", "\r"):
            i += 1
        if i >= n:
            break

        c = src[i]

        if c == "\n":
            tokens.append(Token(T.Newline, start=i))
            i += 1
            continue

        sc = _SINGLE_CHAR.get(c)
        if sc is not None:
            tokens.append(Token(sc))
            i += 1
            continue

        if c == "=":
            if i + 1 < n and src[i + 1] == "=":
                tokens.append(Token(T.EqEq))
                i += 2
            else:
                tokens.append(Token(T.Equals))
                i += 1
            continue

        if c == "!":
            if i + 1 < n and src[i + 1] == "=":
                tokens.append(Token(T.NotEq))
                i += 2
            else:
                tokens.append(Token(T.Not))
                i += 1
            continue

        if c == ">":
            if i + 1 < n and src[i + 1] == "=":
                tokens.append(Token(T.GreaterEq))
                i += 2
            else:
                tokens.append(Token(T.Greater))
                i += 1
            continue

        if c == "<":
            if i + 1 < n and src[i + 1] == "=":
                tokens.append(Token(T.LessEq))
                i += 2
            else:
                tokens.append(Token(T.Less))
                i += 1
            continue

        if c == "&":
            tokens.append(Token(T.And))
            i += 2 if (i + 1 < n and src[i + 1] == "&") else 1
            continue

        if c == "|":
            tokens.append(Token(T.Or))
            i += 2 if (i + 1 < n and src[i + 1] == "|") else 1
            continue

        # Line comment: // or #
        if c == "#" or (c == "/" and i + 1 < n and src[i + 1] == "/"):
            while i < n and src[i] != "\n":
                i += 1
            continue

        if c == "/":
            tokens.append(Token(T.Slash))
            i += 1
            continue

        # Double-quoted string literal
        if c == '"':
            start = i
            i += 1
            is_closed = False
            while i < n:
                if src[i] == "\\":
                    i += 2
                elif src[i] == '"':
                    i += 1
                    is_closed = True
                    break
                else:
                    i += 1
            raw_str = src[start:min(i, n)]
            try:
                valid_json = raw_str if is_closed else raw_str + '"'
                tokens.append(Token(T.Str, json.loads(valid_json)))
            except Exception:
                stripped = re.sub(r'^"|"$', "", raw_str)
                tokens.append(Token(T.Str, stripped))
            continue

        # Single-quoted string literal
        if c == "'":
            i += 1
            chars: list[str] = []
            while i < n:
                if src[i] == "\\":
                    i += 1
                    if i < n:
                        esc = src[i]
                        if esc == "'":
                            chars.append("'")
                        elif esc == "\\":
                            chars.append("\\")
                        elif esc == "n":
                            chars.append("\n")
                        elif esc == "t":
                            chars.append("\t")
                        else:
                            chars.append(esc)
                        i += 1
                elif src[i] == "'":
                    i += 1
                    break
                else:
                    chars.append(src[i])
                    i += 1
            tokens.append(Token(T.Str, "".join(chars)))
            continue

        # Minus: negative number literal or subtraction operator
        if c == "-":
            prev = tokens[-1] if tokens else None
            after_value = prev is not None and prev.t in _AFTER_VALUE
            if not after_value and i + 1 < n and "0" <= src[i + 1] <= "9":
                pass  # fall through to number literal
            else:
                tokens.append(Token(T.Minus))
                i += 1
                continue

        # Number literal
        is_digit = "0" <= c <= "9"
        is_neg_digit = c == "-" and i + 1 < n and "0" <= src[i + 1] <= "9"
        if is_digit or is_neg_digit:
            start = i
            if src[i] == "-":
                i += 1
            while i < n and "0" <= src[i] <= "9":
                i += 1
            if i < n and src[i] == "." and i + 1 < n and "0" <= src[i + 1] <= "9":
                i += 1
                while i < n and "0" <= src[i] <= "9":
                    i += 1
            if i < n and src[i] in ("e", "E"):
                i += 1
                if i < n and src[i] in ("+", "-"):
                    i += 1
                while i < n and "0" <= src[i] <= "9":
                    i += 1
            tokens.append(Token(T.Num, _parse_number(src[start:i])))
            continue

        # State variable: $identifier
        if c == "$" and i + 1 < n and (
            ("a" <= src[i + 1] <= "z") or ("A" <= src[i + 1] <= "Z") or src[i + 1] == "_"
        ):
            start = i
            i += 1
            while i < n and (
                ("a" <= src[i] <= "z")
                or ("A" <= src[i] <= "Z")
                or ("0" <= src[i] <= "9")
                or src[i] == "_"
            ):
                i += 1
            tokens.append(Token(T.StateVar, src[start:i], start=start))
            continue

        # Keyword or identifier
        if ("a" <= c <= "z") or ("A" <= c <= "Z") or c == "_":
            start = i
            while i < n and (
                ("a" <= src[i] <= "z")
                or ("A" <= src[i] <= "Z")
                or ("0" <= src[i] <= "9")
                or src[i] == "_"
            ):
                i += 1
            word = src[start:i]
            if word == "true":
                tokens.append(Token(T.True_))
                continue
            if word == "false":
                tokens.append(Token(T.False_))
                continue
            if word == "null":
                tokens.append(Token(T.Null))
                continue
            kind = T.Type if "A" <= c <= "Z" else T.Ident
            tokens.append(Token(kind, word, start=start))
            continue

        # Builtin / function / action call: @identifier
        if c == "@" and i + 1 < n and (
            ("a" <= src[i + 1] <= "z") or ("A" <= src[i + 1] <= "Z") or src[i + 1] == "_"
        ):
            i += 1
            start = i
            while i < n and (
                ("a" <= src[i] <= "z")
                or ("A" <= src[i] <= "Z")
                or ("0" <= src[i] <= "9")
                or src[i] == "_"
            ):
                i += 1
            tokens.append(Token(T.BuiltinCall, src[start:i]))
            continue

        i += 1

    tokens.append(Token(T.EOF, start=n))
    return tokens
