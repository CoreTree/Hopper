"""Virtual networks, NSGs, routing, NICs and public IPs."""
from __future__ import annotations

from azure2tf.errors import Unsupported
from azure2tf.hcl import Block
from azure2tf.resource import Props
from azure2tf.mappings.registry import base, is_on, maps, negate, recase, some, when


@maps("Microsoft.Network/virtualNetworks")
def m_vnet(c, r, top, p):
    if p.sub("addressSpace").get("ipamPoolPrefixAllocations"):
        raise Unsupported("address space comes from an IPAM pool")
    b = base(c, r, top)
    b["address_space"] = p.get("addressSpace.addressPrefixes")
    b["dns_servers"] = some(p.get("dhcpOptions.dnsServers"))
    b["flow_timeout_in_minutes"] = p.get("flowTimeoutInMinutes")
    b["bgp_community"] = p.get("bgpCommunities.virtualNetworkCommunity")
    pvp = p.get("privateEndpointVNetPolicies")
    b["private_endpoint_vnet_policies"] = when(pvp != "Disabled", pvp)
    if is_on(p.get("encryption.enabled")):
        b["encryption"] = Block({"enforcement": p.get("encryption.enforcement", "AllowUnencrypted")})
    plan, on = p.get("ddosProtectionPlan.id"), p.get("enableDdosProtection")
    if plan:
        b["ddos_protection_plan"] = Block({"id": plan, "enable": bool(on)})
    p.ignore("subnets", "virtualNetworkPeerings")  # split out into their own resources
    return "azurerm_virtual_network", b


@maps("Microsoft.Network/virtualNetworks/subnets")
def m_subnet(c, r, top, p):
    if p.get("ipamPoolPrefixAllocations"):
        raise Unsupported("address range comes from an IPAM pool")
    one = p.get("addressPrefix")
    b = {"name": r.name, "resource_group_name": c.rg_name(r),
         "virtual_network_name": c.parent_attr(r, "name"),
         "address_prefixes": some(p.get("addressPrefixes")) or [one],
         "service_endpoints": some([s.get("service") for s in p.items("serviceEndpoints")]),
         "service_endpoint_policy_ids": some([s.get("id") for s in p.items("serviceEndpointPolicies")]),
         "private_endpoint_network_policies": p.get("privateEndpointNetworkPolicies"),
         "private_link_service_network_policies_enabled": is_on(p.get("privateLinkServiceNetworkPolicies")),
         "default_outbound_access_enabled": p.get("defaultOutboundAccess"),
         "sharing_scope": p.get("sharingScope")}
    p.ignore("serviceEndpoints", "delegations", "ipConfigurations", "privateEndpoints",
             "serviceAssociationLinks", "resourceNavigationLinks", "purpose", "ipConfigurationProfiles")
    b["delegation"] = some([Block({"name": d.get("name"), "service_delegation": Block({
        "name": d.get("serviceName"), "actions": some(d.get("actions"))})}) for d in p.items("delegations")])
    me = c.link_id(r.id)
    for prop, arg, tf in (("networkSecurityGroup", "network_security_group_id", "network_security_group"),
                          ("routeTable", "route_table_id", "route_table"),
                          ("natGateway", "nat_gateway_id", "nat_gateway")):
        other = p.get(prop + ".id")
        if other:
            c.extra(f"azurerm_subnet_{tf}_association", "", {"subnet_id": me, arg: other}, r.id)
    return "azurerm_subnet", b


def rule_body(s: Props) -> dict:
    def ids(k):
        return some([x.get("id") for x in s.items(k)])
    return {
        "name": s.get("name"), "description": some(s.get("description")), "priority": s.get("priority"),
        "direction": recase(s.get("direction"), "Inbound Outbound"),
        "access": recase(s.get("access"), "Allow Deny"),
        "protocol": recase(s.get("protocol"), "Tcp Udp Icmp Esp Ah *"),
        "source_port_range": some(s.get("sourcePortRange")),
        "source_port_ranges": some(s.get("sourcePortRanges")),
        "destination_port_range": some(s.get("destinationPortRange")),
        "destination_port_ranges": some(s.get("destinationPortRanges")),
        "source_address_prefix": some(s.get("sourceAddressPrefix")),
        "source_address_prefixes": some(s.get("sourceAddressPrefixes")),
        "source_application_security_group_ids": ids("sourceApplicationSecurityGroups"),
        "destination_address_prefix": some(s.get("destinationAddressPrefix")),
        "destination_address_prefixes": some(s.get("destinationAddressPrefixes")),
        "destination_application_security_group_ids": ids("destinationApplicationSecurityGroups")}


@maps("Microsoft.Network/networkSecurityGroups")
def m_nsg(c, r, top, p):
    b = base(c, r, top)
    b["security_rule"] = some([Block(rule_body(s)) for s in p.items("securityRules")])
    p.ignore("defaultSecurityRules", "networkInterfaces", "subnets", "flowLogs")
    p.ignore(*[f"securityRules[{i}].id" for i in range(len(p.items("securityRules")))])
    return "azurerm_network_security_group", b


@maps("Microsoft.Network/networkSecurityGroups/securityRules")
def m_nsg_rule(c, r, top, p):
    b = {**rule_body(p), "name": r.name}
    b["resource_group_name"] = c.rg_name(r)
    b["network_security_group_name"] = c.parent_attr(r, "name")
    return "azurerm_network_security_rule", b


def route_body(s: Props) -> dict:
    return {"name": s.get("name"), "address_prefix": s.get("addressPrefix"),
            "next_hop_type": s.get("nextHopType"),
            "next_hop_in_ip_address": some(s.get("nextHopIpAddress"))}


@maps("Microsoft.Network/routeTables")
def m_rt(c, r, top, p):
    b = base(c, r, top)
    b["bgp_route_propagation_enabled"] = negate(p.get("disableBgpRoutePropagation"))
    routes = p.items("routes")
    b["route"] = some([Block(route_body(s)) for s in routes])
    for i in range(len(routes)):
        p.ignore(f"routes[{i}].id", f"routes[{i}].hasBgpOverride")
    p.ignore("subnets")
    return "azurerm_route_table", b


@maps("Microsoft.Network/routeTables/routes")
def m_route(c, r, top, p):
    p.ignore("hasBgpOverride")
    return "azurerm_route", {**route_body(p), "name": r.name, "resource_group_name": c.rg_name(r),
                             "route_table_name": c.parent_attr(r, "name")}


@maps("Microsoft.Network/publicIPAddresses")
def m_pip(c, r, top, p):
    b = base(c, r, top)
    b["allocation_method"] = p.get("publicIPAllocationMethod", "Dynamic")
    b["sku"] = top.get("sku.name", "Basic")
    tier = top.get("sku.tier")
    b["sku_tier"] = when(tier != "Regional", tier)
    b["zones"] = some(top.get("zones"))
    b["ip_version"] = p.get("publicIPAddressVersion")
    b["idle_timeout_in_minutes"] = p.get("idleTimeoutInMinutes")
    b["domain_name_label"] = p.get("dnsSettings.domainNameLabel")
    b["domain_name_label_scope"] = p.get("dnsSettings.domainNameLabelScope")
    b["reverse_fqdn"] = p.get("dnsSettings.reverseFqdn")
    b["ddos_protection_mode"] = p.get("ddosSettings.protectionMode")
    b["ddos_protection_plan_id"] = p.get("ddosSettings.ddosProtectionPlan.id")
    b["public_ip_prefix_id"] = p.get("publicIPPrefix.id")
    b["ip_tags"] = some({t.get("ipTagType"): t.get("tag") for t in p.items("ipTags")})
    p.ignore("ipAddress", "ipConfiguration", "natGateway", "dnsSettings.fqdn", "ipTags")
    return "azurerm_public_ip", b


@maps("Microsoft.Network/networkInterfaces")
def m_nic(c, r, top, p):
    b = base(c, r, top)
    b["accelerated_networking_enabled"] = p.get("enableAcceleratedNetworking")
    b["ip_forwarding_enabled"] = p.get("enableIPForwarding")
    b["dns_servers"] = some(p.get("dnsSettings.dnsServers"))
    b["internal_dns_name_label"] = p.get("dnsSettings.internalDnsNameLabel")
    aux, sku = p.get("auxiliaryMode"), p.get("auxiliarySku")
    b["auxiliary_mode"], b["auxiliary_sku"] = when(aux != "None", aux), when(sku != "None", sku)
    cfgs, blocks, asgs = p.items("ipConfigurations"), [], []
    if not cfgs:
        raise Unsupported("it has no IP configuration in the export")
    for i in cfgs:
        alloc = recase(i.get("privateIPAllocationMethod", "Dynamic"), "Static Dynamic")
        ip = i.get("privateIPAddress")
        blocks.append(Block({
            "name": i.get("name"), "primary": when(len(cfgs) > 1, i.get("primary")),
            "subnet_id": i.get("subnet.id"), "private_ip_address_allocation": alloc,
            "private_ip_address": when(alloc != "Dynamic", ip),
            "private_ip_address_version": i.get("privateIPAddressVersion"),
            "public_ip_address_id": i.get("publicIPAddress.id"),
            "gateway_load_balancer_frontend_ip_configuration_id": i.get("gatewayLoadBalancer.id")}))
        i.ignore("id", "primary", "publicIPAddress", "subnet")
        for pool in i.items("loadBalancerBackendAddressPools"):
            pid = pool.get("id")
            c.extra("azurerm_network_interface_backend_address_pool_association", pid.split("/")[-1], {
                "network_interface_id": c.link_id(r.id), "ip_configuration_name": i.get("name"),
                "backend_address_pool_id": pid}, f"{r.id}/ipConfigurations/{i.get('name')}|{pid}")
        for asg in i.items("applicationSecurityGroups"):
            if asg.get("id") not in asgs:
                asgs.append(asg.get("id"))
    b["ip_configuration"] = blocks
    for a in asgs:
        c.extra("azurerm_network_interface_application_security_group_association", a.split("/")[-1], {
            "network_interface_id": c.link_id(r.id), "application_security_group_id": a}, f"{r.id}|{a}")
    nsg = p.get("networkSecurityGroup.id")
    if nsg:
        c.extra("azurerm_network_interface_security_group_association", "", {
            "network_interface_id": c.link_id(r.id), "network_security_group_id": nsg}, f"{r.id}|{nsg}")
    p.ignore("macAddress", "primary", "virtualMachine", "nicType", "vnetEncryptionSupported",
             "dnsSettings.appliedDnsServers", "dnsSettings.internalDomainNameSuffix", "hostedWorkloads",
             "tapConfigurations", "allowPort25Out", "defaultOutboundConnectivityEnabled")
    top.ignore("kind")
    return "azurerm_network_interface", b


@maps("Microsoft.Network/natGateways")
def m_nat(c, r, top, p):
    b = base(c, r, top)
    b["sku_name"] = top.get("sku.name", "Standard")
    b["idle_timeout_in_minutes"] = p.get("idleTimeoutInMinutes")
    b["zones"] = some(top.get("zones"))
    for ip in p.items("publicIpAddresses"):
        pid = ip.get("id")
        c.extra("azurerm_nat_gateway_public_ip_association", pid.split("/")[-1], {
            "nat_gateway_id": c.link_id(r.id), "public_ip_address_id": pid}, f"{r.id}|{pid}")
    p.ignore("subnets")
    top.ignore("sku.tier")
    return "azurerm_nat_gateway", b
