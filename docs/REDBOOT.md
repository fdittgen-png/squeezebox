# RedBoot Bootloader Documentation

This document covers the RedBoot bootloader on the Squeezebox Touch, including recovery procedures and configuration.

> **WARNING:** Incorrect bootloader configuration can permanently brick your device. The bootloader (U-Boot/RedBoot) is NOT field-upgradeable. If you corrupt the bootloader, the device cannot be recovered without UART serial access and specialized hardware tools.

## Overview

The Squeezebox Touch uses RedBoot (a variant based on eCos) as its bootloader. RedBoot initializes the hardware, loads the Linux kernel from NAND flash, and boots the system. It also provides a recovery interface accessible via telnet.

## Entering RedBoot

1. Connect the Squeezebox Touch to your network via **Ethernet** (WiFi is not available in RedBoot).
2. **Power off** the device completely.
3. **Hold the reset button** (small hole on the bottom of the device) using a paperclip or pin.
4. While holding reset, **power on** the device.
5. Continue holding reset for approximately **2 seconds**, then release.
6. The device will enter RedBoot and obtain an IP address via DHCP.
7. Connect via telnet:
   ```bash
   telnet <touch-ip> 9000
   ```
   You should see the `RedBoot>` prompt.

> **Tip:** Use `arp -a` or check your router's DHCP lease table to find the device's IP address if unknown.

## Key Commands

| Command | Description |
|---------|-------------|
| `fconfig` | View or modify bootloader configuration variables |
| `fconfig -l` | List all configuration variables |
| `ubi attach <device>` | Attach a UBI device for UBI volume operations |
| `ubi load <volume> <server> <file>` | Load a file from TFTP into a UBI volume |
| `exec` | Execute the loaded kernel image |
| `clock` | Display or set the system clock |
| `reset` | Reboot the device |
| `help` | Show available commands |
| `version` | Display RedBoot version information |

### fconfig Examples

```
RedBoot> fconfig -l
boot_script: true
boot_script_data:
.. fis load kernel
.. exec
boot_script_timeout: 3
console_baud_rate: 115200
...

RedBoot> fconfig boot_script_timeout
boot_script_timeout: 3
>> 10
Update RedBoot non-volatile configuration - continue (y/n)? y
```

## Bootloader Variables

| Variable | Description | Default |
|----------|-------------|---------|
| `kernelblock` | UBI volume name for the active kernel | `kernel` |
| `mtdset` | Active MTD partition set (A or B) | `A` |
| `boot_script` | Whether to execute the boot script automatically | `true` |
| `boot_script_timeout` | Seconds to wait before auto-boot (allows telnet connection) | `3` |
| `console_baud_rate` | UART serial console baud rate | `115200` |

## A/B Partition Switching

The Squeezebox Touch uses an A/B partition scheme for firmware redundancy:

| Partition Set | Kernel Volume | Root Filesystem |
|---------------|---------------|-----------------|
| A | `kernel` | `rootfs` |
| B | `kernel2` | `rootfs2` |

When firmware is updated, it is written to the inactive partition set. On successful boot, the active set is swapped.

### Manually Switching Partitions

From the RedBoot prompt:

```
RedBoot> fconfig mtdset
mtdset: A
>> B
Update RedBoot non-volatile configuration - continue (y/n)? y

RedBoot> reset
```

This forces the device to boot from partition set B on the next boot.

### REW Button Recovery

The REW (rewind) button on the front panel provides a simpler way to switch partitions:

1. Power off the device.
2. Hold the **REW button** (left-most transport button).
3. Power on while holding REW.
4. The device boots from the alternate partition set.

This does not permanently change the active partition — it is a one-time override. Use this to recover from a bad firmware update.

## TFTP-Based Recovery Procedure

Use this procedure to flash new firmware when the device cannot boot normally.

### Prerequisites

- A TFTP server running on your network
- `zImage` (kernel) and `rootfs.ubi` (root filesystem) files served by the TFTP server
- Ethernet connection between the Touch and your network

### Setup TFTP Server

**Linux:**
```bash
sudo apt install tftpd-hpa
sudo cp zImage rootfs.ubi /srv/tftp/
sudo systemctl restart tftpd-hpa
```

**macOS:**
```bash
# Place files in /private/tftpboot/
sudo cp zImage rootfs.ubi /private/tftpboot/
sudo launchctl start com.apple.tftpd
```

### Flash Procedure

1. Enter RedBoot (see "Entering RedBoot" above).
2. At the `RedBoot>` prompt:

```
# Attach UBI device (MTD partition 3 is the UBI area)
RedBoot> ubi attach /dev/mtd/3

# Flash the kernel
RedBoot> ubi load kernel <tftp-server-ip> zImage

# Flash the root filesystem
RedBoot> ubi load rootfs <tftp-server-ip> rootfs.ubi

# Boot the new firmware
RedBoot> exec
```

3. If the system boots successfully, the new firmware is active.

### Flashing the Alternate Partition Set

To flash the B partition set instead (preserving the current A set as fallback):

```
RedBoot> ubi attach /dev/mtd/3
RedBoot> ubi load kernel2 <tftp-server-ip> zImage
RedBoot> ubi load rootfs2 <tftp-server-ip> rootfs.ubi

# Switch to partition set B
RedBoot> fconfig mtdset
mtdset: A
>> B
Update RedBoot non-volatile configuration - continue (y/n)? y

RedBoot> reset
```

## Board Revision Compatibility

| Revision | RedBoot Access | Notes |
|----------|---------------|-------|
| 0002 | Supported | Original production run |
| 0003 | Supported | Most common revision |
| 0004 | Supported | |
| 0005 | Supported | Latest revision |

All supported board revisions use the same RedBoot interface and recovery procedures.

## UART Serial Console

For advanced debugging or recovery when telnet access is not available, a UART serial console is accessible on the Squeezebox Touch circuit board.

### Access Points

The UART pins are located on an unpopulated header on the main PCB. You will need to open the device enclosure and solder or clip leads to the header.

| Pin | Signal | Description |
|-----|--------|-------------|
| 1 | GND | Ground |
| 2 | TXD | Transmit (Touch to PC) |
| 3 | RXD | Receive (PC to Touch) |
| 4 | VCC | 3.3V (do not connect to USB serial adapter) |

### Serial Settings

| Parameter | Value |
|-----------|-------|
| Baud rate | 115200 |
| Data bits | 8 |
| Parity | None |
| Stop bits | 1 |
| Flow control | None |

### Connecting

1. Use a **3.3V USB-to-UART adapter** (e.g., FTDI FT232R, CP2102). Do **not** use a 5V adapter — it may damage the board.
2. Connect GND, TXD, and RXD. Do **not** connect VCC.
3. Open a serial terminal:
   ```bash
   screen /dev/ttyUSB0 115200
   # or
   minicom -D /dev/ttyUSB0 -b 115200
   ```
4. Power on the device. You should see RedBoot messages followed by Linux kernel boot output.

> **WARNING:** Opening the device enclosure may void any remaining warranty. Handle the PCB with care to avoid electrostatic damage.

## Critical Warnings

- **U-Boot is NOT field-upgradeable.** The bootloader resides in a protected area of NAND flash. There is no supported method to update it from software. If the bootloader is corrupted, the device requires JTAG or similar hardware-level recovery.
- **Do not modify `fconfig` variables unless you understand the consequences.** Incorrect settings (e.g., wrong `boot_script_data`) can prevent the device from booting.
- **Always keep at least one known-good partition set.** Flash new firmware to the inactive partition and test before switching permanently.
- **Telnet to port 9000 is unencrypted.** Use only on trusted local networks.
