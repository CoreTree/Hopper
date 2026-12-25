"""Container Registry and App Service plans."""
from __future__ import annotations

import re

from azure2tf.hcl import Block
from azure2tf.tokens import has_token
from azure2tf.mappings.registry import base, identity, is_on, maps, some, when


@maps("Microsoft.ContainerRegistry/registries")
def m_acr(c, r, top, p):
    b = base(c, r, top)
    b["sku"] = sku = top.get("sku.name", "Basic")
    b["admin_enabled"] = p.get("adminUserEnabled")
    b["anonymous_pull_enabled"] = p.get("anonymousPullEnabled")
    b["data_endpoint_enabled"] = p.get("dataEndpointEnabled")
    b["public_network_access_enabled"] = is_on(p.get("publicNetworkAccess"))
    b["network_rule_bypass_option"] = p.get("networkRuleBypassOptions")
    b["zone_redundancy_enabled"] = is_on(p.get("zoneRedundancy"))
    b["identity"] = identity(top)
    pol = p.sub("policies")
    if sku == "Premium":
        b["quarantine_policy_enabled"] = is_on(pol.get("quarantinePolicy.status"))
        b["trust_policy_enabled"] = is_on(pol.get("trustPolicy.status"))
        b["export_policy_enabled"] = is_on(pol.get("exportPolicy.status"))
        if is_on(pol.get("retentionPolicy.status")):
            b["retention_policy_in_days"] = pol.get("retentionPolicy.days")
        n = p.sub("networkRuleSet")
        if n:
            b["network_rule_set"] = Block({
                "default_action": n.get("defaultAction", "Allow"),
                "ip_rule": some([Block({"action": x.get("action", "Allow"), "ip_range": x.get("value")})
                                 for x in n.items("ipRules")])})
        pol.ignore("trustPolicy", "retentionPolicy", "azureADAuthenticationAsArmPolicy", "softDeletePolicy.days",
                   "softDeletePolicy.lastUpdatedTime")
        if not is_on(pol.sub("softDeletePolicy").data.get("status")):
            pol.ignore("softDeletePolicy")
    else:
        p.ignore("policies", "networkRuleSet")  # Premium-only settings, always at defaults
    if str(p.sub("encryption").data.get("status", "disabled")).lower() == "disabled":
        p.ignore("encryption")
    p.ignore("loginServer", "dataEndpointHostNames")
    top.ignore("sku.tier")
    return "azurerm_container_registry", b


@maps("Microsoft.Web/serverfarms")
def m_plan(c, r, top, p):
    b = base(c, r, top)
    kind = str(top.get("kind", "")).lower()
    reserved = p.get("reserved")
    linux = "linux" in kind or reserved is True
    xenon = p.get("hyperV") or p.get("isXenon")
    b["os_type"] = "Linux" if linux else "WindowsContainer" if xenon else "Windows"
    sku = str(top.get("sku.name") or c.missing(r, "sku_name", "App Service plan SKU, e.g. P1v3"))
    b["sku_name"] = re.sub(r"^(I?P?\d+m?)V(\d)$", r"\1v\2", sku) if not has_token(sku) else sku
    cap = top.get("sku.capacity")
    b["worker_count"] = when(cap and sku not in ("Y1", "FC1", "F1", "D1"), cap)
    b["per_site_scaling_enabled"] = p.get("perSiteScaling")
    b["zone_balancing_enabled"] = p.get("zoneRedundant")
    b["app_service_environment_id"] = p.get("hostingEnvironmentProfile.id")
    elastic = p.get("elasticScaleEnabled")
    workers = p.get("maximumElasticWorkerCount")
    b["maximum_elastic_worker_count"] = when(sku.startswith(("EP", "WS")) or elastic, workers)
    b["premium_plan_auto_scale_enabled"] = when(elastic and sku.startswith("P"), True)
    p.ignore("targetWorkerCount", "targetWorkerSizeId", "isSpot", "asyncScalingEnabled", "serverFarmId", "name",
             "numberOfSites", "numberOfWorkers", "currentNumberOfWorkers", "maximumNumberOfWorkers", "status",
             "geoRegion", "webSpace", "subscription", "resourceGroup", "mdmId", "workerSize", "planName", "kind")
    top.ignore("sku")
    return "azurerm_service_plan", b
