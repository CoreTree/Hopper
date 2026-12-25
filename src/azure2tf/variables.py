"""The Terraform variables a conversion declares."""
from __future__ import annotations

from collections import OrderedDict
from typing import Optional

from azure2tf.hcl import Block, hcl_block
from azure2tf.tokens import LATE, TOKEN, sanitize, tok


class Variables:
    def __init__(self):
        self.vars: "OrderedDict[str, dict]" = OrderedDict()

    def add(self, name: str, type: Optional[str] = "string", desc: str = "",
            sensitive: bool = False, **extra) -> str:
        # descriptions must be literal: Terraform allows no references in them
        desc = LATE.sub(lambda m: m[1], TOKEN.sub(lambda m: f"<{m[1]}>", desc))
        spec = dict(type=type, desc=desc, sensitive=sensitive, **extra)
        base = sanitize(name, lower=False)
        if base in {"source", "version", "providers", "count", "for_each", "lifecycle",
                    "depends_on", "locals"}:  # names Terraform reserves
            base += "_value"
        name, n = base, 2
        while name in self.vars and self.vars[name] != spec:
            name, n = f"{base}_{n}", n + 1
        self.vars[name] = spec
        return tok(f"var.{name}")

    def render(self) -> str:
        out = []
        for name, s in self.vars.items():
            body = {"description": s["desc"] or None, "type": tok(s["type"])}
            if "default" in s:
                body["default"] = s["default"]
            if s["sensitive"]:
                body["sensitive"] = True
            out.append(hcl_block("variable", Block(body, (name,))))
        return "\n".join(out)
