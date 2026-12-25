"""azure2tf - convert Azure JSON exports to Terraform.

Accepted input
  * ARM templates (portal "Export template", `az group export`, hand-written, `bicep build`)
  * resource JSON (`az resource show`, `az rest`, Resource Graph; one object, a list,
    or a {"value": [...]} / {"data": [...]} wrapper)

Common types become native azurerm resources. Every other type becomes an
azapi_resource carrying the original body, so nothing is silently dropped.
Anything skipped, unmapped or unresolvable is listed in CONVERSION_REPORT.md.

Standard library only. Python 3.9+.
"""
from azure2tf.converter import Converter  # noqa: F401
