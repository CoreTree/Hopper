"""Turns input JSON (ARM templates or resource JSON) into Resource objects."""
from __future__ import annotations

import re
from typing import Any, Callable, Optional

from azure2tf.arm.evaluator import Evaluator
from azure2tf.errors import ArmError
from azure2tf.ids import Scope, build_id, parse_id
from azure2tf.report import Report
from azure2tf.resource import Resource
from azure2tf.tokens import pure, sanitize, tok
from azure2tf.variables import Variables


class Loader:
    """Feeds every resource it finds to `add`, and template outputs to `outputs`."""

    def __init__(self, subscription_id: Optional[str], resource_group: Optional[str], keep_parameters: bool,
                 variables: Variables, report: Report, outputs: dict, add: Callable):
        self.sub, self.rg, self.keep = subscription_id, resource_group, keep_parameters
        self.vars, self.report, self.outputs, self.add = variables, report, outputs, add

    def load(self, doc: Any, params: Optional[dict] = None, source: str = "input"):
        if isinstance(doc, dict) and isinstance(doc.get("template"), dict):
            doc = doc["template"]
        if isinstance(doc, dict) and "resources" in doc and "id" not in doc:
            sub = self.sub or tok("var.subscription_id")
            schema = str(doc.get("$schema", "")).lower()
            rg = None if "subscriptiondeployment" in schema else (self.rg or tok("var.resource_group_name"))
            if params and isinstance(params.get("parameters"), dict):
                params = params["parameters"]
            self.template(doc, params or {}, Scope(sub, rg))
            return
        if isinstance(doc, dict) and "id" not in doc:
            doc = doc.get("value", doc.get("data", doc))
        items = doc if isinstance(doc, list) else [doc]
        if not items or not all(isinstance(x, dict) and "id" in x for x in items):
            raise ValueError(f"{source}: not an ARM template or Azure resource JSON "
                             "(expected `resources`, or objects with an `id`)")
        for x in items:
            rid = str(x["id"])
            is_rg = re.fullmatch(r"/subscriptions/[^/]+/resourceGroups/[^/]+", rid, re.I)
            if not is_rg and "/providers/" not in rid:
                raise ValueError(f"{source}: `{rid}` is not an Azure resource ID")
            if not is_rg and not isinstance(x.get("properties"), dict):
                self.report.skip(rid, "the JSON has no `properties`. `az resource list` and commands such as "
                                      "`az vm show` leave them out; use `az resource show --ids <id>`")
                continue
            self.add(Resource(rid, x, from_template=False))

    def template(self, t: dict, params: dict, scope: Scope):
        ev = Evaluator(t, params, scope, self.vars, self.report, inline=not self.keep)
        # Labels, conditions and loop counts always use the plain values.
        st = ev if not self.keep else Evaluator(t, params, scope, self.vars, self.report, inline=True)
        raw = t.get("resources") or []
        symbolic = isinstance(raw, dict)
        if symbolic:
            raw = [{**r, "\x00sym": k} for k, r in raw.items() if not r.get("existing")]
            for r in raw:  # so that reference('symbol') resolves
                if not r.get("copy"):
                    try:
                        ev.symbols[r["\x00sym"]] = self.resource_id(ev, r, None)
                    except ArmError:
                        pass
            st.symbols = ev.symbols
        for r in raw:
            self.template_resource(ev, st, r, None)
        for name, o in (t.get("outputs") or {}).items():
            if not isinstance(o, dict) or "value" not in o:
                self.report.skip(f"output `{name}`", "output loops are not supported")
                continue
            before = set(self.report.unresolved)
            val = ev.value(o["value"])
            new = set(self.report.unresolved) - before
            if pure(val) and pure(val)[4:] in new:
                # an output that only echoes something unknown is of no use
                src = self.report.unresolved.pop(pure(val)[4:])
                del self.vars.vars[pure(val)[4:]]
                self.report.skip(f"output `{name}`", f"no Terraform equivalent for `{src}`")
                continue
            secure = str(o.get("type", "")).lower().startswith("secure")
            self.outputs[sanitize(name, False)] = (val, secure)

    def resource_id(self, ev: Evaluator, r: dict, parent: Optional[tuple]) -> str:
        rtype, name = r["type"], ev.value(r["name"])
        if not isinstance(name, str):
            raise ArmError(f"resource name {r['name']} is not a string")
        if parent:
            # nested child: type and name are relative unless already complete
            if not rtype.lower().startswith(parent[0].lower() + "/") and "." not in rtype.split("/")[0]:
                rtype = f"{parent[0]}/{rtype}"
            if len(name.split("/")) < len(rtype.split("/")) - 1:
                name = f"{parent[1]}/{name}"
        names = name.split("/")
        if rtype.lower() == "microsoft.resources/resourcegroups":
            return f"{ev.scope.sub_id}/resourceGroups/{names[0]}"
        root = ev.scope.base
        if r.get("subscriptionId") or r.get("resourceGroup"):
            root = Scope(ev.value(r.get("subscriptionId")) or ev.scope.sub,
                         ev.value(r.get("resourceGroup")) or ev.scope.rg).base
        if r.get("scope"):
            s = ev.value(r["scope"])
            root = s if s.startswith("/subscriptions/") else build_id(
                ev.scope.base, "/".join([s.split("/")[0]] + s.split("/")[1::2]), s.split("/")[2::2])
        return build_id(root, rtype, names)

    def template_resource(self, ev, st, r: dict, parent: Optional[tuple]):
        copy = r.get("copy")
        if isinstance(copy, dict):
            n = st.value(copy["count"])
            if not isinstance(n, int):
                self.report.warn(f"Loop `{copy.get('name')}` ({r.get('type')}) has a count that is only known at "
                                 "deployment; one instance was converted.")
                n = 1
            body = {k: v for k, v in r.items() if k != "copy"}
            old = ev.loop, st.loop
            for i in range(n):
                ev.loop = st.loop = {**old[0], str(st.value(copy.get("name", ""))).lower(): i, "": i}
                self.template_resource(ev, st, body, parent)
            ev.loop, st.loop = old
            return
        what = f"{r.get('type')} `{r.get('name')}`"
        if "condition" in r:
            cond = st.value(r["condition"])
            if cond is False or str(cond).lower() == "false":
                self.report.skip(what, "its deployment condition is false")
                return
            if not isinstance(cond, bool) and str(cond).lower() != "true":
                self.report.warn(f"{what} is conditional on `{r['condition']}`, which is only known at deployment. "
                                 "It was converted unconditionally.")
        if str(r.get("type", "")).lower() == "microsoft.resources/deployments":
            return self.nested(ev, r, what)
        try:
            rid = self.resource_id(ev, r, parent)
            sid = rid if st is ev else self.resource_id(st, r, parent)
        except (ArmError, KeyError) as e:
            self.report.skip(what, f"could not work out its name: {e}")
            return
        raw = ev.value({k: v for k, v in r.items() if k not in (
            "resources", "condition", "dependsOn", "copy", "scope", "name", "type", "\x00sym", "comments",
            "resourceGroup", "subscriptionId", "metadata")})
        deps = [d for d in (ev.symbols.get(x, ev.value(x)) for x in r.get("dependsOn") or []) if isinstance(d, str)]
        res = Resource(rid, raw, parse_id(sid)["names"], deps)
        self.add(res)
        kids = r.get("resources") or []
        for kid in (kids.values() if isinstance(kids, dict) else kids):
            self.template_resource(ev, st, kid, (res.type, "/".join(res.names)))

    def nested(self, ev: Evaluator, r: dict, what: str):
        p = r.get("properties") or {}
        t = p.get("template")
        if not isinstance(t, dict):
            self.report.skip(what, "it is a linked template; download that template and pass it as another input")
            return
        scope = Scope(ev.value(r.get("subscriptionId")) or ev.scope.sub, ev.value(r.get("resourceGroup")) or ev.scope.rg)
        inner = str((p.get("expressionEvaluationOptions") or {}).get("scope", "outer")).lower() == "inner"
        if inner:
            given = {k: ({"value": ev.value(v["value"])} if "value" in v else v)
                     for k, v in (p.get("parameters") or {}).items()}
            self.template(t, given, scope)
        else:
            self.template({**t, "parameters": ev.t.get("parameters"), "variables": ev.t.get("variables")},
                          ev.params, scope)
