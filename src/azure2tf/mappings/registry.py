"""The table of native mappings, and helpers for writing one.

A mapping is a function decorated with @maps("Microsoft.X/type"):

    mapping(c, r, top, p) -> (terraform type, body)

c    the Converter: rg_name(), parent_attr(), missing(), extra() for side resources
r    the Resource
top  Props of the whole resource (location, sku, tags, ...)
p    Props of its `properties`

Anything a mapping does not read is listed in the report. Raise Unsupported to
fall back to azapi.
"""
from __future__ import annotations

from typing import Any, Optional

from azure2tf.hcl import Block
from azure2tf.resource import Props, ci_get
from azure2tf.tokens import pure, tok

MAP: dict = {}


def maps(arm_type: str):
    def deco(f):
        MAP[arm_type.lower()] = (arm_type, f)
        return f
    return deco


def base(c, r, top, location=True, tags=True) -> dict:
    b = {"name": r.name, "resource_group_name": c.rg_name(r)}
    if location:
        b["location"] = top.get("location") or c.missing(r, "location", "Azure region")
    if tags:
        c.tail_tags = some(top.get("tags"))
    return b


def identity(top: Props) -> Optional[Block]:
    i = top.get("identity")
    if not isinstance(i, dict) or str(ci_get(i, "type", "None")).lower() == "none":
        return None
    kind = ", ".join(recase(x, "SystemAssigned UserAssigned") for x in csv_list(ci_get(i, "type")))
    ids = list((ci_get(i, "userAssignedIdentities") or {}).keys())
    return Block({"type": kind, "identity_ids": some(ids)})


def is_on(v: Any, on: str = "Enabled") -> Any:
    """'Enabled'/'Disabled' -> bool, also when only known to Terraform."""
    if v is None or isinstance(v, bool):
        return v
    if pure(v):
        return tok(f'{pure(v)} == "{on}"')
    return str(v).lower() == on.lower()


def negate(v: Any) -> Any:
    if v is None:
        return None
    return tok(f"!{pure(v)}") if pure(v) else not v


def recase(v: Any, options: str) -> Any:
    """Provider enums are case-sensitive, ARM's are not."""
    return {o.lower(): o for o in options.split()}.get(str(v).lower(), v) if v is not None else None


def when(cond: Any, v: Any) -> Any:
    return v if cond else None


def some(v: Any) -> Any:
    return v or None


def csv_list(v: Any) -> Optional[list]:
    if v is None or isinstance(v, list):
        return v
    return [x.strip() for x in v.split(",")]
