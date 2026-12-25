"""The fallback: any resource as an azapi_resource with its original body."""
from __future__ import annotations

from azure2tf.azure_types import SINGLETON, SQL_SINGLETON
from azure2tf.mappings import identity, some
from azure2tf.resource import Props, READONLY, Resource


def azapi_resource(c, r: Resource) -> tuple:
    r.mode = "azapi"
    api = r.api or c.api_versions.get(r.kind)
    if not api:
        api = "REPLACE_WITH_API_VERSION"
        c.report.warn(f"{r.type} `{r.name}`: no API version in the export. Replace REPLACE_WITH_API_VERSION, "
                         f"or rerun with `--api-version {r.type}=<version>`.")
    elif not r.api:
        c.report.warn(f"{r.type} `{r.name}`: no API version in the export, so {api} was assumed.")

    def clean(v):
        if isinstance(v, dict):
            return {k: clean(x) for k, x in v.items() if x is not None and k.lower() not in ("provisioningstate", "etag")}
        return [clean(x) for x in v] if isinstance(v, list) else v

    meta = {"id", "name", "type", "apiversion", "location", "tags", "identity", "etag", "systemdata",
            "resourcegroup", "subscriptionid", "tenantid", "changedtime", "createdtime", "provisioningstate"}
    content = {k: clean(v) for k, v in r.raw.items() if k.lower() not in meta and v is not None}
    if isinstance(content.get("properties"), dict):
        content["properties"] = {k: v for k, v in content["properties"].items() if k.lower() not in READONLY}
    singleton = SINGLETON.search(r.kind) or (
        r.kind.startswith("microsoft.sql/servers/") and SQL_SINGLETON.match(r.name))
    body = {"type": f"{r.type}@{api}"}
    if singleton:
        content = {k: v for k, v in content.items() if k.lower() == "properties"}
        return "azapi_update_resource", {**body, "resource_id": r.id if r.parent_id.lower() not in c.by_id
                                         else f"{r.parent_id}/{r.type.split('/')[-1]}/{r.name}", "body": content}
    body.update({"name": r.name, "parent_id": r.parent_id, "location": r.raw.get("location"),
                 "body": content, "schema_validation_enabled": False,
                 "tags": some(r.raw.get("tags")), "identity": identity(Props(r.raw))})
    return "azapi_resource", {k: v for k, v in body.items() if v is not None}
