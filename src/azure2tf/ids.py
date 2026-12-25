"""Building and taking apart Azure resource IDs."""
from __future__ import annotations

import re
from typing import Optional

from azure2tf.errors import ArmError


class Scope:
    """Where a template deploys to; IDs are built from this."""

    def __init__(self, sub: str, rg: Optional[str]):
        self.sub, self.rg = sub, rg

    @property
    def sub_id(self):
        return f"/subscriptions/{self.sub}"

    @property
    def base(self):
        return f"{self.sub_id}/resourceGroups/{self.rg}" if self.rg else self.sub_id


def build_id(base: str, rtype: str, names: list) -> str:
    ns, *types = rtype.strip("/").split("/")
    if len(types) != len(names):
        raise ArmError(f"type {rtype} does not match name {'/'.join(map(str, names))}")
    return f"{base}/providers/{ns}" + "".join(f"/{t}/{n}" for t, n in zip(types, names))


def parse_id(rid: str) -> dict:
    """Type, names, parent ID and resource group of an Azure resource ID."""
    m = re.match(r"(/subscriptions/[^/]+)(?:/resourceGroups/([^/]+))?", rid, re.I)
    rg = m[2] if m else None
    head, sep, tail = rid.rpartition("/providers/")
    if not sep:
        return dict(type="Microsoft.Resources/resourceGroups", names=[rg or ""],
                    parent=m[1] if m else "", rg=rg)
    seg = tail.split("/")
    types, names = seg[1::2], seg[2::2]
    parent = head if len(types) < 2 else head + "/providers/" + "/".join(seg[:-2])
    return dict(type="/".join([seg[0]] + types), names=names, parent=parent, rg=rg)
