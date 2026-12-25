import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from azure2tf.converter import Converter  # noqa: E402
from azure2tf.arm.evaluator import Evaluator  # noqa: E402
from azure2tf.cli import main  # noqa: E402
from azure2tf.hcl import hcl_value  # noqa: E402
from azure2tf.ids import Scope  # noqa: E402
from azure2tf.report import Report  # noqa: E402
from azure2tf.tokens import tok  # noqa: E402
from azure2tf.variables import Variables  # noqa: E402

SUB = "00000000-0000-0000-0000-000000000001"
RG = f"/subscriptions/{SUB}/resourceGroups/rg"


def tpl(resources, **kw):
    return {"$schema": "https://schema.management.azure.com/schemas/2019-04-01/deploymentTemplate.json#",
            "resources": resources, **kw}


def run(doc, params=None, **kw):
    kw.setdefault("subscription_id", SUB)
    kw.setdefault("resource_group", "rg")
    c = Converter(**kw)
    c.load(doc, params)
    c.convert()
    files = c.render()
    try:
        import hcl2
        for n, t in files.items():
            if n.endswith(".tf"):
                hcl2.loads(t)
    except ImportError:
        pass
    assert not any(ch in "".join(files.values()) for ch in "\x00\x01\x02\x03\x04")
    # Terraform forbids references inside variable blocks
    assert not re.search(r"(?<!\$)\$\{|= (var|data|azurerm_\w+)\.", files["variables.tf"])
    return c, files


def ev(expr, template=None, params=None, **kw):
    e = Evaluator(template or {}, params or {}, Scope(SUB, "rg"), Variables(), Report(), **kw)
    return e.value(f"[{expr}]")


def vnet(name="v", **props):
    return {"type": "Microsoft.Network/virtualNetworks", "apiVersion": "2023-11-01", "name": name, "location": "westus",
            "properties": {"addressSpace": {"addressPrefixes": ["10.0.0.0/16"]}, **props}}


@pytest.mark.parametrize("expr,want", [
    ("concat('a', 'b', 1)", "ab1"), ("format('{0}-{1:D3}', 'x', 7)", "x-007"), ("concat(createArray(1), createArray(2))", [1, 2]),
    ("toLower('ABC')", "abc"), ("if(equals(1, 1), 'y', 'n')", "y"), ("'it''s'", "it's"),
    ("split('a,b', ',')[1]", "b"), ("createObject('a', createArray(1, 2)).a[1]", 2), ("mod(-7, 3)", -1), ("div(7, 2)", 3),
    ("resourceId('Microsoft.A/b/c', 'x', 'y')", f"{RG}/providers/Microsoft.A/b/x/c/y"),
    ("resourceId('other', 'Microsoft.A/b', 'x')", f"/subscriptions/{SUB}/resourceGroups/other/providers/Microsoft.A/b/x"),
    ("resourceGroup().name", "rg"), ("equals(true(), 1)", False), ("substring('hello', 1, 3)", "ell"),
    ("union(createObject('a', 1), createObject('b', 2))", {"a": 1, "b": 2}), ("json('{\"q\": 1}').q", 1),
])
def test_expressions(expr, want):
    got = ev(expr)
    assert got == want and type(got) is type(want)


def test_escaped_bracket_is_literal():
    e = Evaluator({}, {}, Scope(SUB, "rg"), Variables(), Report())
    assert e.value("[[not an expression]") == "[not an expression]"


def test_hcl_escaping():
    assert hcl_value('a"${x}%{y}\n\\') == '"a\\"$${x}%%{y}\\n\\\\"'
    assert hcl_value(f"pre-{tok('var.x')}") == '"pre-${var.x}"'
    assert hcl_value(tok("var.x")) == "var.x"


def test_example_export_is_fully_wired():
    c, f = run(json.loads((ROOT / "examples/exported-template.json").read_text()))
    text_main = f["main.tf"]
    for want in ("azurerm_virtual_network.vnet_prod.name", "azurerm_subnet.vnet_prod_snet_web.id",
                 "azurerm_service_plan.plan_prod.id", "azurerm_managed_disk.vm_web_01_data0.id",
                 "azurerm_subnet_route_table_association"):
        assert want in text_main
    assert SUB not in text_main.replace("publicMaintenance", "")
    # settings that were mapped must not be reported as lost
    rows = [x for x in f["CONVERSION_REPORT.md"].splitlines() if x.startswith("| `azurerm")]
    assert not any(k in x for x in rows for k in ("`properties.addressPrefix", "vmSize", "securityRules", "`properties.publicAccess`"))
    assert any("disableTcpStateTracking" in x for x in rows)
    # every reference points at something that was generated
    text = "".join(v for k, v in f.items() if k.endswith(".tf"))
    made = {f"{t}.{n}" for t, n in re.findall(r'^resource "(\w+)" "(\w+)"', text, re.M)}
    used = set(re.findall(r"(?<![\w.\"/])((?:azurerm|azapi)_\w+\.\w+)", text))
    assert used <= made
    assert len(made) == len(re.findall(r"^resource ", text, re.M))
    vs = set(re.findall(r'^variable "(\w+)"', text, re.M))
    assert set(re.findall(r"\bvar\.(\w+)", text)) <= vs


def test_import_ids():
    _, f = run(json.loads((ROOT / "examples/exported-template.json").read_text()), resource_group="rg")
    i = f["imports.tf"]
    assert f'"{RG}/providers/Microsoft.Web/serverFarms/plan-prod"' in i
    assert f'"{RG}/providers/Microsoft.Insights/components/appi-prod"' in i
    assert "loadBalancers/lb-web?api-version=2023-11-01" in i
    assert "azapi_update_resource" not in i


def test_keep_parameters():
    t = tpl([vnet("[parameters('n')]", dhcpOptions={"dnsServers": "[parameters('dns')]"})],
            parameters={"n": {"type": "string", "defaultValue": "my-net"}, "dns": {"type": "array", "defaultValue": ["1.1.1.1"]}})
    _, f = run(t, keep_parameters=True)
    assert '"azurerm_virtual_network" "my_net"' in f["main.tf"] and re.search(r"name\s+= var\.n\n", f["main.tf"])
    assert 'default = "my-net"' in f["variables.tf"]
    _, f = run(t)
    assert '"my-net"' in f["main.tf"] and "var.n\n" not in f["main.tf"]


def test_parameters_file_overrides_and_secrets_never_written():
    t = tpl([{"type": "Microsoft.X/things", "apiVersion": "2020-01-01", "name": "[parameters('n')]", "properties": {
        "adminPassword": "[parameters('pw')]", "apiKey": "LITERALKEY", "cs": "Endpoint=x;SharedAccessKey=TOPSECRET1",
        "secretName": "fine"}}],
        parameters={"n": {"type": "string"}, "pw": {"type": "securestring", "defaultValue": "HUNTER2"}})
    for keep in (False, True):
        c, f = run(t, {"parameters": {"n": {"value": "abc"}, "pw": {"value": "HUNTER3"}}}, keep_parameters=keep)
        text = "".join(f.values())
        assert not re.search("HUNTER|LITERALKEY|TOPSECRET", text)
        assert 'secretName    = "fine"' in text and "adminPassword = var.pw" in text
        assert len(re.findall(r"sensitive\s+= true", f["variables.tf"])) == 3


def test_secret_in_plain_parameter():
    t = tpl([{"type": "Microsoft.X/things", "apiVersion": "1", "name": "n", "properties": {"q": "[parameters('dbPassword')]"}}],
            parameters={"dbPassword": {"type": "string", "defaultValue": "HUNTER2"}})
    for keep in (False, True):
        _, f = run(t, keep_parameters=keep)
        assert "HUNTER2" not in "".join(f.values()) and "q = var.dbPassword" in f["main.tf"]


def test_copy_condition_and_nested_children():
    r = vnet("[concat('v', copyIndex(1))]")
    r["copy"] = {"name": "loop", "count": "[length(variables('l'))]"}
    r["resources"] = [{"type": "subnets", "apiVersion": "1", "name": "s", "properties": {"addressPrefix": "10.0.0.0/24"},
                       "dependsOn": ["[concat('v', copyIndex(1))]"]}]
    off = vnet("off")
    off["condition"] = "[not(bool('true'))]"
    c, f = run(tpl([r, off], variables={"l": [1, 2]}))
    assert set(re.findall(r'resource "(\w+)" "(\w+)"', f["main.tf"])) == {
        ("azurerm_virtual_network", "v1"), ("azurerm_virtual_network", "v2"), ("azurerm_subnet", "v1_s"), ("azurerm_subnet", "v2_s")}
    assert "depends_on" not in f["main.tf"]
    assert "condition is false" in f["CONVERSION_REPORT.md"]


def test_property_copy():
    t = tpl([{"type": "Microsoft.X/a", "apiVersion": "1", "name": "n", "properties": {
        "copy": [{"name": "disks", "count": 2, "input": {"lun": "[copyIndex('disks')]"}}]}}])
    _, f = run(t)
    assert "lun = 0" in f["main.tf"] and "lun = 1" in f["main.tf"]


def test_runtime_functions():
    st = {"type": "Microsoft.Storage/storageAccounts", "apiVersion": "1", "name": "sa", "location": "westus",
          "sku": {"name": "Standard_LRS"}, "kind": "StorageV2", "properties": {}}
    rid = "resourceId('Microsoft.Storage/storageAccounts', 'sa')"
    x = {"type": "Microsoft.X/a", "apiVersion": "1", "name": "[concat('n', uniqueString(resourceGroup().id))]",
         "location": "[resourceGroup().location]", "properties": {
             "blob": f"[reference({rid}, '1').primaryEndpoints.blob]",
             "conn": f"[concat('AccountKey=', listKeys({rid}, '1').keys[0].value)]", "odd": f"[reference({rid}).zzz.q]",
             "tenant": "[subscription().tenantId]"}}
    _, f = run(tpl([st, x], outputs={"k": {"type": "string", "value": f"[listKeys({rid}, '1').keys[0].value]"},
                                     "ok": {"type": "string", "value": f"[{rid}]"}}))
    m = f["main.tf"]
    assert "= azurerm_storage_account.sa.primary_blob_endpoint" in m
    assert '"AccountKey=${azurerm_storage_account.sa.primary_access_key}"' in m
    assert "location  = data.azurerm_resource_group.main.location" in m
    assert 'data "azurerm_client_config" "current" {}' in m
    assert "zzz" in f["variables.tf"] and "uniqueString" in f["variables.tf"]
    assert re.search(r'output "k" \{\n  value     = \S+primary_access_key\n  sensitive = true', f["outputs.tf"])


def test_unknown_scope_uses_variables():
    _, f = run(tpl([vnet()]), subscription_id=None, resource_group=None)
    assert "/subscriptions/${var.subscription_id}/resourceGroups/${var.resource_group_name}/" in f["imports.tf"]
    assert "name = var.resource_group_name" in f["main.tf"]


def test_manage_resource_group():
    _, f = run(tpl([vnet()]), manage_resource_group=True, location="westus")
    assert "resource_group_name = azurerm_resource_group.main.name" in f["main.tf"]
    assert f'id = "{RG}"' in f["imports.tf"]


def test_resource_json_input():
    nsg, pip = f"{RG}/providers/Microsoft.Network/networkSecurityGroups/n", f"{RG}/providers/Microsoft.Network/publicIPAddresses/p"
    docs = {"value": [
        {"id": nsg, "name": "n", "type": "x", "location": "westus", "etag": "e", "properties": {
            "securityRules": [], "defaultSecurityRules": [{"name": "d"}], "subnets": [{"id": "z"}]}},
        {"id": pip, "location": "westus", "sku": {"name": "Standard"}, "properties": {"publicIPAllocationMethod": "Static"}},
        {"id": f"{RG}/providers/Microsoft.Odd/things/t", "properties": {"provisioningState": "Succeeded", "ip": {"id": pip.upper()}}},
        {"id": f"{RG}/providers/Microsoft.Odd/things/bare", "properties": None}]}
    c, f = run(docs, subscription_id=None, resource_group=None)
    assert "REPLACE_WITH_API_VERSION" in f["main.tf"] and "provisioningState" not in f["main.tf"]
    assert "id = azurerm_public_ip.p.id" in f["main.tf"]
    assert "az resource show" in f["CONVERSION_REPORT.md"]
    assert f'default     = "{SUB}"' in f["variables.tf"]


def test_circular_ids_do_not_create_cycles():
    def odd(n, other):
        return {"type": "Microsoft.X/a", "apiVersion": "1", "name": n,
                "properties": {"peer": f"[resourceId('Microsoft.X/a', '{other}')]", "me": f"[resourceId('Microsoft.X/a', '{n}')]"}}
    c, f = run(tpl([odd("x", "y"), odd("y", "x")]))
    assert not any(c.refs.reaches(t, e) for e in list(c.refs.edges) for t in c.refs.edges[e])
    assert "azapi_resource.y.id" in f["main.tf"] and "azapi_resource.x.id" not in f["main.tf"]


def test_nested_and_linked_deployments():
    inner = {"parameters": {"n": {"type": "string"}}, "resources": [vnet("[parameters('n')]")]}
    d = {"type": "Microsoft.Resources/deployments", "apiVersion": "1", "name": "d", "properties": {
        "expressionEvaluationOptions": {"scope": "inner"}, "parameters": {"n": {"value": "[variables('q')]"}}, "template": inner}}
    linked = {"type": "Microsoft.Resources/deployments", "name": "l", "properties": {"templateLink": {"uri": "https://x"}}}
    c, f = run(tpl([d, linked], variables={"q": "deep"}))
    assert '"azurerm_virtual_network" "deep"' in f["main.tf"] and "linked template" in f["CONVERSION_REPORT.md"]


def test_symbolic_names():
    st = {"type": "Microsoft.ManagedIdentity/userAssignedIdentities", "apiVersion": "1", "name": "id1", "location": "westus"}
    x = {"type": "Microsoft.X/a", "apiVersion": "1", "name": "n", "dependsOn": ["ident"],
         "properties": {"pid": "[reference('ident').principalId]"}}
    _, f = run(tpl({"ident": st, "thing": x}, languageVersion="2.0"))
    assert "pid = azurerm_user_assigned_identity.id1.principal_id" in f["main.tf"] and "depends_on" not in f["main.tf"]


def test_extension_scope_and_depends_on():
    v = vnet()
    lock = {"type": "Microsoft.Authorization/locks", "apiVersion": "2020-05-01", "name": "keep",
            "scope": "[format('Microsoft.Network/virtualNetworks/{0}', 'v')]", "properties": {"level": "CanNotDelete"},
            "dependsOn": ["[resourceId('Microsoft.X/a', 'n')]"]}
    x = {"type": "Microsoft.X/a", "apiVersion": "1", "name": "n", "properties": {}}
    _, f = run(tpl([v, lock, x]))
    assert "parent_id = azurerm_virtual_network.v.id" in f["main.tf"] and "depends_on                = [azapi_resource.n]" in f["main.tf"]


def windows_vm(**storage):
    return {"type": "Microsoft.Compute/virtualMachines", "apiVersion": "2024-03-01", "name": "w", "location": "westus", "properties": {
        "hardwareProfile": {"vmSize": "S"}, "osProfile": {"computerName": "w", "adminUsername": "u", "windowsConfiguration": {}},
        "storageProfile": {"imageReference": {"publisher": "p", "offer": "o", "sku": "s", "version": "latest"},
                           "osDisk": {"createOption": "FromImage", "managedDisk": {"storageAccountType": "Premium_LRS"}},
                           "dataDisks": [{"lun": 0, "createOption": "Empty", "diskSizeGB": 64}], **storage},
        "networkProfile": {"networkInterfaces": [{"id": "[resourceId('Microsoft.Network/networkInterfaces', 'nic')]"}]}}}


def test_windows_vm():
    _, f = run(tpl([windows_vm()]))
    m = f["main.tf"]
    assert '"azurerm_windows_virtual_machine" "w"' in m
    assert "ignore_changes = [admin_password]" in m and "= var.w_admin_password" in m
    assert "managed_disk_id    = azurerm_managed_disk.w_disk0.id" in m
    _, f = run(tpl([windows_vm(imageReference=None)]))
    assert 'resource "azapi_resource" "w"' in f["main.tf"] and "OS disk was attached" in f["CONVERSION_REPORT.md"]
    assert "w_admin_password" not in f["variables.tf"]


def test_private_endpoint_dns_group():
    pe = {"type": "Microsoft.Network/privateEndpoints", "apiVersion": "1", "name": "pe", "location": "westus", "properties": {
        "subnet": {"id": "[resourceId('Microsoft.Network/virtualNetworks/subnets', 'v', 's')]"},
        "privateLinkServiceConnections": [{"name": "c", "properties": {"privateLinkServiceId": "[resourceId('Microsoft.X/a', 'n')]", "groupIds": ["blob"]}}]}}
    g = {"type": "Microsoft.Network/privateEndpoints/privateDnsZoneGroups", "apiVersion": "1", "name": "pe/default", "properties": {
        "privateDnsZoneConfigs": [{"name": "z", "properties": {"privateDnsZoneId": "[resourceId('Microsoft.Network/privateDnsZones', 'z.com')]"}}]}}
    z = {"type": "Microsoft.Network/privateDnsZones", "apiVersion": "1", "name": "z.com", "location": "global", "properties": {}}
    _, f = run(tpl([pe, g, z]))
    assert "private_dns_zone_ids = [azurerm_private_dns_zone.z_com.id]" in f["main.tf"]
    _, f = run(tpl([pe, g, z]), prefer_azapi=True)
    assert "privateDnsZoneGroups@1" in f["main.tf"] and "azurerm_private" not in f["main.tf"]


def test_cli(tmp_path, capsys):
    src = tmp_path / "t.json"
    src.write_bytes(json.dumps(tpl([vnet()])).encode("utf-16"))  # PowerShell redirect
    out = tmp_path / "out"
    assert main([str(src), "-o", str(out)]) == 0
    assert main([str(src), "-o", str(out)]) == 1 and "--force" in capsys.readouterr().err
    assert main([str(src), "-o", str(out), "--force", "--split", "--no-imports"]) == 0
    assert (out / "network.tf").exists()
    src.write_text("{nope")
    assert main([str(src), "-o", str(out)]) == 1
    src.write_text('{"foo": 1}')
    assert main([str(src), "-o", str(out)]) == 1


def test_keep_parameters_on_the_example():
    doc = json.loads((ROOT / "examples/exported-template.json").read_text())
    _, inline = run(doc)
    _, kept = run(doc, keep_parameters=True)
    addresses = lambda f: re.findall(r'^resource "(\w+)" "(\w+)"', f["main.tf"], re.M)  # noqa: E731
    assert addresses(inline) == addresses(kept)
