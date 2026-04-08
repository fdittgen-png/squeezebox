# Installation Guide

This document covers installing custom firmware on the Squeezebox Touch.

> **WARNING:** Flashing firmware carries a risk of bricking your device. Always make a backup first. The RedBoot recovery method can recover most situations, but hardware UART access may be needed as a last resort.

## Prerequisites

### Board Revision Compatibility

The custom firmware supports Squeezebox Touch board revisions **0002 through 0005**. Check your board revision in:

**Settings > Advanced > About**

| Revision | Status |
|----------|--------|
| 0002 | Supported |
| 0003 | Supported |
| 0004 | Supported |
| 0005 | Supported |

### Backup

Before installing, back up your current firmware and settings:

1. SSH into the device: `ssh root@<touch-ip>`
2. Back up the NAND partitions:
   ```bash
   cat /dev/mtd2 > /tmp/kernel_backup.bin
   cat /dev/mtd3 > /tmp/rootfs_backup.bin
   ```
3. Copy the backups off the device:
   ```bash
   scp root@<touch-ip>:/tmp/*_backup.bin .
   ```

## Installation Methods

### Method 1: SD Card (Recommended)

The simplest and safest method.

1. Format an SD card as FAT32.
2. Copy the firmware `.bin` file to the root of the SD card.
3. Rename it to `fab4.bin` (exact name required).
4. Insert the SD card into the Squeezebox Touch.
5. Reboot the device.
6. The Touch will detect the firmware on the SD card and begin flashing automatically.
7. The screen will show progress. **Do not power off during this process.**
8. The device will reboot automatically when complete.

### Method 2: USB Drive

Same as the SD card method, but using a USB drive:

1. Format a USB drive as FAT32.
2. Copy `fab4.bin` to the root of the drive.
3. Insert the USB drive into the Touch.
4. Reboot the device.
5. Wait for the flashing process to complete.

### Method 3: LMS (Logitech Media Server)

Install via your LMS server without physical access to the device:

1. On your LMS server, create the update cache directory if it does not exist:
   ```bash
   mkdir -p <LMS-dir>/Cache/Updates/
   ```
2. Copy the firmware file into that directory:
   ```bash
   cp squeezeos-image-fab4.bin <LMS-dir>/Cache/Updates/custom.fab4.bin
   ```
   The file **must** be named `custom.fab4.bin`.
3. On the Squeezebox Touch, go to **Settings > Advanced > Software Update**.
4. The Touch will detect the custom firmware and offer to install it.
5. Confirm the update and wait for the process to complete.

### Method 4: RedBoot Recovery

Use this method if the device does not boot normally. See [REDBOOT.md](REDBOOT.md) for full details.

1. Connect the Touch to your network via Ethernet.
2. Hold the **reset button** on the bottom of the device for 2 seconds while powering on.
3. The device will enter RedBoot and obtain a DHCP address.
4. Connect via telnet:
   ```bash
   telnet <touch-ip> 9000
   ```
5. Load and flash the kernel and rootfs via TFTP:
   ```
   RedBoot> ubi attach /dev/mtd/3
   RedBoot> ubi load kernel <tftp-server-ip> zImage
   RedBoot> ubi load rootfs <tftp-server-ip> rootfs.ubi
   RedBoot> exec
   ```

## Rollback Procedure

If the custom firmware has issues, you can roll back to the previous firmware:

1. **Power off** the Squeezebox Touch.
2. **Hold the REW (rewind) button** on the front panel.
3. While holding REW, **power on** the device.
4. Continue holding REW until you see the recovery screen.
5. The device will boot from the alternate (A/B) partition, which contains the previous firmware.

> **Note:** The Squeezebox Touch uses an A/B partition scheme. When new firmware is flashed, it goes to the inactive partition. The REW button forces a boot from the alternate partition.

## Factory Reset

To erase all custom settings and return to a clean state (while keeping the currently installed firmware):

1. SSH into the device:
   ```bash
   ssh root@<touch-ip>
   ```
2. Erase the UBIFS overlay:
   ```bash
   ubirmvol /dev/ubi0 --name=overlay
   ```
3. Reboot:
   ```bash
   reboot
   ```

This removes all user configuration changes stored in the overlay filesystem, restoring the default state of the installed firmware.

## CLI-Based Install Workflow

The Python CLI tools can assist with installation preparation and verification.

### Pre-Install Checks

```bash
# Run flash wear audit before writing new firmware
python -m tools flash audit

# Run security audit on the firmware
python -m tools security audit
```

### Firmware Operations

```bash
# Package firmware from a build manifest
python -m tools firmware pack --manifest manifest.json --output fab4.bin

# Verify a firmware binary before installing
python -m tools firmware verify fab4.bin

# Extract firmware to inspect contents
python -m tools firmware extract fab4.bin --output ./inspected/
```

### Device Connection Testing

```bash
# Show hardware test definitions
python -m tools hardware info

# Query LMS for player status
python -m tools lms status --player 00:04:20:xx:xx:xx --host <lms-ip>
```

## Post-Installation

After successful installation:

1. The device will reboot and show the setup wizard.
2. Connect to your network (Ethernet recommended for initial setup).
3. SSH access is available: `ssh root@<touch-ip>` (default: no password).
4. Configure services as described in [SERVICES.md](SERVICES.md).

## Troubleshooting

| Symptom | Solution |
|---------|----------|
| Device does not boot after flash | Use REW button rollback or RedBoot recovery |
| SD card not detected | Ensure FAT32 format, file named exactly `fab4.bin` |
| LMS does not show update | Verify file is named `custom.fab4.bin` in correct directory |
| Telnet to port 9000 fails | Ensure Ethernet is connected, try holding reset longer |
