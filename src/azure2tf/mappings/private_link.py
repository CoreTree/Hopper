"""Private endpoints and private DNS."""
from __future__ import annotations

from azure2tf.errors import Unsupported
from azure2tf.hcl import Block
from azure2tf.resource import Props
from azure2tf.mappings.registry import base, maps, some, when


@maps("Microsoft.Network/privateDnsZones")
def m_pdns(c, r, top, p):
    b = base(c, r, top, location=False)
    top.ignore("location")
    p.ignore("maxNumberOfRecordSets", "maxNumberOfVirtualNetworkLinks", "numberOfRecordSets",
             "maxNumberOfVirtualNetworkLinksWithRegistration", "numberOfVirtualNetworkLinks",
             "numberOfVirtualNetworkLinksWithRegistration", "internalId")
    return "azurerm_private_dns_zone", b


@maps("Microsoft.Network/privateDnsZones/virtualNetworkLinks")
def m_pdns_link(c, r, top, p):
    b = base(c, r, top, location=False)
    b["private_dns_zone_name"] = c.parent_attr(r, "name")
    b["virtual_network_id"] = p.get("virtualNetwork.id")
    b["registration_enabled"] = p.get("registrationEnabled")
    b["resolution_policy"] = p.get("resolutionPolicy")
    top.ignore("location")
    p.ignore("virtualNetworkLinkState")
    return "azurerm_private_dns_zone_virtual_network_link", b


@maps("Microsoft.Network/privateEndpoints")
def m_pe(c, r, top, p):
    auto, manual = p.items("privateLinkServiceConnections"), p.items("manualPrivateLinkServiceConnections")
    if len(auto) + len(manual) != 1:
        raise Unsupported("it does not have exactly one private link connection")
    b = base(c, r, top)
    s = (auto + manual)[0]
    b["subnet_id"] = p.get("subnet.id")
    b["custom_network_interface_name"] = some(p.get("customNetworkInterfaceName"))
    b["private_service_connection"] = Block({
        "name": s.get("name"), "is_manual_connection": bool(manual),
        "private_connection_resource_id": s.get("privateLinkServiceId"),
        "subresource_names": some(s.get("groupIds")),
        "request_message": when(manual, s.get("requestMessage"))})
    s.ignore("id", "privateLinkServiceConnectionState")
    if len(r.folded) > 1:
        raise Unsupported("it has more than one DNS zone group")
    for g in r.folded:
        b["private_dns_zone_group"] = Block({"name": g.name, "private_dns_zone_ids": [
            z.get("privateDnsZoneId") for z in Props(g.raw.get("properties")).items("privateDnsZoneConfigs")]})
    b["ip_configuration"] = some([Block({
        "name": i.get("name"), "private_ip_address": i.get("privateIPAddress"),
        "subresource_name": i.get("groupId"), "member_name": i.get("memberName")})
        for i in p.items("ipConfigurations")])
    p.ignore("customDnsConfigs", "networkInterfaces", "subnet")
    return "azurerm_private_endpoint", b
