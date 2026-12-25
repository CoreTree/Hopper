"""Writes the generated Terraform files."""
from __future__ import annotations

import json
from collections import OrderedDict

from azure2tf.hcl import Block, hcl_block
from azure2tf.report import report_text
from azure2tf.tokens import tok

AZURERM_VERSION = "~> 4.55"
AZAPI_VERSION = "~> 2.0"


def render(c, imports: bool = True, split: bool = False) -> dict:
    files: "OrderedDict[str, str]" = OrderedDict()
    chunks: "OrderedDict[str, list]" = OrderedDict()
    for e in c.entries:
        chunks.setdefault(f"{e.service}.tf" if split else "main.tf", []).append(
            hcl_block("resource", Block(e.body, (e.tf_type, e.label))))
    main = [hcl_block("data", Block({"name": n}, ("azurerm_resource_group", label))) for label, n in c.data]
    text = "".join(x for v in chunks.values() for x in v) + str(c.outputs)
    if "data.azurerm_client_config" in text:
        main.insert(0, hcl_block("data", Block({}, ("azurerm_client_config", "current"))))
    if main:
        chunks["main.tf"] = main + chunks.get("main.tf", [])
    azapi = "azapi_" in text
    req = {"azurerm": {"source": "hashicorp/azurerm", "version": AZURERM_VERSION}}
    if azapi:
        req["azapi"] = {"source": "Azure/azapi", "version": AZAPI_VERSION}
    prov = [hcl_block("terraform", Block({"required_version": ">= 1.6.0", "required_providers": Block(req)})),
            hcl_block("provider", Block({"subscription_id": tok("var.subscription_id"), "features": Block()}, ("azurerm",)))]
    if azapi:
        prov.append(hcl_block("provider", Block({"subscription_id": tok("var.subscription_id")}, ("azapi",))))
    files["providers.tf"] = "\n".join(prov)
    files["variables.tf"] = c.vars.render()
    for name in sorted(chunks, key=lambda n: n != "main.tf"):
        files[name] = "\n".join(chunks[name])
    if imports:
        blocks = [hcl_block("import", Block({"to": tok(e.address), "id": e.import_id}))
                  for e in c.entries if e.import_id]
        if blocks:
            files["imports.tf"] = "\n".join(blocks)
    if c.outputs:
        files["outputs.tf"] = "\n".join(hcl_block("output", Block(
            {"value": v if v is not None else "", "sensitive": True if s else None}, (k,)))
            for k, (v, s) in c.outputs.items())
    need = [(n, s) for n, s in c.vars.vars.items() if "default" not in s]
    if need:
        files["terraform.tfvars.example"] = "".join(
            f"# {' '.join(s['desc'].split()) or 'template parameter without a value'}\n{n} = {'null' if s['type'] in ('any', 'number', 'bool') else json.dumps('')}\n\n"
            for n, s in need).rstrip() + "\n"
    files["CONVERSION_REPORT.md"] = report_text(c)
    return files
