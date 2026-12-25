# Hopper

Converts Azure JSON exports to Terraform. Python 3.9+.

## Use
```zsh
#Export (or use "Export template" in the portal)
az group export -n my-rg --skip-all-params > template.json

#Install (from the folder that contains this README), then convert
pip install . && azure2tf template.json -g my-rg -s <subscription-id> -o terraform

#Review terraform/CONVERSION_REPORT.md, set the listed variables, then
cd terraform
terraform init && terraform fmt && terraform plan
```

The plan should show imports and few or no changes. Do not apply while it shows a
resource being destroyed or replaced.

## Input

- ARM templates: portal export, `az group export`, `bicep build`, hand-written. Optional `-p parameters.json`.
- Resource JSON: `az resource show --ids <id>`, `az rest`, Resource Graph; one object or a list.
  `az resource list` and commands like `az vm show` omit the settings, so they cannot be converted.

Several files can be passed at once.

## Output

| File | Content |
|---|---|
| `main.tf` | Resources, linked by reference instead of hard-coded IDs (`--split`: one file per service) |
| `imports.tf` | `import` blocks to adopt the existing resources; `--no-imports` for a new deployment |
| `variables.tf`, `outputs.tf`, `providers.tf` | As usual |
| `terraform.tfvars.example` | Values you must supply, if any |
| `CONVERSION_REPORT.md` | Warnings, settings not carried over, skipped items, address of each resource |

## How resources are mapped

Native `azurerm` resources: resource groups, virtual networks, subnets, NSGs and rules, route tables,
public IPs, NICs, NAT gateways, private endpoints, private DNS zones and links, storage accounts,
containers and shares, managed disks, availability sets, Linux and Windows VMs, Key Vaults,
managed identities, Log Analytics, Application Insights, Container Registry, App Service plans,
SQL servers and databases.

Everything else (web apps, AKS, load balancers, ...) becomes an `azapi_resource` with its original body.
The same happens when a resource uses something the native mapping cannot express.

To add a native mapping, write a function decorated with `@maps("Microsoft.X/type")` in
`src/azure2tf/mappings/` (`registry.py` explains the arguments). Settings it does not read are listed in the report automatically.

## Options

| Option | Effect |
|---|---|
| `--keep-parameters` | Keep ARM parameters as variables instead of inlining their values |
| `--manage-resource-group [--location X]` | Manage the resource group instead of reading it as data |
| `--azapi-only` | Use azapi for everything |
| `--api-version TYPE=VERSION` | API version for a type whose JSON lacks one |
| `--force` | Overwrite earlier output |

## Limits

- Secrets are never written. Secure parameters and values that look like secrets become sensitive
  variables. Detection of unmarked secrets is by name and pattern, so check before committing.
- Functions only Azure can evaluate (`uniqueString`, most `reference()` calls) become variables whose
  description holds the original expression.
- Conditions and loops are evaluated once, with the given parameters.
- Azure exports are incomplete: app settings, Key Vault secrets and some resource types are left out by Azure.

## Code layout

Start with `converter.py`: its `convert()` method runs steps 3 to 5.

| Step | Files in `src/azure2tf/` |
|---|---|
| Command line | `cli.py` |
| 1. Read the JSON | `loader.py`; `arm/` evaluates ARM expressions (`parser.py`, `functions.py`, `evaluator.py`) |
| 2. Remove secrets | `redact.py` |
| 3. Rearrange resources to suit Terraform | `restructure.py` |
| 4. Map each resource | `mappings/` for azurerm, one file per service area; `azapi.py` for everything else |
| 5. Replace IDs with references | `references.py` |
| 6. Write the files | `render.py`, `hcl.py`, `report.py` |
| Shared pieces | `resource.py`, `entry.py`, `ids.py`, `tokens.py`, `variables.py`, `errors.py`, `azure_types.py` |

## Tests

`pip install -e ".[test]" && pytest`
