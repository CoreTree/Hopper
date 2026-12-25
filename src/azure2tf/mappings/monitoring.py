"""Log Analytics and Application Insights."""
from __future__ import annotations

from azure2tf.mappings.registry import base, identity, is_on, maps, negate, recase, when


@maps("Microsoft.OperationalInsights/workspaces")
def m_law(c, r, top, p):
    b = base(c, r, top)
    b["sku"] = recase(p.get("sku.name"), "PerGB2018 Free PerNode Premium Standard Standalone Unlimited "
                                         "CapacityReservation LACluster")
    b["reservation_capacity_in_gb_per_day"] = p.get("sku.capacityReservationLevel")
    b["retention_in_days"] = p.get("retentionInDays")
    quota = p.get("workspaceCapping.dailyQuotaGb")
    b["daily_quota_gb"] = when(quota not in (None, -1, -1.0), quota)
    b["internet_ingestion_enabled"] = is_on(p.get("publicNetworkAccessForIngestion"))
    b["internet_query_enabled"] = is_on(p.get("publicNetworkAccessForQuery"))
    b["allow_resource_only_permissions"] = p.get("features.enableLogAccessUsingOnlyResourcePermissions")
    b["local_authentication_enabled"] = negate(p.get("features.disableLocalAuth"))
    b["immediate_data_purge_on_30_days_enabled"] = p.get("features.immediatePurgeDataOn30Days")
    b["cmk_for_query_forced"] = p.get("forceCmkForQuery")
    b["identity"] = identity(top)
    p.ignore("customerId", "features.legacy", "features.searchVersion", "workspaceCapping", "sku.lastSkuUpdate")
    return "azurerm_log_analytics_workspace", b


@maps("Microsoft.Insights/components")
def m_ai(c, r, top, p):
    b = base(c, r, top)
    b["application_type"] = p.get("Application_Type") or top.get("kind", "web")
    b["workspace_id"] = p.get("WorkspaceResourceId")
    b["retention_in_days"] = p.get("RetentionInDays")
    b["sampling_percentage"] = p.get("SamplingPercentage")
    b["disable_ip_masking"] = p.get("DisableIpMasking")
    b["local_authentication_disabled"] = p.get("DisableLocalAuth")
    b["internet_ingestion_enabled"] = is_on(p.get("publicNetworkAccessForIngestion"))
    b["internet_query_enabled"] = is_on(p.get("publicNetworkAccessForQuery"))
    b["force_customer_storage_for_profiler"] = p.get("ForceCustomerStorageForProfiler")
    p.ignore("Flow_Type", "Request_Source", "IngestionMode", "ApplicationId", "AppId", "Name", "TenantId",
             "InstrumentationKey", "ConnectionString", "Ver", "HockeyAppId", "HockeyAppToken")
    top.ignore("kind")
    return "azurerm_application_insights", b
