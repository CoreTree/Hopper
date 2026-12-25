"""Runs a conversion: load, restructure, map each resource, then link them."""
from __future__ import annotations

import json
import re
from collections import OrderedDict
from typing import Any, Optional

from azure2tf.arm.evaluator import SENSITIVE_ATTRS
from azure2tf.azapi import azapi_resource
from azure2tf.azure_types import API_VERSIONS, SKIP
from azure2tf.entry import Entry
from azure2tf.errors import Unsupported
from azure2tf.ids import build_id
from azure2tf.loader import Loader
from azure2tf.mappings import MAP
from azure2tf.redact import scrub
from azure2tf.references import References
from azure2tf.render import render
from azure2tf.report import Report
from azure2tf.resource import Props, Resource
from azure2tf.restructure import normalise
from azure2tf.tokens import has_token, pure, sanitize
from azure2tf.variables import Variables


class Converter:
    def __init__(self, subscription_id: Optional[str] = None, resource_group: Optional[str] = None,
                 keep_parameters: bool = False, manage_resource_group: bool = False,
                 location: Optional[str] = None, prefer_azapi: bool = False,
                 api_versions: Optional[dict] = None):
        self.sub, self.manage_rg, self.location = subscription_id, manage_resource_group, location
        self.prefer_azapi = prefer_azapi
        self.api_versions = {**API_VERSIONS, **{k.lower(): v for k, v in (api_versions or {}).items()}}
        self.vars, self.report = Variables(), Report()
        self.resources: list = []
        self.by_id: dict = {}
        self.outputs: dict = {}
        self.entries: list = []
        self.labels: set = set()
        self.current: Optional[Resource] = None
        self.tail_tags = None
        self.pending: list = []
        self.data: list = []        # (label, name) of resource groups read as data sources
        self.refs = References(self.vars, self.report)
        self.loader = Loader(subscription_id, resource_group, keep_parameters,
                             self.vars, self.report, self.outputs, self.add)

    def load(self, doc: Any, params: Optional[dict] = None, source: str = "input"):
        self.loader.load(doc, params, source)

    def render(self, imports: bool = True, split: bool = False) -> dict:
        return render(self, imports, split)

    def add(self, r: Resource):
        for pat, idpat, why in SKIP:
            if re.search(pat, r.kind) and (not idpat or re.search(idpat, r.key)):
                self.report.skip(f"{r.type} `{'/'.join(r.names)}`", why)
                return
        if r.key in self.by_id:
            return
        scrub(r, self.vars, self.report)
        self.by_id[r.key] = r
        self.resources.append(r)

    # -- helpers used by mappings -------------------------------------------
    def rg_name(self, r: Resource) -> str:
        rid = r.id[:r.id.lower().index("/providers/")]
        return f"\x03name|{rid}\x04"

    def parent_attr(self, r: Resource, attr: str) -> str:
        return f"\x03{attr}|{r.parent_id}\x04" if r.parent_id.lower() in self.by_id else r.parent_id.split("/")[-1]

    @staticmethod
    def link_id(rid: str) -> str:
        return rid

    def missing(self, r: Resource, name: str, desc: str, type: str = "string", sensitive: bool = False) -> str:
        if not sensitive:
            self.report.warn(f"{r.type} `{r.name}`: `{name}` is not in the export; set it in terraform.tfvars.")
        return self.vars.add("_".join(r.label_names) + "_" + name, type, desc, sensitive)

    def extra(self, tf_type: str, suffix: str, body: dict, import_id: str) -> str:
        label = self.unique(tf_type, "_".join(self.current.label_names + ([suffix] if suffix else [])))
        self.pending.append((tf_type, label, body, import_id))
        return f"{tf_type}.{label}"

    def unique(self, tf_type: str, name: str) -> str:
        stem = label = sanitize(name)
        n = 2
        while (tf_type, label) in self.labels:
            label, n = f"{stem}_{n}", n + 1
        self.labels.add((tf_type, label))
        return label

    # -- conversion ---------------------------------------------------------
    def convert(self):
        normalise(self)
        todo = []
        for r in self.resources:
            self.current, self.pending, self.tail_tags = r, [], None
            built = None
            if r.kind in MAP and not self.prefer_azapi:
                saved = set(self.labels), OrderedDict(self.vars.vars), list(self.report.warnings)
                try:
                    built = self.native(r)
                except Unsupported as e:
                    self.labels, self.vars.vars, self.report.warnings = saved
                    self.pending = []
                    self.report.warn(f"{r.type} `{r.name}` uses azapi_resource because {e}.")
            if built is None:
                built = azapi_resource(self, r)
                for f in r.folded:   # folded children need their own resource after all
                    self.refs.alias.pop(f.key, None)
            tf_type, body = built
            r.tf_type, r.label = tf_type, self.unique(tf_type, "_".join(r.label_names))
            r.address = f"{tf_type}.{r.label}"
            self.refs.address_of[r.key] = r.address
            service = r.type.split("/")[0].split(".")[-1].lower()
            todo.append((r, Entry(tf_type, r.label, body, self.import_id(r, tf_type), service), self.pending, service))
            if tf_type.startswith("azapi_"):
                for f in r.folded:
                    self.pending = []
                    ftype, fbody = azapi_resource(self, f)
                    f.label = self.unique(ftype, "_".join(f.label_names))
                    f.address = f"{ftype}.{f.label}"
                    f.mode = "azapi"
                    self.by_id[f.key] = f
                    self.refs.address_of[f.key] = f.address
                    todo.append((f, Entry(ftype, f.label, fbody, self.import_id(f, ftype), service), [], service))
        self.resources = [t[0] for t in todo]
        self.group_scopes()

        for r, e, _, _ in todo:
            e.body = self.refs.link(e.body, e.address)
        for r, e, extras, service in todo:
            self.refs.depends(r, e, self.resources, self.by_id)
            self.entries.append(e)
            for tf_type, label, body, imp in extras:
                x = Entry(tf_type, label, body, imp, service)
                x.body = self.refs.link(body, x.address)
                self.entries.append(x)
        self.outputs = {k: (self.refs.link(v, None), s or any(a in str(v) for a in SENSITIVE_ATTRS) or self.is_sensitive(v))
                        for k, (v, s) in self.outputs.items()}

    def is_sensitive(self, v: Any) -> bool:
        names = re.findall(r"\x01var\.(\w+)", json.dumps(v, ensure_ascii=False).replace("\\u0001", "\x01"))
        return any(self.vars.vars.get(n, {}).get("sensitive") for n in names)

    def native(self, r: Resource) -> tuple:
        top = Props({k: v for k, v in r.raw.items() if k != "properties"})
        p = Props(r.raw.get("properties"))
        top.ignore("id", "name", "type", "apiVersion", "etag", "resourceGroup", "systemData",
                   "subscriptionId", "tenantId", "changedTime", "createdTime")
        tf_type, body = MAP[r.kind][1](self, r, top, p)
        top.get("tags")
        if self.tail_tags or (tf_type == "azurerm_resource_group" and top.get("tags")):
            body = {**body, "tags": self.tail_tags or top.get("tags")}
        left = [(k, v) for k, v in top.leftovers()] + [("properties." + k, v) for k, v in p.leftovers()]
        if left:
            r.leftovers = left
        r.mode = "azurerm"
        return tf_type, {k: v for k, v in body.items() if v is not None}

    def import_id(self, r: Resource, tf_type: str) -> Optional[str]:
        if tf_type == "azapi_update_resource":
            return None
        rid = r.id
        if tf_type == "azapi_resource":
            return f"{rid}?api-version={r.api or self.api_versions.get(r.kind)}" if (
                r.api or r.kind in self.api_versions) else None
        # azurerm's ID parsers are case-sensitive
        rid = re.sub(r"^/subscriptions/([^/]+)/resourcegroups/", r"/subscriptions/\1/resourceGroups/", rid, flags=re.I)
        if "/providers/" in rid:
            canon = MAP[r.kind][0].replace("Microsoft.Web/serverfarms", "Microsoft.Web/serverFarms")
            rid = build_id(rid.rpartition("/providers/")[0], canon, r.names)
        return rid

    def group_scopes(self):
        """A resource or data source for each resource group in use."""
        groups: "OrderedDict[str, str]" = OrderedDict()
        for r in self.resources:
            m = re.match(r"/subscriptions/[^/]+/resourceGroups/[^/]+", r.id, re.I)
            if m and m[0].lower() not in self.by_id:
                groups.setdefault(m[0].lower(), m[0])
        subs = {re.match(r"/subscriptions/([^/]+)", r.id, re.I)[1].lower() for r in self.resources
                if r.id.lower().startswith("/subscriptions/")}
        if len(subs) > 1:
            self.report.warn("The input spans several subscriptions, but the generated provider targets one. "
                             "Split the input or add provider aliases.")
        first = next((re.match(r"/subscriptions/([^/]+)", r.id, re.I)[1] for r in self.resources
                      if r.id.lower().startswith("/subscriptions/")), None)
        known = self.sub or (first if first and not has_token(first) else None)
        spec = {"default": known} if known else {}
        self.vars.add("subscription_id", "string", "Azure subscription ID", **spec)
        self.vars.vars.move_to_end("subscription_id", last=False)
        for low, rid in groups.items():
            name = rid.split("/")[-1]
            label = self.unique("azurerm_resource_group", "main" if len(groups) == 1 else name)
            if has_token(name) and pure(name) == "var.resource_group_name":
                self.vars.add("resource_group_name", "string", "Name of the resource group")
            if self.manage_rg:
                loc = self.location
                if not loc:
                    loc = self.vars.add(f"{label}_location", "string", f"Azure region of resource group {name}"
                                        if not has_token(name) else "Azure region of the resource group")
                e = Entry("azurerm_resource_group", label, {"name": name, "location": loc}, rid, "main")
                self.entries.append(e)
                self.refs.address_of[low] = e.address
            else:
                self.data.append((label, name))
                self.refs.address_of[low] = f"data.azurerm_resource_group.{label}"
