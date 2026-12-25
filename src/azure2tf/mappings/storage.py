"""Storage accounts, containers and file shares."""
from __future__ import annotations

from azure2tf.errors import Unsupported
from azure2tf.hcl import Block
from azure2tf.tokens import has_token
from azure2tf.mappings.registry import base, csv_list, identity, is_on, maps, negate, some, when


@maps("Microsoft.Storage/storageAccounts")
def m_storage(c, r, top, p):
    sku = str(top.get("sku.name", "Standard_LRS"))
    if has_token(sku) or "_" not in sku:
        raise Unsupported("its SKU is only known at deployment")
    tier, repl = sku.split("_", 1)
    b = base(c, r, top)
    b["account_tier"], b["account_replication_type"] = tier.replace("V2", ""), repl
    b["provisioned_billing_model_version"] = when("V2" in tier, "V2")
    b["account_kind"] = top.get("kind")
    b["access_tier"] = p.get("accessTier")
    b["min_tls_version"] = p.get("minimumTlsVersion")
    b["https_traffic_only_enabled"] = p.get("supportsHttpsTrafficOnly")
    b["allow_nested_items_to_be_public"] = p.get("allowBlobPublicAccess")
    b["shared_access_key_enabled"] = p.get("allowSharedKeyAccess")
    b["public_network_access_enabled"] = is_on(p.get("publicNetworkAccess"))
    b["cross_tenant_replication_enabled"] = p.get("allowCrossTenantReplication")
    b["default_to_oauth_authentication"] = p.get("defaultToOAuthAuthentication")
    b["is_hns_enabled"] = p.get("isHnsEnabled")
    b["nfsv3_enabled"] = p.get("isNfsV3Enabled")
    b["sftp_enabled"] = p.get("isSftpEnabled")
    b["local_user_enabled"] = p.get("isLocalUserEnabled")
    b["allowed_copy_scope"] = p.get("allowedCopyScope")
    b["dns_endpoint_type"] = p.get("dnsEndpointType")
    b["large_file_share_enabled"] = is_on(p.get("largeFileSharesState"))
    b["infrastructure_encryption_enabled"] = p.get("encryption.requireInfrastructureEncryption")
    b["identity"] = identity(top)
    n = p.sub("networkAcls")
    if n:
        b["network_rules"] = Block({
            "default_action": n.get("defaultAction", "Allow"), "bypass": csv_list(n.get("bypass")),
            "ip_rules": some([x.get("value") for x in n.items("ipRules")]),
            "virtual_network_subnet_ids": some([x.get("id") for x in n.items("virtualNetworkRules")]),
            "private_link_access": some([Block({
                "endpoint_resource_id": x.get("resourceId"), "endpoint_tenant_id": x.get("tenantId")})
                for x in n.items("resourceAccessRules")])})
        n.ignore("ipRules", "virtualNetworkRules", "ipv6Rules")
    if str(p.sub("encryption").data.get("keySource", "Microsoft.Storage")).lower() == "microsoft.storage":
        p.ignore("encryption")
    top.ignore("sku.tier")
    return "azurerm_storage_account", b


@maps("Microsoft.Storage/storageAccounts/blobServices/containers")
def m_container(c, r, top, p):
    acct = r.id[:r.id.lower().index("/blobservices/")]
    b = {"name": r.name, "storage_account_id": acct,
         "container_access_type": {"none": "private"}.get(
             str(p.get("publicAccess", "None")).lower(), str(p.get("publicAccess", "")).lower()),
         "metadata": some(p.get("metadata"))}
    scope = p.get("defaultEncryptionScope")
    if scope and scope != "$account-encryption-key":
        b["default_encryption_scope"] = scope
        b["encryption_scope_override_enabled"] = negate(p.get("denyEncryptionScopeOverride"))
    p.ignore("denyEncryptionScopeOverride", "hasImmutabilityPolicy", "hasLegalHold", "leaseState",
             "leaseStatus", "deleted", "remainingRetentionDays", "immutableStorageWithVersioning.enabled")
    return "azurerm_storage_container", b


@maps("Microsoft.Storage/storageAccounts/fileServices/shares")
def m_share(c, r, top, p):
    acct = r.id[:r.id.lower().index("/fileservices/")]
    p.ignore("leaseState", "leaseStatus", "accessTierChangeTime", "accessTierStatus")
    return "azurerm_storage_share", {
        "name": r.name, "storage_account_id": acct,
        "quota": p.get("shareQuota") or c.missing(r, "quota", "Share size in GB", "number"),
        "access_tier": p.get("accessTier"), "enabled_protocol": p.get("enabledProtocols"),
        "metadata": some(p.get("metadata"))}
