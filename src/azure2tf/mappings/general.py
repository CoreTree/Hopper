"""Resource groups and managed identities."""
from __future__ import annotations

from azure2tf.mappings.registry import base, maps


@maps("Microsoft.Resources/resourceGroups")
def m_rg(c, r, top, p):
    return "azurerm_resource_group", {
        "name": r.name, "location": top.get("location") or c.missing(r, "location", "Azure region"),
        "managed_by": top.get("managedBy")}


@maps("Microsoft.ManagedIdentity/userAssignedIdentities")
def m_uai(c, r, top, p):
    p.ignore("principalId", "clientId", "tenantId", "isolationScope")
    return "azurerm_user_assigned_identity", base(c, r, top)
