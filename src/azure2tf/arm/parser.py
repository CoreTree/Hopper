"""Parses ARM template expressions such as [concat(parameters('a'), '-b')]."""
from __future__ import annotations

import re

from azure2tf.errors import ArmError

LEX = re.compile(r"\s*(?:(?P<str>'(?:[^']|'')*')|(?P<num>-?\d+)|(?P<id>[A-Za-z_][\w$]*)|(?P<p>[()\[\],.]))")


def parse_expression(src: str) -> tuple:
    """Nodes: (kind, start, end, ...). Spans recover the source text later."""
    toks, pos = [], 0
    end = len(src.rstrip())
    while pos < end:
        m = LEX.match(src, pos)
        if not m:
            raise ArmError(f"cannot parse expression: {src}")
        toks.append((m.lastgroup, m[m.lastgroup], m.start(m.lastgroup), m.end()))
        pos = m.end()
    toks.append(("end", "", end, end))
    i = 0

    def take(want=None):
        nonlocal i
        t = toks[i]
        if want and t[1] != want:
            raise ArmError(f"expected '{want}' in expression: {src}")
        i += 1
        return t

    def expr():
        kind, text, start, stop = take()
        if kind == "str":
            node = ("lit", start, stop, text[1:-1].replace("''", "'"))
        elif kind == "num":
            node = ("lit", start, stop, int(text))
        elif kind == "id":
            take("(")
            args = []
            while toks[i][1] != ")":
                args.append(expr())
                if toks[i][1] != ")":
                    take(",")
            node = ("call", start, take(")")[3], text, args)
        else:
            raise ArmError(f"cannot parse expression: {src}")
        while toks[i][1] in (".", "["):
            if take()[1] == ".":
                t = take()
                if t[0] != "id":
                    raise ArmError(f"bad property access: {src}")
                node = ("get", node[1], t[3], node, ("lit", t[2], t[3], t[1]))
            else:
                key = expr()
                node = ("get", node[1], take("]")[3], node, key)
        return node

    tree = expr()
    if toks[i][0] != "end":
        raise ArmError(f"trailing text in expression: {src}")
    return tree
