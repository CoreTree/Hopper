"""Collects warnings and skipped items, and writes CONVERSION_REPORT.md."""
from __future__ import annotations

import json
from collections import OrderedDict

from azure2tf.tokens import TOKEN


class Report:
    def __init__(self):
        self.warnings: list = []
        self.skipped: list = []
        self.leftovers: "OrderedDict[str, list]" = OrderedDict()
        self.unresolved: "OrderedDict[str, str]" = OrderedDict()

    def warn(self, msg: str):
        msg = TOKEN.sub(lambda m: "${" + m[1] + "}", msg)
        if msg not in self.warnings:
            self.warnings.append(msg)

    def skip(self, what: str, why: str):
        what = TOKEN.sub(lambda m: "${" + m[1] + "}", what)
        self.skipped.append((what, why))


def report_text(c) -> str:
    rep = c.report
    n = sum(r.mode == "azurerm" for r in c.resources)
    need = [k for k, s in c.vars.vars.items() if "default" not in s]
    out = ["# Conversion report", "",
           f"{len(c.resources)} Azure resources converted: {n} to azurerm, {len(c.resources) - n} to azapi. "
           f"{len(rep.skipped)} skipped.", ""]

    def cell(s):
        s = TOKEN.sub(lambda m: "${" + m[1] + "}", s if isinstance(s, str) else json.dumps(s))
        return s.replace("|", "\\|").replace("\n", " ")
    if rep.warnings:
        out += ["## Needs attention", ""] + [f"- {w}" for w in rep.warnings] + [""]
    if need:
        out += ["## Variables you must set", ""] + [
            f"- `{k}`: {cell(c.vars.vars[k]['desc']) or 'template parameter without a value'}" for k in need] + [""]
    left = [(r, x) for r in c.resources for x in getattr(r, "leftovers", []) if r.mode == "azurerm"]
    if left:
        out += ["## Settings not carried over", "",
                "Present in the export, but not mapped by this tool. Many are defaults; check them against `terraform plan`.",
                "", "| Resource | Setting | Value |", "|---|---|---|"]
        out += [f"| `{r.address}` | `{k}` | `{cell(v)[:80]}` |" for r, (k, v) in left] + [""]
    if rep.skipped:
        out += ["## Skipped", "", "| Item | Reason |", "|---|---|"]
        out += [f"| {cell(a)} | {cell(b)} |" for a, b in rep.skipped] + [""]
    out += ["## Resources", "", "| Azure resource | Terraform address |", "|---|---|"]
    out += [f"| {r.type} `{cell('/'.join(r.names))}` | `{r.address}` |" for r in c.resources]
    return "\n".join(out) + "\n"
