"""Key Vaults."""
from __future__ import annotations

from typing import Optional

from azure2tf.hcl import Block
from azure2tf.resource import Props
from azure2tf.tokens import has_token, tok
from azure2tf.mappings.registry import base, is_on, maps, recase, some

KV_PERMS = {
    "key": "Backup Create Decrypt Delete Encrypt Get Import List Purge Recover Restore Sign UnwrapKey "
           "Update Verify WrapKey Release Rotate GetRotationPolicy SetRotationPolicy",
    "secret": "Backup Delete Get List Purge Recover Restore Set",
    "certificate": "Backup Create Delete DeleteIssuers Get GetIssuers Import List ListIssuers "
                   "ManageContacts ManageIssuers Purge Recover Restore SetIssuers Update",
    "storage": "Backup Delete DeleteSAS Get GetSAS List ListSAS Purge Recover RegenerateKey Restore "
               "Set SetSAS Update"}


def kv_perms(a: Props, kind: str) -> Optional[list]:
    v = a.get("permissions." + {"key": "keys", "secret": "secrets", "certificate": "certificates"}.get(kind, kind)) or []
    if any(str(x).lower() == "all" for x in v):
        return KV_PERMS[kind].split()
    return some([recase(x, KV_PERMS[kind]) for x in v])


@maps("Microsoft.KeyVault/vaults")
def m_kv(c, r, top, p):
    b = base(c, r, top)
    b["tenant_id"] = p.get("tenantId") or tok("data.azurerm_client_config.current.tenant_id")
    b["sku_name"] = str(p.get("sku.name", "standard"))
    b["sku_name"] = b["sku_name"] if has_token(b["sku_name"]) else b["sku_name"].lower()
    b["rbac_authorization_enabled"] = p.get("enableRbacAuthorization")
    b["enabled_for_deployment"] = p.get("enabledForDeployment")
    b["enabled_for_disk_encryption"] = p.get("enabledForDiskEncryption")
    b["enabled_for_template_deployment"] = p.get("enabledForTemplateDeployment")
    b["soft_delete_retention_days"] = p.get("softDeleteRetentionInDays")
    b["purge_protection_enabled"] = p.get("enablePurgeProtection")
    b["public_network_access_enabled"] = is_on(p.get("publicNetworkAccess"))
    n = p.sub("networkAcls")
    if n:
        b["network_acls"] = Block({
            "bypass": n.get("bypass", "None"), "default_action": n.get("defaultAction", "Allow"),
            "ip_rules": some([x.get("value") for x in n.items("ipRules")]),
            "virtual_network_subnet_ids": some([x.get("id") for x in n.items("virtualNetworkRules")])})
        n.ignore("virtualNetworkRules")
    if not p.get("enableRbacAuthorization"):
        b["access_policy"] = some([Block({
            "tenant_id": a.get("tenantId"), "object_id": a.get("objectId"),
            "application_id": a.get("applicationId"),
            **{k + "_permissions": kv_perms(a, k) for k in KV_PERMS}}) for a in p.items("accessPolicies")])
    p.ignore("sku.family", "vaultUri", "enableSoftDelete", "hsmPoolResourceId")
    return "azurerm_key_vault", b
