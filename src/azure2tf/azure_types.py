"""Lists of Azure types that need special treatment."""
from __future__ import annotations

import re

SKIP = [
    (r"microsoft\.keyvault/vaults/(secrets|keys)$", None,
     "secrets and keys are not exported with their values; manage them with azurerm_key_vault_secret/_key"),
    (r"microsoft\.keyvault/vaults/accesspolicies$", None, "already part of the vault"),
    (r"microsoft\.sql/servers/(databases/)?advisors$", None, "created by Azure"),
    (r"microsoft\.sql/servers/databases(/.*)?$", r"/databases/master(/|$)", "system database"),
    (r"microsoft\.network/privatednszones/soa$", None, "created with the zone"),
    (r"microsoft\.operationalinsights/workspaces/tables$", r"/tables/(?!.*_cl$)", "built-in table"),
    (r"microsoft\.operationalinsights/workspaces/savedsearches$", r"/savedsearches/.*logmanagement\(",
     "built-in saved search"),
    (r"microsoft\.insights/components/proactivedetectionconfigs$", None, "created by Azure"),
    (r"microsoft\.compute/restorepointcollections(/.*)?$", None, "backup artefact"),
]


# Children that exist as soon as their parent does: patched, never created.
SINGLETON = re.compile(
    r"microsoft\.storage/storageaccounts/(blob|file|queue|table)services$|"
    r"microsoft\.web/sites/(slots/)?(config|basicpublishingcredentialspolicies)$")


SQL_SINGLETON = re.compile(r"^(default|current|activedirectory)$", re.I)


# Used only when the input has no apiVersion (`az resource show` leaves it out).
API_VERSIONS = {
    "microsoft.web/sites": "2023-12-01", "microsoft.containerservice/managedclusters": "2024-05-01",
    "microsoft.containerservice/managedclusters/agentpools": "2024-05-01",
    "microsoft.network/loadbalancers": "2023-11-01", "microsoft.network/applicationgateways": "2023-11-01",
    "microsoft.network/virtualnetworkgateways": "2023-11-01", "microsoft.network/bastionhosts": "2023-11-01",
    "microsoft.network/applicationsecuritygroups": "2023-11-01", "microsoft.network/azurefirewalls": "2023-11-01",
    "microsoft.network/virtualnetworks/virtualnetworkpeerings": "2023-11-01",
    "microsoft.network/firewallpolicies": "2023-11-01", "microsoft.network/dnszones": "2018-05-01",
    "microsoft.network/publicipprefixes": "2023-11-01",
    "microsoft.compute/virtualmachines": "2024-03-01", "microsoft.compute/virtualmachinescalesets": "2024-03-01",
    "microsoft.compute/virtualmachines/extensions": "2024-03-01", "microsoft.compute/sshpublickeys": "2024-03-01",
    "microsoft.compute/snapshots": "2023-10-02", "microsoft.compute/images": "2024-03-01",
    "microsoft.app/managedenvironments": "2024-03-01", "microsoft.app/containerapps": "2024-03-01",
    "microsoft.documentdb/databaseaccounts": "2024-05-15", "microsoft.cache/redis": "2024-03-01",
    "microsoft.eventhub/namespaces": "2024-01-01", "microsoft.servicebus/namespaces": "2021-11-01",
    "microsoft.logic/workflows": "2019-05-01", "microsoft.recoveryservices/vaults": "2024-04-01",
    "microsoft.authorization/roleassignments": "2022-04-01", "microsoft.authorization/locks": "2020-05-01",
    "microsoft.insights/actiongroups": "2023-01-01", "microsoft.insights/metricalerts": "2018-03-01",
    "microsoft.datafactory/factories": "2018-06-01", "microsoft.automation/automationaccounts": "2023-11-01",
    "microsoft.cognitiveservices/accounts": "2023-05-01", "microsoft.search/searchservices": "2023-11-01",
}
