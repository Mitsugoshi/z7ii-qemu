/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Independent Z 7II C 1.70 load-only machine, based on WonderLantern Z7 QEMU.
 * No Z7 firmware-specific startup assistance is applied here.
 */
#include "qemu/osdep.h"
#include "qapi/error.h"
#include "qemu/error-report.h"
#include "hw/boards.h"
#include "hw/arm/machines-qom.h"
#include "hw/loader.h"
#include "hw/core/cpu.h"
#include "hw/qdev-properties.h"
#include "target/arm/cpu.h"

void z72_hardware_init(MachineState *machine);

#define Z72_BASE 0x10020000
#define Z72_SIZE 38239098
#define Z72_SHA "478caf02dba41fa9144c0c4b6e1a051dc556d40e51a79a308bdd1169efb9dbbe"

static void z72_init(MachineState *machine)
{
    g_autofree gchar *data = NULL;
    g_autofree gchar *sha = NULL;
    gsize length = 0;
    GError *error = NULL;
    MemoryRegion *rom = g_new0(MemoryRegion, 1);
    DeviceState *loader;

    if (!machine->firmware ||
        !g_file_get_contents(machine->firmware, &data, &length, &error)) {
        error_report("Z72 requires validated master via -bios: %s",
                     error ? error->message : "missing firmware");
        exit(1);
    }
    sha = g_compute_checksum_for_data(G_CHECKSUM_SHA256,
                                     (const guchar *)data, length);
    if (length != Z72_SIZE || strcmp(sha, Z72_SHA)) {
        error_report("Z72 requires exact C 1.70 master (including CRC)");
        exit(1);
    }
    bool boot = !strcmp(MACHINE_GET_CLASS(machine)->name, "nikon-z7ii-boot");
    if (boot) {
        z72_hardware_init(machine);
    } else {
    for (unsigned n = 0; n < machine->smp.cpus; n++) {
        Object *cpu = object_new(machine->cpu_type);
        /* These are master-SoC cores, NOT the two EXPEED processors. */
        object_property_set_bool(cpu, "start-powered-off", n != 0, &error_fatal);
        qdev_realize(DEVICE(cpu), NULL, &error_fatal);
    }
    /* Migratable ROM registration accepts a DeviceState owner or NULL;
     * MachineState is not a DeviceState (same convention as the Z7 board). */
    memory_region_init_rom(rom, NULL, "z72-master-rom",
                           0x03000000, &error_fatal);
    memory_region_add_subregion(get_system_memory(), Z72_BASE, rom);
    rom_add_blob_fixed("z72-stock-master", data, length, Z72_BASE);

    }

    /* Generic loader sets CPU0 PC on reset without modifying the image. */
    loader = qdev_new("loader");
    qdev_prop_set_uint64(loader, "addr", Z72_BASE);
    qdev_prop_set_uint32(loader, "cpu-num", 0);
    qdev_realize_and_unref(loader, NULL, &error_fatal);
    if (boot) {
        loader = qdev_new("loader");
        qdev_prop_set_uint64(loader, "addr", Z72_BASE);
        qdev_prop_set_uint32(loader, "cpu-num", 1);
        qdev_realize_and_unref(loader, NULL, &error_fatal);
    }
    fprintf(stderr, "Z72_LOAD base=0x10020000 size=%zu sha256=%s "
            "slave_expeed=absent master_core1=%s load_only=%u\n",
            (size_t)length, sha, boot ? "running" : "powered-off", !boot);
}

static void z72_class_init(MachineClass *mc)
{
    mc->desc = "Independent Nikon Z 7II C 1.70 load-only research machine";
    mc->init = z72_init;
    mc->default_cpu_type = ARM_CPU_TYPE_NAME("cortex-a15");
    mc->default_cpus = 2;
    mc->max_cpus = 2;
    mc->min_cpus = 2;
    mc->default_ram_size = 0;
}
DEFINE_MACHINE_ARM("nikon-z7ii", z72_class_init)

static void z72_boot_class_init(MachineClass *mc)
{
    z72_class_init(mc);
    mc->desc = "Independent Nikon Z 7II C 1.70 experimental boot";
}
DEFINE_MACHINE_ARM("nikon-z7ii-boot", z72_boot_class_init)
