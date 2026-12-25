"""ARM template functions that can be computed without Azure."""
from __future__ import annotations

import base64
import json
import re
from typing import Any
from urllib.parse import quote

from azure2tf.errors import ArmError
from azure2tf.ids import Scope, build_id
from azure2tf.resource import MISSING, ci_get
from azure2tf.tokens import has_token, tok


def arm_str(v: Any) -> str:
    if isinstance(v, bool):
        return "True" if v else "False"
    return v if isinstance(v, str) else json.dumps(v, separators=(",", ":"))


def f_concat(ev, *a):
    if a and all(isinstance(x, list) for x in a):
        return [y for x in a for y in x]
    if any(isinstance(x, (list, dict)) for x in a):
        raise ArmError("concat")
    return "".join(arm_str(x) for x in a)


def f_format(ev, fmt, *a):
    if has_token(fmt):
        raise ArmError("format")

    def sub(m):
        if m[0] in ("{{", "}}"):
            return m[0][0]
        v, spec = a[int(m[1])], m[2]
        if not spec:
            return arm_str(v)
        d = re.fullmatch(r"[Dd](\d+)|(0+)", spec)
        if not d or not isinstance(v, int):
            raise ArmError("format")
        return str(v).zfill(int(d[1]) if d[1] else len(d[2]))
    return re.sub(r"\{\{|\}\}|\{(\d+)(?::([^}]*))?\}", sub, fmt)


def f_resource_id(ev, *a):
    i = next(i for i, x in enumerate(a) if isinstance(x, str) and "/" in x and "." in x.split("/")[0]
             and not x.startswith("/"))
    pre, rtype, names = a[:i], a[i], [arm_str(x) for x in a[i + 1:]]
    names = [p for n in names for p in n.split("/")]
    sub, rg = ev.scope.sub, ev.scope.rg
    if len(pre) == 2:
        sub, rg = pre
    elif len(pre) == 1:
        guid = re.fullmatch(r"[0-9a-fA-F-]{36}", pre[0])
        sub, rg = (pre[0], None) if guid and not ev.scope.rg else (sub, pre[0])
    if rtype.lower() == "microsoft.resources/resourcegroups":
        return f"/subscriptions/{sub}/resourceGroups/{names[0]}"
    return build_id(Scope(sub, rg).base, rtype, names)


def f_sub_resource_id(ev, *a):
    a = list(a)
    sub = a.pop(0) if "/" not in a[0] else ev.scope.sub
    if a[0].lower() == "microsoft.resources/resourcegroups":
        return f"/subscriptions/{sub}/resourceGroups/{a[1]}"
    return build_id(f"/subscriptions/{sub}", a[0], [arm_str(x) for x in a[1:]])


def f_rg(ev):
    s = ev.scope
    rid = s.base
    return {"id": rid, "name": s.rg or "", "type": "Microsoft.Resources/resourceGroups",
            "location": f"\x03location|{rid}\x04", "tags": {}}


def f_copyindex(ev, *a):
    a = list(a)
    name = a.pop(0).lower() if a and isinstance(a[0], str) else ""
    return ev.loop[name] + (a[0] if a else 0)


def f_union(ev, *a):
    if isinstance(a[0], dict):
        out: dict = {}
        for d in a:
            for k, v in d.items():
                out[k] = f_union(ev, out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
        return out
    out = []
    for x in a:
        out += [y for y in x if y not in out]
    return out


def f_eq(ev, a, b):
    if isinstance(a, bool) != isinstance(b, bool):
        return False
    return a == b


def f_bool(ev, v):
    return v if isinstance(v, bool) else str(v).lower() in ("true", "1")


def f_contains(ev, c, x):
    if isinstance(c, dict):
        return ci_get(c, x, MISSING) is not MISSING
    return x in c


def f_substring(ev, s, i, n=None):
    if i > len(s) or (n is not None and i + n > len(s)):
        raise ArmError("substring")
    return s[i:] if n is None else s[i:i + n]


def f_split(ev, s, d):
    return re.split("|".join(map(re.escape, d if isinstance(d, list) else [d])), s)


def f_div(ev, a, b):
    q = abs(a) // abs(b)
    return q if (a < 0) == (b < 0) else -q


def f_empty(ev, v):
    return v is None or v == "" or v == [] or v == {}


def f_minmax(fn):
    return lambda ev, *a: fn(a[0] if isinstance(a[0], list) else a)


# name -> (function, accepts Terraform tokens as arguments)
FUNCS: dict = {
    "concat": (f_concat, True), "format": (f_format, True),
    "resourceid": (f_resource_id, True), "subscriptionresourceid": (f_sub_resource_id, True),
    "tenantresourceid": (lambda ev, t, *n: build_id("", t, list(n)), True),
    "extensionresourceid": (lambda ev, b, t, *n: build_id(b, t, list(n)), True),
    "resourcegroup": (f_rg, True),
    "subscription": (lambda ev: {"id": ev.scope.sub_id, "subscriptionId": ev.scope.sub,
                                 "tenantId": tok("data.azurerm_client_config.current.tenant_id")}, True),
    "tenant": (lambda ev: {"tenantId": tok("data.azurerm_client_config.current.tenant_id")}, True),
    "copyindex": (f_copyindex, True),
    "createarray": (lambda ev, *a: list(a), True),
    "createobject": (lambda ev, *a: dict(zip(a[::2], a[1::2])), True),
    "array": (lambda ev, v: v if isinstance(v, list) else [v], True),
    "string": (lambda ev, v: arm_str(v), True),
    "union": (f_union, True),
    "null": (lambda ev: None, True), "true": (lambda ev: True, True), "false": (lambda ev: False, True),
    "json": (lambda ev, s: json.loads(s), False),
    "tolower": (lambda ev, s: s.lower(), False), "toupper": (lambda ev, s: s.upper(), False),
    "trim": (lambda ev, s: s.strip(), False),
    "replace": (lambda ev, s, a, b: s.replace(a, b), False),
    "substring": (f_substring, False), "split": (f_split, False),
    "join": (lambda ev, a, d: d.join(arm_str(x) for x in a), True),
    "startswith": (lambda ev, s, p: s.lower().startswith(p.lower()), False),
    "endswith": (lambda ev, s, p: s.lower().endswith(p.lower()), False),
    "indexof": (lambda ev, s, p: s.lower().find(p.lower()), False),
    "lastindexof": (lambda ev, s, p: s.lower().rfind(p.lower()), False),
    "padleft": (lambda ev, s, n, c=" ": arm_str(s).rjust(n, c), False),
    "length": (lambda ev, v: len(v), False), "empty": (f_empty, False),
    "contains": (f_contains, False), "coalesce": (lambda ev, *a: next((x for x in a if x is not None), None), True),
    "first": (lambda ev, v: v[0], False), "last": (lambda ev, v: v[-1], False),
    "take": (lambda ev, v, n: v[:max(n, 0)], False), "skip": (lambda ev, v, n: v[max(n, 0):], False),
    "range": (lambda ev, s, n: list(range(s, s + n)), False),
    "intersection": (lambda ev, a, *r: [x for x in a if all(x in y for y in r)], False),
    "equals": (f_eq, False), "not": (lambda ev, v: not v, False),
    "and": (lambda ev, *a: all(a), False), "or": (lambda ev, *a: any(a), False),
    "greater": (lambda ev, a, b: a > b, False), "greaterorequals": (lambda ev, a, b: a >= b, False),
    "less": (lambda ev, a, b: a < b, False), "lessorequals": (lambda ev, a, b: a <= b, False),
    "add": (lambda ev, a, b: a + b, False), "sub": (lambda ev, a, b: a - b, False),
    "mul": (lambda ev, a, b: a * b, False), "div": (f_div, False),
    "mod": (lambda ev, a, b: a - b * f_div(ev, a, b), False),
    "int": (lambda ev, v: int(v), False), "bool": (f_bool, False),
    "min": (f_minmax(min), False), "max": (f_minmax(max), False),
    "base64": (lambda ev, s: base64.b64encode(s.encode()).decode(), False),
    "base64tostring": (lambda ev, s: base64.b64decode(s).decode(), False),
    "uri": (lambda ev, a, b: a.rstrip("/") + "/" + b.lstrip("/"), True),
    "uricomponent": (lambda ev, s: quote(s, safe="-_.!~*'()"), False),
}
