"""HCL writer. The layout matches `terraform fmt`."""
from __future__ import annotations

import json
import re
from typing import Any, Optional

from azure2tf.tokens import TOKEN, pure


class Block:
    def __init__(self, body: Optional[dict] = None, labels: tuple = ()):
        self.body, self.labels = body or {}, labels


IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_-]*\Z")


def hcl_string(s: str, quoted_always: bool = False) -> str:
    expr = pure(s)
    if expr is not None and not quoted_always:
        return expr
    out, pos = [], 0
    for m in TOKEN.finditer(s):
        out += [_escape(s[pos:m.start()]), "${", m[1], "}"]
        pos = m.end()
    out.append(_escape(s[pos:]))
    return '"' + "".join(out) + '"'


def _escape(s: str) -> str:
    s = json.dumps(s, ensure_ascii=False)[1:-1]
    # HCL knows \n \r \t \" \\ \uNNNN but not JSON's \b and \f
    s = re.sub(r"\\(.)", lambda m: {"b": "\\u0008", "f": "\\u000c"}.get(m[1], m[0]), s)
    return s.replace("${", "$${").replace("%{", "%%{")


def hcl_value(v: Any, ind: int = 0) -> str:
    pad = "  " * (ind + 1)
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, str):
        return hcl_string(v)
    if isinstance(v, list):
        if not v:
            return "[]"
        items = [hcl_value(x, ind + 1) for x in v]
        one = "[" + ", ".join(items) + "]"
        if not any(isinstance(x, (dict, list)) for x in v) and len(one) < 90:
            return one
        return "[\n" + "".join(f"{pad}{i},\n" for i in items) + "  " * ind + "]"
    if isinstance(v, dict):
        if not v:
            return "{}"
        rows = []
        for k, x in v.items():
            k = str(k)
            if pure(k):
                key = f"({pure(k)})"
            else:
                key = k if IDENT.match(k) else hcl_string(k)
            rows.append((key, hcl_value(x, ind + 1)))
        return "{\n" + _aligned(rows, pad) + "  " * ind + "}"
    raise TypeError(type(v))


def _aligned(rows: list, pad: str) -> str:
    """key = value rows; runs of single-line values share an '=' column."""
    out, run = [], []

    def flush():
        w = max((len(k) for k, _ in run), default=0)
        out.extend(f"{pad}{k.ljust(w)} = {v}\n" for k, v in run)
        run.clear()

    for k, v in rows:
        if "\n" in v:
            flush()
            out.append(f"{pad}{k} = {v}\n")
        else:
            run.append((k, v))
    flush()
    return "".join(out)


def hcl_block(kind: str, block: Block, ind: int = 0) -> str:
    pad = "  " * ind
    head = " ".join([kind] + [json.dumps(x) for x in block.labels])
    attrs, blocks = [], []
    for k, v in block.body.items():
        if v is None:
            continue
        if isinstance(v, Block):
            blocks.append((k, v))
        elif isinstance(v, list) and v and all(isinstance(x, Block) for x in v):
            blocks += [(k, x) for x in v]
        else:
            attrs.append((k, hcl_value(v, ind + 1)))
    if not attrs and not blocks:
        return f"{pad}{head} {{}}\n"
    parts = [_aligned(attrs, pad + "  ")] if attrs else []
    parts += [hcl_block(k, b, ind + 1) for k, b in blocks]
    return f"{pad}{head} {{\n" + "\n".join(parts) + f"{pad}}}\n"
