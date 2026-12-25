"""SQL servers and databases."""
from __future__ import annotations

import re

from azure2tf.errors import Unsupported
from azure2tf.hcl import Block
from azure2tf.tokens import tok
from azure2tf.mappings.registry import base, identity, is_on, maps, some, when


@maps("Microsoft.Sql/servers")
def m_sql(c, r, top, p):
    b = base(c, r, top)
    b["version"] = p.get("version", "12.0")
    a = p.sub("administrators")
    only = a.get("azureADOnlyAuthentication") is True
    if not only:
        b["administrator_login"] = p.get("administratorLogin")
        b["administrator_login_password"] = p.get("administratorLoginPassword") or c.missing(
            r, "admin_password", f"SQL administrator password for {r.name}", sensitive=True)
        # Azure never returns the password; without this an import would reset it.
        b["lifecycle"] = Block({"ignore_changes": [tok("administrator_login_password")]})
    p.ignore("administratorLogin", "administratorLoginPassword")
    tls = p.get("minimalTlsVersion")
    b["minimum_tls_version"] = {"None": "Disabled"}.get(tls, tls)
    b["public_network_access_enabled"] = is_on(p.get("publicNetworkAccess"))
    b["outbound_network_restriction_enabled"] = is_on(p.get("restrictOutboundNetworkAccess"))
    b["primary_user_assigned_identity_id"] = p.get("primaryUserAssignedIdentityId")
    if a:
        b["azuread_administrator"] = Block({
            "login_username": a.get("login"), "object_id": a.get("sid"), "tenant_id": a.get("tenantId"),
            "azuread_authentication_only": a.get("azureADOnlyAuthentication")})
        a.ignore("administratorType", "principalType")
    b["identity"] = identity(top)
    p.ignore("state", "workspaceFeature", "externalGovernanceStatus")
    top.ignore("kind")
    return "azurerm_mssql_server", b


DTU = {"standard": {10: "S0", 20: "S1", 50: "S2", 100: "S3", 200: "S4", 400: "S6", 800: "S7", 1600: "S9", 3000: "S12"},
       "premium": {125: "P1", 250: "P2", 500: "P4", 1000: "P6", 1750: "P11", 4000: "P15"}}


@maps("Microsoft.Sql/servers/databases")
def m_sqldb(c, r, top, p):
    name, cap = str(top.get("sku.name", "")), top.get("sku.capacity")
    if name.lower() in DTU:
        name = DTU[name.lower()].get(cap) or ""
        if not name:
            raise Unsupported(f"its DTU capacity ({cap}) is not a known size")
    elif re.search(r"_Gen\d+$|_[A-Z]+$", name) and isinstance(cap, int) and not re.search(r"_\d+$", name):
        name = f"{name}_{cap}"
    b = {"name": r.name, "server_id": r.parent_id, "sku_name": some(name)}
    c.tail_tags = some(top.get("tags"))
    size = p.get("maxSizeBytes")
    if isinstance(size, int) and "HS_" not in name:
        b["max_size_gb"] = size // 2**30 if size % 2**30 == 0 else round(size / 2**30, 3)
    b["collation"] = p.get("collation")
    b["elastic_pool_id"] = p.get("elasticPoolId")
    b["zone_redundant"] = p.get("zoneRedundant")
    b["license_type"] = p.get("licenseType")
    b["storage_account_type"] = p.get("requestedBackupStorageRedundancy")
    serverless = "_S_" in name
    b["auto_pause_delay_in_minutes"] = when(serverless, p.get("autoPauseDelay"))
    b["min_capacity"] = when(serverless, p.get("minCapacity"))
    b["read_scale"] = when(name.startswith(("P", "BC_")), is_on(p.get("readScale")))
    b["read_replica_count"] = some(p.get("highAvailabilityReplicaCount"))
    b["ledger_enabled"] = when(p.get("isLedgerOn"), True)
    b["maintenance_configuration_name"] = when(
        p.get("maintenanceConfigurationId") and not p.get("elasticPoolId"),
        str(p.get("maintenanceConfigurationId")).split("/")[-1])
    mode = p.get("createMode")
    if mode not in (None, "Default"):
        b["create_mode"], b["creation_source_database_id"] = mode, p.get("sourceDatabaseId")
    b["identity"] = identity(top)
    top.ignore("location", "kind", "sku", "managedBy")
    p.ignore("status", "databaseId", "currentServiceObjectiveName", "requestedServiceObjectiveName", "currentSku",
             "currentBackupStorageRedundancy", "defaultSecondaryLocation", "earliestRestoreDate",
             "catalogCollation", "isInfraEncryptionEnabled", "maxLogSizeBytes", "availabilityZone", "readScale")
    return "azurerm_mssql_database", b
