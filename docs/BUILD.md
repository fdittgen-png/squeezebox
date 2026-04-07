# Build Guide

This document covers building SqueezeOS custom firmware for the Squeezebox Touch (fab4).

## Prerequisites

- **Docker** (Desktop or Engine) — required for the 32-bit Ubuntu build environment
- **Git**
- **8 GB+ RAM** recommended for BitBake builds
- **20 GB+ free disk space** for build artifacts

## Docker Build Environment

SqueezeOS requires an older 32-bit Ubuntu environment with specific toolchain versions. A Docker container isolates this from your host system.

```bash
# Pull or build the 32-bit build environment
docker build -t squeezeos-builder -f firmware/Dockerfile .

# Start the container with sources mounted
docker run -it --name squeezeos-build \
  -v $(pwd):/workspace \
  squeezeos-builder /bin/bash
```

> **Note:** The build environment must be 32-bit (i386). The ARM cross-compiler and BitBake recipes expect a 32-bit host userland.

## Cloning Source Repositories

```bash
# Clone the community SqueezeOS (branch public/9.0)
git clone -b public/9.0 https://github.com/ralph-irving/squeezeos.git

# Clone SqueezePlay UI source
git clone https://github.com/ralph-irving/squeezeos-squeezeplay.git
```

Place both repositories alongside this project or inside the Docker container's workspace.

## BitBake Build Commands

SqueezeOS uses OpenEmbedded/BitBake as its build system. All build commands run inside the Docker container.

```bash
cd squeezeos

# Source the build environment
source oe-init-build-env

# Set the target machine to fab4 (Squeezebox Touch)
export MACHINE=fab4

# Build the full firmware image
bitbake squeezeos-image

# Build a specific package only
bitbake shairport-sync
bitbake snapcast-client
```

### Common BitBake Options

| Command | Purpose |
|---------|---------|
| `bitbake squeezeos-image` | Full firmware image |
| `bitbake -c clean <package>` | Clean a package build |
| `bitbake -c devshell <package>` | Open a development shell for a package |
| `bitbake -e <package> \| grep ^S=` | Show source directory for a package |

## Cross-Compile Toolchain

For compiling individual components outside of BitBake (e.g., iterating on shairport-sync), use the cross-compile toolchain extracted from the build environment.

```bash
# Source the toolchain environment
source /opt/squeezeos/environment-setup-armv6-squeezeos-linux-gnueabi

# Verify the compiler
${CC} --version
# Should show arm-squeezeos-linux-gnueabi-gcc

# Example: cross-compile shairport-sync
cd shairport-sync
autoreconf -fi
./configure --host=arm-squeezeos-linux-gnueabi \
  --with-alsa --with-avahi --with-ssl=openssl \
  --with-soxr --with-metadata
make
```

### Toolchain Variables

The toolchain environment script sets these variables:

| Variable | Value |
|----------|-------|
| `CC` | `arm-squeezeos-linux-gnueabi-gcc` |
| `CXX` | `arm-squeezeos-linux-gnueabi-g++` |
| `AR` | `arm-squeezeos-linux-gnueabi-ar` |
| `STRIP` | `arm-squeezeos-linux-gnueabi-strip` |
| `CFLAGS` | `-march=armv6 -mfpu=vfp -mfloat-abi=softfp` |

## Output Artifacts

After a successful build, artifacts are located in the BitBake deploy directory:

| Artifact | Path | Purpose |
|----------|------|---------|
| `squeezeos-image-fab4.bin` | `tmp/deploy/images/fab4/` | Full firmware image for flashing |
| `custom.fab4.bin` | Generated from above | Firmware update file for LMS method |
| `zImage` | `tmp/deploy/images/fab4/` | Linux kernel image |
| `rootfs.ubi` | `tmp/deploy/images/fab4/` | Root filesystem (UBIFS) |
| Individual `.ipk` packages | `tmp/deploy/ipk/` | Installable packages for on-device updates |

### Artifact Details

- **squeezeos-image-fab4.bin** — Combined kernel + rootfs image suitable for SD card or USB flashing. This is the primary output.
- **zImage** — Standalone kernel, useful for TFTP recovery via RedBoot.
- **rootfs.ubi** — UBIFS root filesystem image for NAND flash.
- **.ipk packages** — Individual packages that can be installed on a running device via `opkg install`.
