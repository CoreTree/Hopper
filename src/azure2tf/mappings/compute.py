"""Virtual machines, disks and availability sets."""
from __future__ import annotations

import re
from typing import Optional

from azure2tf.errors import Unsupported
from azure2tf.hcl import Block
from azure2tf.ids import build_id
from azure2tf.resource import Props, Resource, ci_get
from azure2tf.tokens import tok
from azure2tf.mappings.registry import base, identity, is_on, maps, recase, some, when


@maps("Microsoft.Compute/disks")
def m_disk(c, r, top, p):
    b = base(c, r, top)
    b["storage_account_type"] = top.get("sku.name", "Standard_LRS")
    b["create_option"] = opt = p.get("creationData.createOption", "Empty")
    b["disk_size_gb"] = p.get("diskSizeGB")
    b["os_type"] = p.get("osType")
    b["hyper_v_generation"] = p.get("hyperVGeneration")
    src = p.get("creationData.sourceResourceId")
    b["source_resource_id"] = when(opt in ("Copy", "Restore"), src)
    b["source_uri"] = p.get("creationData.sourceUri")
    b["storage_account_id"] = p.get("creationData.storageAccountId")
    b["image_reference_id"] = p.get("creationData.imageReference.id")
    b["gallery_image_reference_id"] = p.get("creationData.galleryImageReference.id")
    b["zone"] = (top.get("zones") or [None])[0]
    if str(b["storage_account_type"]).startswith(("Ultra", "PremiumV2")):
        b["disk_iops_read_write"] = p.get("diskIOPSReadWrite")
        b["disk_mbps_read_write"] = p.get("diskMBpsReadWrite")
        b["logical_sector_size"] = p.get("creationData.logicalSectorSize")
    p.ignore("diskIOPSReadWrite", "diskMBpsReadWrite", "diskSizeBytes", "diskState", "LastOwnershipUpdateTime",
             "creationData.sourceUniqueId")
    b["max_shares"] = when((p.get("maxShares") or 1) != 1, p.get("maxShares"))
    b["on_demand_bursting_enabled"] = p.get("burstingEnabled")
    b["network_access_policy"] = p.get("networkAccessPolicy")
    b["disk_access_id"] = p.get("diskAccessId")
    b["public_network_access_enabled"] = is_on(p.get("publicNetworkAccess"))
    b["disk_encryption_set_id"] = p.get("encryption.diskEncryptionSetId")
    if p.get("encryption.type") not in (None, "EncryptionAtRestWithPlatformKey") and not b["disk_encryption_set_id"]:
        p.seen.discard("encryption.type")
    sec = p.get("securityProfile.securityType")
    b["trusted_launch_enabled"] = when(sec == "TrustedLaunch", True)
    if sec not in (None, "TrustedLaunch", "Standard"):
        b["security_type"] = sec
    p.ignore("tier", "supportsHibernation", "supportedCapabilities")
    top.ignore("sku.tier", "managedBy")
    return "azurerm_managed_disk", b


@maps("Microsoft.Compute/availabilitySets")
def m_avset(c, r, top, p):
    b = base(c, r, top)
    b["platform_fault_domain_count"] = p.get("platformFaultDomainCount")
    b["platform_update_domain_count"] = p.get("platformUpdateDomainCount")
    b["managed"] = is_on(top.get("sku.name", "Classic"), "Aligned")
    b["proximity_placement_group_id"] = p.get("proximityPlacementGroup.id")
    p.ignore("virtualMachines")
    return "azurerm_availability_set", b


def vm_blocker(r: Resource) -> Optional[str]:
    """Why a VM cannot be an azurerm_{linux,windows}_virtual_machine, or None."""
    p = Props(r.raw.get("properties"))
    s = p.sub("storageProfile")
    if not s.get("imageReference"):
        return "its OS disk was attached rather than created from an image"
    if s.get("osDisk.vhd"):
        return "it uses unmanaged (VHD) disks"
    if not p.get("osProfile"):
        return "it has no OS profile"
    if not p.get("networkProfile.networkInterfaces"):
        return "it creates its network interfaces inline"
    if any(str(d.get("createOption")).lower() not in ("attach", "empty") for d in s.items("dataDisks")):
        return "it has data disks created from an image"
    return None


@maps("Microsoft.Compute/virtualMachines")
def m_vm(c, r, top, p):
    why = vm_blocker(r)
    if why:
        raise Unsupported(why)
    os_, sp = p.sub("osProfile"), p.sub("storageProfile")
    disk = sp.sub("osDisk")
    windows = str(disk.get("osType", "")).lower() == "windows" or (
        ci_get(os_.data, "windowsConfiguration") is not None)
    cfg = os_.sub("windowsConfiguration" if windows else "linuxConfiguration")
    b = base(c, r, top)
    b["size"] = p.get("hardwareProfile.vmSize")
    b["computer_name"] = os_.get("computerName")
    b["admin_username"] = os_.get("adminUsername")
    ignore = []
    keys = cfg.items("ssh.publicKeys")
    uses_password = windows or not cfg.get("disablePasswordAuthentication")
    if uses_password:
        b["admin_password"] = os_.get("adminPassword") or c.missing(
            r, "admin_password", f"Administrator password for VM {r.name}", sensitive=True)
        ignore.append("admin_password")
    os_.ignore("adminPassword")
    if not windows:
        b["disable_password_authentication"] = not uses_password
        b["admin_ssh_key"] = some([Block({
            "username": (re.match(r"/home/([^/]+)/", str(k.get("path", ""))) or [0, b["admin_username"]])[1],
            "public_key": k.get("keyData") or c.missing(r, "ssh_public_key", f"SSH public key for VM {r.name}")})
            for k in keys])
        cfg.ignore("ssh")
    else:
        b["automatic_updates_enabled"] = cfg.get("enableAutomaticUpdates")
        b["timezone"] = cfg.get("timeZone")
        b["hotpatching_enabled"] = when(cfg.get("patchSettings.enableHotpatching"), True)
        b["winrm_listener"] = some([Block({"protocol": recase(w.get("protocol"), "Http Https"),
                                           "certificate_url": w.get("certificateUrl")})
                                    for w in cfg.items("winRM.listeners")])
    b["network_interface_ids"] = [n.get("id") for n in sorted(
        p.items("networkProfile.networkInterfaces"), key=lambda n: n.get("primary") is not True)]
    p.ignore("networkProfile")
    b["provision_vm_agent"] = cfg.get("provisionVMAgent")
    b["patch_mode"] = cfg.get("patchSettings.patchMode")
    b["patch_assessment_mode"] = cfg.get("patchSettings.assessmentMode")
    b["vm_agent_platform_updates_enabled"] = when(cfg.get("enableVMAgentPlatformUpdates"), True)
    b["allow_extension_operations"] = os_.get("allowExtensionOperations")
    os_.ignore("requireGuestProvisionSignal")
    for arm, tf, src in (("customData", "custom_data", os_), ("userData", "user_data", p)):
        b[tf] = src.get(arm)
        if b[tf] and tf == "custom_data":
            ignore.append(tf)
    b["availability_set_id"] = p.get("availabilitySet.id")
    b["proximity_placement_group_id"] = p.get("proximityPlacementGroup.id")
    b["zone"] = (top.get("zones") or [None])[0]
    b["license_type"] = p.get("licenseType")
    prio = p.get("priority")
    b["priority"] = when(prio == "Spot", prio)
    b["eviction_policy"] = when(prio == "Spot", p.get("evictionPolicy"))
    b["max_bid_price"] = when(prio == "Spot", p.get("billingProfile.maxPrice"))
    b["encryption_at_host_enabled"] = p.get("securityProfile.encryptionAtHost")
    b["secure_boot_enabled"] = p.get("securityProfile.uefiSettings.secureBootEnabled")
    b["vtpm_enabled"] = p.get("securityProfile.uefiSettings.vTpmEnabled")
    p.ignore("securityProfile.securityType")
    b["disk_controller_type"] = sp.get("diskControllerType")

    disk_id = disk.get("managedDisk.id")
    twin = c.by_id.get(str(disk_id).lower()) if disk_id else None
    stype = disk.get("managedDisk.storageAccountType") or (
        ((twin.raw.get("sku") or {}).get("name")) if twin else None)
    b["os_disk"] = Block({
        "name": disk.get("name"), "caching": disk.get("caching", "ReadWrite"),
        "storage_account_type": stype or c.missing(r, "os_disk_type", f"OS disk type for VM {r.name}, e.g. Premium_LRS"),
        "disk_size_gb": disk.get("diskSizeGB"),
        "disk_encryption_set_id": disk.get("managedDisk.diskEncryptionSet.id"),
        "write_accelerator_enabled": when(disk.get("writeAcceleratorEnabled"), True),
        "diff_disk_settings": when(disk.get("diffDiskSettings.option"), Block({
            "option": disk.get("diffDiskSettings.option"), "placement": disk.get("diffDiskSettings.placement")}))})
    disk.ignore("createOption", "deleteOption")
    image = sp.sub("imageReference")
    b["source_image_id"] = image.get("id") or image.get("communityGalleryImageId") or image.get("sharedGalleryImageId")
    if not b["source_image_id"]:
        b["source_image_reference"] = Block({k: image.get(k) for k in ("publisher", "offer", "sku", "version")})
    image.ignore("exactVersion")
    plan = top.sub("plan")
    b["plan"] = when(plan, Block({k: plan.get(k) for k in ("name", "product", "publisher")}))
    if p.get("diagnosticsProfile.bootDiagnostics.enabled"):
        b["boot_diagnostics"] = Block({"storage_account_uri": p.get("diagnosticsProfile.bootDiagnostics.storageUri")})
    ultra, hib = p.get("additionalCapabilities.ultraSSDEnabled"), p.get("additionalCapabilities.hibernationEnabled")
    if ultra or hib:
        b["additional_capabilities"] = Block({"ultra_ssd_enabled": ultra, "hibernation_enabled": hib})
    b["identity"] = identity(top)
    if ignore:
        # Azure never returns these; without this an imported VM would be replaced.
        b["lifecycle"] = Block({"ignore_changes": [tok(x) for x in ignore]})

    for d in sp.items("dataDisks"):
        lun = d.get("lun")
        did = d.get("managedDisk.id")
        option = d.get("createOption")
        if not did:
            name = d.get("name") or f"{r.name}_disk{lun}"
            did = build_id(r.id[:r.id.lower().index("/providers/")], "Microsoft.Compute/disks", [name])
            address = c.extra("azurerm_managed_disk", f"disk{lun}", {
                "name": name, "resource_group_name": c.rg_name(r), "location": b["location"],
                "storage_account_type": d.get("managedDisk.storageAccountType", "Standard_LRS"),
                "create_option": "Empty", "disk_size_gb": d.get("diskSizeGB"), "zone": b["zone"],
                "tags": c.tail_tags}, did)
            target = tok(address + ".id")
            option = "Attach"
        else:
            target = did
        c.extra("azurerm_virtual_machine_data_disk_attachment", f"lun{lun}", {
            "managed_disk_id": target, "virtual_machine_id": c.link_id(r.id), "lun": lun,
            "caching": d.get("caching", "None"), "create_option": when(option == "Empty", "Empty"),
            "write_accelerator_enabled": when(d.get("writeAcceleratorEnabled"), True)},
            f"{r.id}/dataDisks/{did.split('/')[-1]}")
    sp.ignore("dataDisks")
    return ("azurerm_windows_virtual_machine" if windows else "azurerm_linux_virtual_machine"), b
