"""Native azurerm mappings, one module per service area. See registry.py to add one."""
# importing a module registers its mappings
from . import (  # noqa: F401
    apps, compute, general, keyvault, monitoring, network, private_link, sql, storage)
from .registry import MAP, identity, some  # noqa: F401
