"""Reshapes ARM's resource list to match how Terraform splits things up."""
from __future__ import annotations

from azure2tf.ids import build_id
from azure2tf.mappings.compute import vm_blocker
from azure2tf.resource import Props, Resource, ci_get


def normalise(c):
    """Split inline subnets out, fold rules and routes in, drop OS disks owned by a VM."""
    for r in list(c.resources):
        props = r.raw.get("properties") or {}
        if r.kind == "microsoft.network/virtualnetworks":
            for prop, t in (("subnets", "subnets"), ("virtualNetworkPeerings", "virtualNetworkPeerings")):
                kids = ci_get(props, prop)
                if not isinstance(kids, list):
                    continue
                for s in kids:
                    rid = f"{r.id}/{t}/{s['name']}"
                    twin = c.by_id.get(rid.lower())
                    if twin:   # exported both inline and separately: combine them
                        twin.raw["properties"] = {**(s.get("properties") or {}), **(twin.raw.get("properties") or {})}
                    else:
                        c.add(Resource(rid, {"apiVersion": r.api, "properties": s.get("properties") or {}},
                                          r.label_names + [s["name"]], from_template=r.from_template))
                props.pop(next(k for k in props if k.lower() == prop.lower()))
            r.depends = []   # these only existed for the inline subnets
        elif r.kind.startswith(("microsoft.storage/storageaccounts/blobservices/",
                                "microsoft.storage/storageaccounts/fileservices/")):
            r.depends = [d for d in r.depends if not d.lower().endswith("services/default")]
    for r in list(c.resources):
        parent = c.by_id.get(r.parent_id.lower())
        if not parent:
            continue
        prop = {"microsoft.network/networksecuritygroups/securityrules": "securityRules",
                "microsoft.network/routetables/routes": "routes"}.get(r.kind)
        if prop:
            have = parent.raw.setdefault("properties", {}).setdefault(prop, [])
            if not isinstance(have, list):
                continue
            if not any(x.get("name", "").lower() == r.name.lower() for x in have):
                have.append({"name": r.name, "properties": r.raw.get("properties") or {}})
        elif r.kind == "microsoft.network/privateendpoints/privatednszonegroups" and not c.prefer_azapi:
            parent.folded.append(r)
        else:
            continue
        c.resources.remove(r)
        del c.by_id[r.key]
        c.refs.alias[r.key] = parent.key
    if c.prefer_azapi:
        return
    for r in list(c.resources):
        if r.kind == "microsoft.compute/virtualmachines" and not vm_blocker(r):
            d = Props(r.raw["properties"]).get("storageProfile.osDisk") or {}
            did = str((d.get("managedDisk") or {}).get("id") or build_id(
                r.id[:r.id.lower().index("/providers/")], "Microsoft.Compute/disks", [d.get("name") or "?"]))
            disk = c.by_id.get(did.lower())
            if disk:
                c.resources.remove(disk)   # stays in by_id so the VM can read its SKU
                c.refs.alias[disk.key] = r.key
                c.report.skip(f"{disk.type} `{disk.name}`", f"managed as the OS disk of VM `{r.name}`")
