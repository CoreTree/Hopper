"""Evaluates ARM expressions, parameters and variables for one template."""
from __future__ import annotations

import re
from typing import Any, Optional

from azure2tf.errors import ArmError
from azure2tf.hcl import IDENT
from azure2tf.ids import Scope, parse_id
from azure2tf.redact import SECRET_KEY, SECRET_VALUE
from azure2tf.report import Report
from azure2tf.resource import MISSING, ci_get
from azure2tf.tokens import has_token, pure, sanitize, tok
from azure2tf.variables import Variables
from azure2tf.arm.functions import FUNCS
from azure2tf.arm.parser import parse_expression

# reference()/listKeys() results that native resources expose as attributes.
LATE_ATTRS = {
    ("microsoft.storage/storageaccounts", "primaryendpoints.blob"): "primary_blob_endpoint",
    ("microsoft.storage/storageaccounts", "primaryendpoints.file"): "primary_file_endpoint",
    ("microsoft.storage/storageaccounts", "primaryendpoints.queue"): "primary_queue_endpoint",
    ("microsoft.storage/storageaccounts", "primaryendpoints.table"): "primary_table_endpoint",
    ("microsoft.storage/storageaccounts", "primaryendpoints.web"): "primary_web_endpoint",
    ("microsoft.storage/storageaccounts", "keys.0.value"): "primary_access_key",
    ("microsoft.storage/storageaccounts", "keys.1.value"): "secondary_access_key",
    ("microsoft.keyvault/vaults", "vaulturi"): "vault_uri",
    ("microsoft.managedidentity/userassignedidentities", "principalid"): "principal_id",
    ("microsoft.managedidentity/userassignedidentities", "clientid"): "client_id",
    ("microsoft.managedidentity/userassignedidentities", "tenantid"): "tenant_id",
    ("microsoft.operationalinsights/workspaces", "customerid"): "workspace_id",
    ("microsoft.operationalinsights/workspaces", "primarysharedkey"): "primary_shared_key",
    ("microsoft.insights/components", "connectionstring"): "connection_string",
    ("microsoft.insights/components", "instrumentationkey"): "instrumentation_key",
    ("microsoft.network/publicipaddresses", "ipaddress"): "ip_address",
    ("microsoft.network/publicipaddresses", "dnssettings.fqdn"): "fqdn",
    ("microsoft.containerregistry/registries", "loginserver"): "login_server",
    ("microsoft.sql/servers", "fullyqualifieddomainname"): "fully_qualified_domain_name",
}


SENSITIVE_ATTRS = {"primary_access_key", "secondary_access_key", "primary_shared_key",
                   "connection_string", "instrumentation_key"}


class Evaluator:
    """Evaluates ARM expressions for one template.

    inline=True substitutes known parameter values. Otherwise parameters with
    defaults stay as Terraform variables.
    """

    def __init__(self, template: dict, params: dict, scope: Scope, variables: Variables,
                 report: Report, inline: bool = True):
        self.t, self.params, self.scope = template, params, scope
        self.vars, self.report, self.inline = variables, report, inline
        self.pdefs = {k.lower(): (k, v) for k, v in (template.get("parameters") or {}).items()}
        self.vdefs = {k.lower(): v for k, v in (template.get("variables") or {}).items()}
        for c in (template.get("variables") or {}).get("copy") or []:
            self.vdefs[c["name"].lower()] = {"copy": [c]}
        self.cache: dict = {}
        self.busy: set = set()
        self.loop: dict = {}
        self.symbols: dict = {}

    # -- whole values -------------------------------------------------------
    def value(self, v: Any) -> Any:
        if isinstance(v, str):
            if v.startswith("[["):
                return v[1:]
            if v.startswith("[") and v.endswith("]") and len(v) > 2:
                src = v[1:-1]
                try:
                    return self.node(parse_expression(src), src)
                except ArmError as e:
                    return self.placeholder(src, str(e))
            return v
        if isinstance(v, list):
            return [self.value(x) for x in v]
        if isinstance(v, dict):
            out = {}
            for k, x in v.items():
                if k == "copy" and isinstance(x, list) and all(
                        isinstance(c, dict) and "input" in c for c in x):
                    for c in x:
                        out[c["name"]] = self.expand(c)
                else:
                    k = self.value(k)
                    out[k if isinstance(k, str) else str(k)] = self.value(x)
            return out
        return v

    def expand(self, c: dict) -> list:
        n = self.value(c["count"])
        if not isinstance(n, int):
            self.report.warn(f"Property loop `{c['name']}` has a count that is only known at "
                             "deployment; one iteration was converted.")
            n = 1
        saved, out = self.loop, []
        for i in range(n):
            self.loop = {**saved, c["name"].lower(): i, "": i}
            out.append(self.value(c["input"]))
        self.loop = saved
        return out

    def placeholder(self, src: str, why: str = "") -> str:
        sensitive = bool(re.search(r"\blist\w*\(|getSecret\(", src))
        for name, s in self.report.unresolved.items():
            if s == src and "copyIndex" not in src:
                return tok(f"var.{name}")
        words = re.findall(r"[A-Za-z]\w+", re.sub(r"'[^']*'", "", src))
        stem = "_".join(w for w in words if w.lower() not in
                        {"parameters", "variables", "concat", "resourceid", "resourcegroup"})
        idx = f" (copyIndex {self.loop['']})" if "copyIndex" in src and self.loop else ""
        t = self.vars.add("arm_" + (stem or "value")[:40], "any",
                          f"Value of ARM expression: {src}{idx}", sensitive)
        self.report.unresolved[pure(t)[4:]] = src + idx
        return t

    # -- expression nodes ---------------------------------------------------
    def node(self, n: tuple, src: str) -> Any:
        if n[0] == "lit":
            return n[3]
        if n[0] == "get":
            return self.access(n, src)
        return self.call(n, src)

    def access(self, n: tuple, src: str) -> Any:
        path, root = [], n
        while root[0] == "get":
            path.insert(0, self.node(root[4], src))
            root = root[3]
        fn = root[3].lower() if root[0] == "call" else ""
        if fn == "reference" or fn.startswith("list"):
            late = self.late(root, path, src)
            return late or self.placeholder(src[n[1]:n[2]])
        base = self.node(root, src)
        for key in path:
            if isinstance(base, str) and pure(base):
                e = pure(base)
                if isinstance(key, int):
                    base = tok(f"{e}[{key}]")
                elif isinstance(key, str) and IDENT.match(key):
                    base = tok(f"{e}.{key}")
                else:
                    return self.placeholder(src[n[1]:n[2]])
            elif isinstance(base, dict) and isinstance(key, str):
                hit = ci_get(base, key, MISSING)
                if hit is MISSING:
                    return self.placeholder(src[n[1]:n[2]])
                base = hit
            elif isinstance(base, list) and isinstance(key, int) and key < len(base):
                base = base[key]
            else:
                return self.placeholder(src[n[1]:n[2]])
        return base

    def late(self, root: tuple, path: list, src: str) -> Optional[str]:
        if not root[4]:
            return None
        rid = self.node(root[4][0], src)
        rid = self.symbols.get(rid, rid)
        if not isinstance(rid, str) or "\x03" in rid:
            return None
        if "/providers/" not in rid:
            return None
        parts = [str(p).lower() for p in path]
        if parts[:1] == ["properties"]:
            parts = parts[1:]
        attr = LATE_ATTRS.get((parse_id(rid)["type"].lower(), ".".join(parts)))
        return f"\x03{attr}|{rid}\x04" if attr else None

    def call(self, n: tuple, src: str) -> Any:
        fn, text = n[3].lower(), src[n[1]:n[2]]
        raw = n[4]
        if fn == "if" and len(raw) == 3:
            c = self.node(raw[0], src)
            if isinstance(c, bool):
                return self.node(raw[1 if c else 2], src)
            return self.placeholder(text)
        if fn == "reference" or fn.startswith("list") or fn in (
                "uniquestring", "guid", "newguid", "utcnow", "deployment", "environment",
                "providers", "pickzones", "getsecret", "managementgroup"):
            return self.placeholder(text)
        args = [self.node(a, src) for a in raw]
        if fn == "parameters":
            return self.parameter(args[0])
        if fn == "variables":
            return self.variable(args[0], text)
        if fn in FUNCS:
            f, token_ok = FUNCS[fn]
            if not token_ok and has_token(args):
                return self.placeholder(text)
            try:
                return f(self, *args)
            except Exception:  # wrong arity or types: leave it to the user
                return self.placeholder(text)
        return self.placeholder(text)

    def parameter(self, name: str) -> Any:
        key = str(name).lower()
        if key in self.cache:
            return self.cache[key]
        if key not in self.pdefs or key in self.busy:
            raise ArmError(f"parameter '{name}' is not defined")
        orig, d = self.pdefs[key]
        ptype = str(d.get("type", "string")).lower()
        secure = ptype.startswith("secure")
        desc = (d.get("metadata") or {}).get("description", "") or ""
        tf_type = {"string": "string", "securestring": "string", "int": "number",
                   "bool": "bool"}.get(ptype, "any")
        self.busy.add(key)
        try:
            supplied = ci_get(self.params, orig, MISSING)
            if isinstance(supplied, dict) and "reference" in supplied and "value" not in supplied:
                secure = True  # Key Vault reference
            elif isinstance(supplied, dict) and set(supplied) <= {"value", "metadata"} and "value" in supplied:
                supplied = supplied["value"]
            val = supplied if supplied is not MISSING else (
                self.value(d["defaultValue"]) if d.get("defaultValue") is not None else None)
            # a secret-looking name is only treated as a secret when it holds a literal
            if not secure and isinstance(val, str) and val and not has_token(val) and (
                    SECRET_KEY.search(orig) or SECRET_VALUE.search(val)):
                secure = True
            if secure:
                if val not in (None, "", {}) and not has_token(val):
                    self.report.warn(f"Parameter `{orig}` holds a secret. Its value was left out; "
                                     f"set `var.{sanitize(orig, False)}` yourself.")
                out = self.vars.add(orig, tf_type, desc, True)
            elif val is None:
                if d.get("nullable") or "defaultValue" in d and supplied is MISSING and ptype != "string":
                    out = None
                else:
                    out = self.vars.add(orig, tf_type, desc)
            elif self.inline or has_token(val):
                out = val
            else:
                out = self.vars.add(orig, tf_type, desc, default=val)
        finally:
            self.busy.discard(key)
        self.cache[key] = out
        return out

    def variable(self, name: str, text: str) -> Any:
        key = str(name).lower()
        if key not in self.vdefs or key in self.busy:
            return self.placeholder(text)
        self.busy.add(key)
        try:
            v = self.value(self.vdefs[key])
            if isinstance(self.vdefs[key], dict) and list(self.vdefs[key]) == ["copy"] and key in {
                    k.lower() for k in v}:
                v = ci_get(v, name)
            return v
        finally:
            self.busy.discard(key)
