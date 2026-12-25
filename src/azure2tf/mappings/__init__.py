"""Native azurerm mappings, one module per service area. See registry.py to add one."""
# importing a module registers its mappings
from azure2tf.mappings import (  # noqa: F401
    apps, compute, general, keyvault, monitoring, network, private_link, sql, storage)
from azure2tf.mappings.registry import MAP, identity, some  # noqa: F401
