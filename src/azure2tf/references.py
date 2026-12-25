"""Replaces Azure IDs with references between the generated resources."""
from __future__ import annotations

from typing import Any, Optional

from azure2tf.arm.evaluator import SENSITIVE_ATTRS
from azure2tf.entry import Entry
from azure2tf.hcl import Block
from azure2tf.report import Report
from azure2tf.resource import Resource
from azure2tf.tokens import LATE, TOKEN, pure, tok
from azure2tf.variables import Variables


class References:
    def __init__(self, variables: Variables, report: Report):
        self.vars, self.report = variables, report
        self.address_of: dict = {}  # lower-case Azure ID -> Terraform address
        self.alias: dict = {}       # folded child ID -> parent ID
        self.edges: dict = {}       # address -> addresses it references

    def reaches(self, a: str, b: str) -> bool:
        stack, seen = [a], set()
        while stack:
            x = stack.pop()
            if x == b:
                return True
            if x not in seen:
                seen.add(x)
                stack += self.edges.get(x, ())
        return False

    def use(self, target: str, me: Optional[str]) -> bool:
        """Record that `me` references `target`; False if that would be a cycle."""
        if me is None or target.startswith("data."):
            return True
        if self.reaches(target, me):
            return False
        self.edges.setdefault(me, set()).add(target)
        return True

    def link(self, v: Any, me: Optional[str]) -> Any:
        """Turn Azure IDs into references to generated resources."""
        if isinstance(v, Block):
            return Block({k: self.link(x, me) for k, x in v.body.items()}, v.labels)
        if isinstance(v, dict):
            return {self.link(k, me): self.link(x, me) for k, x in v.items()}
        if isinstance(v, list):
            return [self.link(x, me) for x in v]
        if not isinstance(v, str):
            return v

        def late(m):
            attr, rid = m[1], m[2]
            addr = self.address_of.get(rid.lower())
            if attr == "id":
                return rid
            if addr and (addr.startswith(("azurerm_", "data.")) or attr in ("name", "location")) and self.use(addr, me):
                return tok(f"{addr}.{attr}")
            if attr == "name":
                return rid.split("/")[-1]
            t = self.vars.add(f"{rid.split('/')[-1]}_{attr}", "string",
                              f"{attr} of an existing Azure resource", attr in SENSITIVE_ATTRS)
            self.report.unresolved[pure(t)[4:]] = f"{attr} of {TOKEN.sub(lambda x: '${' + x[1] + '}', rid)}"
            return t
        v = LATE.sub(late, v)
        if not v.lower().startswith("/subscriptions/"):
            return v
        # longest known prefix wins: a resource, else its resource group
        parts = v.split("/")
        for n in range(len(parts), 4, -1):
            head = "/".join(parts[:n])
            addr = self.address_of.get(head.lower())
            if addr and self.use(addr, me):
                return tok(f"{addr}.id") + v[len(head):]
        return v

    def depends(self, r: Resource, e: Entry, resources: list, by_id: dict):
        """Keep ARM dependsOn entries that no reference already implies."""
        out = []
        for d in r.depends:
            if not d.lower().startswith("/subscriptions/"):
                if "/" in d and "." in d.split("/")[0]:
                    seg = d.split("/")
                    k = next((x for x in by_id if x.endswith(f"/providers/{d.lower()}")), None)
                    if not k and len(seg) > 3:   # type/type/name/name form
                        half = (len(seg) - 1) // 2
                        pairs = "/".join(f"{a}/{b}" for a, b in zip(seg[1:1 + half], seg[1 + half:]))
                        k = next((x for x in by_id if x.endswith(f"/providers/{seg[0]}/{pairs}".lower())), None)
                else:
                    k = next((x.key for x in resources if "/".join(x.names).lower() == d.lower()), None)
            else:
                k = d.lower()
            k = self.alias.get(k, k)
            addr = self.address_of.get(k or "")
            if addr and not self.reaches(e.address, addr) and self.use(addr, e.address):
                out.append(addr)
        if out:
            e.body["depends_on"] = [tok(x) for x in out]
