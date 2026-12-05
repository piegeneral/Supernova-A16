/*
 * Apple T8120 SoC (iPhone 15).
 * Copyright (c) 2023-2026 Visual Ehrmanntraut (VisualEhrmanntraut), Christian Inci (chris-pcguy).
 * License: GNU Affero General Public License v3.0 or later.
 */

#pragma once

#include "qemu/osdep.h"
#include "exec/hwaddr.h"
#include "hw/arm/a13.h"
#include "hw/arm/iboot/iboot.h"
#include "hw/boards.h"
#include "hw/sysbus.h"
#include "qapi/qapi-types-usb.h"
#include "system/kvm.h"

#define TYPE_APPLE_T8120 MACHINE_TYPE_NAME("t8120")
OBJECT_DECLARE_TYPE(AppleT8120MachineState, AppleT8120MachineClass, APPLE_T8120)

struct AppleT8120MachineClass {
    MachineClass parent;
};

struct AppleT8120MachineState {
    MachineState parent;
    /* The A16 CPU implementation currently reuses the A13 state layout. */
    AppleA13State*  cpus[A13_MAX_CPU];
    AppleA13Cluster clusters[A13_MAX_CLUSTER];
    SysBusDevice*   aic;
    AppleBootInfo   boot_info;
    uint64_t        ecid;
    uint8_t         pmgr_reg[0x100000];
    MemoryRegion    amcc;
    uint8_t         amcc_reg[0x180000];
    bool            force_dfu;
    uint32_t        board_id;
    uint32_t        chip_revision;
    char*           usb_uplink_addr;
    USBUplinkType   usb_uplink_type;
    uint32_t        usb_uplink_compression_limit;
    bool            usb_uplink_mdns;
    char*           model_number;
    char*           region_info;
    char*           config_number;
    char*           serial_number;
    char*           mlb_serial_number;
    char*           regulatory_model;
    uint32_t        disp_width;
    uint32_t        disp_height;
};
