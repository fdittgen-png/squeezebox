# Squeezebox Touch Custom Firmware - User Guide

A complete guide to installing, configuring, and using the Squeezebox Touch
custom firmware with modern streaming services.

---

## Table of Contents

1. [What You Get](#what-you-get)
2. [Requirements](#requirements)
3. [Quick Start (5 Minutes)](#quick-start)
4. [Installation Methods](#installation-methods)
5. [First-Time Device Setup](#first-time-device-setup)
6. [Streaming Services](#streaming-services)
7. [Audio Configuration](#audio-configuration)
8. [Network Configuration](#network-configuration)
9. [LMS Streaming Plugins](#lms-streaming-plugins)
10. [Full Deployment Pipeline](#full-deployment-pipeline)
11. [Health Monitoring](#health-monitoring)
12. [Firmware Updates](#firmware-updates)
13. [Troubleshooting](#troubleshooting)
14. [Advanced Topics](#advanced-topics)
15. [CLI Reference](#cli-reference)

---

## What You Get

This custom firmware extends your Logitech Squeezebox Touch with:

| Feature | Description |
|---------|-------------|
| **AirPlay** | Stream from any Apple device via shairport-sync |
| **Spotify** | Spotify Connect via LMS Spotty plugin |
| **Tidal** | Lossless FLAC/MQA streaming |
| **Qobuz** | Hi-Res FLAC up to 24-bit/192kHz |
| **Snapcast** | Multi-room synchronized audio |
| **UPnP/DLNA** | Stream from any DLNA source |
| **BluOS** | Control via BluOS Controller app |
| **NAND Protection** | tmpfs mounts to extend flash lifespan |

Your Squeezebox Touch hardware:
- CPU: ARM1136 @ 533 MHz
- RAM: 128 MB DDR2
- Storage: 128 MB NAND flash
- Audio: AK4420 DAC (24-bit, up to 96kHz)
- S/PDIF digital output (up to 192kHz)
- WiFi 802.11a/b/g + 10/100 Ethernet

---

## Requirements

- A Logitech Squeezebox Touch (any board revision)
- An SD card (FAT32, any size) or USB drive
- A computer on the same network
- Python 3.9+ (for the management tools)
- [Lyrion Music Server](https://lyrion.org) (formerly Logitech Media Server) running on your network

### Install the tools

```bash
git clone https://github.com/fdittgen-png/squeezebox.git
cd squeezebox
pip install -e ".[dev]"
```

---

## Quick Start

The fastest path from stock to fully configured:

```bash
# 1. Build or download the firmware
#    (Download fab4.bin from GitHub Releases, or build from source)

# 2. Flash + provision + install services in one command
python -m tools deploy full \
    --host 192.168.1.50 \
    --firmware fab4.bin \
    --services shairport-sync,snapclient \
    --audio-path internal-dac

# 3. Verify everything works
python -m tools deploy health --host 192.168.1.50
```

That's it. Your Squeezebox Touch now has AirPlay and Snapcast. Read on for
details and customization options.

---

## Installation Methods

### Method 1: SD Card (Recommended)

The safest method. Your existing firmware stays on the inactive partition as
a fallback.

1. Format an SD card as **FAT32**
2. Copy the firmware file to the card root as `fab4.bin`
3. Insert the SD card into the Squeezebox Touch
4. Reboot the device (unplug and replug power)
5. The device will detect the firmware and flash automatically
6. Progress is shown on the touchscreen
7. The device reboots when done

### Method 2: USB Drive

Same as SD card:

1. Format a USB drive as FAT32
2. Copy `fab4.bin` to the root
3. Plug into the Squeezebox Touch USB port
4. Reboot

### Method 3: LMS Server Update

If your Squeezebox Touch is already running and connected to LMS:

1. Copy the firmware to your LMS server:
   ```
   <LMS-install-dir>/Cache/Updates/custom.fab4.bin
   ```
2. On the Touch: **Settings > Advanced > Software Update**
3. The device will find and install the update

### Method 4: Over-the-Air (SSH)

If you have SSH access to the device:

```bash
python -m tools deploy full \
    --host 192.168.1.50 \
    --firmware fab4.bin
```

This uploads the firmware, flashes the inactive partition, switches the boot
flag, and reboots the device.

### Rollback to Previous Firmware

If something goes wrong, the Squeezebox Touch has A/B partitions:

**Quick rollback (hardware):**
1. Power off the device
2. Hold the **REW button** (left-most transport button)
3. Power on while holding REW
4. The device boots from the other partition

**Rollback via CLI:**
```bash
python -m tools deploy rollback --host 192.168.1.50 --confirm
```

---

## First-Time Device Setup

After flashing, provision the device to protect the NAND flash and configure
system basics.

### Automated Provisioning

```bash
python -m tools deploy provision \
    --host 192.168.1.50 \
    --hostname living-room \
    --timezone Europe/Berlin
```

This performs 9 steps:
1. Verifies SSH connectivity
2. Backs up current configuration
3. Mounts tmpfs for `/var/log` (2 MB), `/tmp` (10 MB), `/var/run` (1 MB)
4. Configures log rotation (100 KB max per log, 3 rotations)
5. Sets the device hostname
6. Configures timezone and NTP sync
7. Optimizes NAND settings (noatime, reduced syslog verbosity)
8. Optionally creates swap on SD card
9. Verifies all changes

### Provisioning Options

| Flag | Default | Description |
|------|---------|-------------|
| `--host` | (required) | Device IP address |
| `--hostname` | squeezebox | Device hostname |
| `--timezone` | UTC | Timezone (e.g., `America/New_York`) |
| `--no-tmpfs` | tmpfs enabled | Skip tmpfs setup |
| `--no-logrotate` | logrotate enabled | Skip log rotation |
| `--swap` | disabled | Enable 32 MB swap on SD card |
| `--dry-run` | off | Preview changes without applying |

### Why tmpfs Matters

The Squeezebox Touch uses NAND flash with ~100,000 write cycles. Without
tmpfs, system logs and temp files write directly to flash, wearing it out
in 1-2 years. With tmpfs, these writes go to RAM instead, giving the flash
essentially unlimited lifespan.

**Trade-off:** Logs are lost on reboot. For most users this is fine. If you
need persistent logs, use `--no-tmpfs` and consider external syslog.

### Manual Provisioning Script

If you prefer not to install Python tools, generate a standalone shell script:

```bash
python -m tools deploy provision --host 192.168.1.50 --dry-run
```

Copy the generated script to the device and run it directly.

---

## Streaming Services

### Available Services

| Service | What It Does | RAM | Port |
|---------|-------------|-----|------|
| **shairport-sync** | AirPlay receiver | 15 MB | 5000 |
| **snapclient** | Snapcast multi-room audio | 10 MB | 1704 |
| **gmrender** | UPnP/DLNA renderer | 10 MB | 49152 |
| **bluos** | BluOS Controller app support | 10 MB | 11000 |

The native LMS client uses ~40 MB and is always running. With 128 MB total
RAM and 30 MB for the OS, you have **~58 MB** for additional services.

### Memory Budget

Choose your services carefully:

| Combination | RAM Used | Status |
|-------------|----------|--------|
| LMS only | ~70 MB | Safe |
| LMS + AirPlay | ~85 MB | Safe |
| LMS + AirPlay + Snapcast | ~95 MB | Safe |
| LMS + AirPlay + Snapcast + DLNA | ~105 MB | Tight |
| All services | ~115 MB | Near limit |

### Install Services

```bash
# Install AirPlay and Snapcast
python -m tools deploy services \
    --host 192.168.1.50 \
    --services shairport-sync,snapclient

# Install all services (check memory budget first)
python -m tools deploy services \
    --host 192.168.1.50 \
    --services shairport-sync,snapclient,gmrender,bluos
```

The installer automatically:
- Checks memory budget before installing
- Resolves dependencies (e.g., shairport-sync needs avahi-daemon)
- Deploys configuration files
- Creates init scripts (auto-start on boot)
- Starts the services

### Remove Services

```bash
python -m tools deploy services \
    --host 192.168.1.50 \
    --services snapclient \
    --remove
```

### Service Configuration

Each service has a configuration file on the device:

| Service | Config File |
|---------|-------------|
| shairport-sync | `/etc/shairport-sync.conf` |
| snapclient | `/etc/snapclient.conf` |
| gmrender | `/etc/gmrender.conf` |
| bluos-facade | `/etc/bluos-facade.conf` |

**shairport-sync** (`/etc/shairport-sync.conf`):
```ini
general = {
  name = "Squeezebox Touch";       // Name shown in AirPlay
  output_backend = "alsa";
};
alsa = {
  output_device = "default";       // ALSA device
  mixer_control_name = "DAC";
};
```

**snapclient** (`/etc/snapclient.conf`):
```
SERVER_HOST=192.168.1.10           # Snapcast server IP
SERVER_PORT=1704
CLIENT_NAME=Squeezebox Touch
OUTPUT_DEVICE=default
BUFFER=1000                        # Buffer in ms
```

Edit these files via SSH or use the CLI to reconfigure:

```bash
# SSH into the device and edit directly
ssh root@192.168.1.50
vi /etc/shairport-sync.conf
/etc/init.d/shairport-sync restart
```

---

## Audio Configuration

### Audio Outputs

The Squeezebox Touch has three audio outputs:

| Output | Device | Max Sample Rate | Use Case |
|--------|--------|----------------|----------|
| **Internal DAC** | AK4420, hw:0,0 | 96 kHz | Analog RCA output |
| **S/PDIF** | IMX SSI, hw:0,1 | 192 kHz | Digital coax output |
| **USB DAC** | External, hw:1,0 | Varies | External DAC via USB |

### Set Audio Output

```bash
# Use internal DAC (analog output)
python -m tools deploy full --host 192.168.1.50 \
    --audio-path internal-dac --skip-firmware --skip-services

# Use S/PDIF (digital output)
python -m tools deploy full --host 192.168.1.50 \
    --audio-path spdif --skip-firmware --skip-services

# Use external USB DAC
python -m tools deploy full --host 192.168.1.50 \
    --audio-path usb-dac --skip-firmware --skip-services
```

### Generate ALSA Configuration

To preview or customize the ALSA configuration:

```bash
# Generate default config (internal DAC)
python -m tools alsa generate

# With software mixer (allows multiple streams simultaneously)
python -m tools alsa generate --dmix

# Bit-perfect passthrough (no mixing, best quality)
python -m tools alsa generate --passthrough
```

### When to Use dmix vs Passthrough

- **dmix** (software mixer): Multiple services can play simultaneously.
  Use this if you run AirPlay + LMS and want both to work without
  conflicts. Slight quality reduction due to mixing.

- **passthrough**: Bit-perfect audio, no processing. Best quality.
  Only one service can use the output at a time. Use this if you
  primarily use one source (e.g., LMS only) and want the best sound.

---

## Network Configuration

### View Current Network

```bash
ssh root@192.168.1.50
ifconfig
```

### Configure WiFi

```bash
# Connect to a WPA2 WiFi network
ssh root@192.168.1.50
cat > /etc/wpa_supplicant.conf << 'EOF'
network={
    ssid="YourNetworkName"
    psk="YourPassword"
    key_mgmt=WPA-PSK
    proto=RSN
    pairwise=CCMP
}
EOF
wpa_supplicant -B -i wlan0 -c /etc/wpa_supplicant.conf
udhcpc -i wlan0
```

### Static IP Configuration

```bash
ssh root@192.168.1.50
cat > /etc/network/interfaces << 'EOF'
auto eth0
iface eth0 inet static
    address 192.168.1.50
    netmask 255.255.255.0
    gateway 192.168.1.1
    dns-nameservers 8.8.8.8 8.8.4.4
EOF
/etc/init.d/networking restart
```

### Find Your Squeezebox on the Network

If you don't know your device's IP:

1. Check your router's DHCP lease table
2. The device appears as "Squeezebox" on the network
3. LMS shows connected players with their IP addresses

---

## LMS Streaming Plugins

Streaming services like Spotify, Tidal, and Qobuz work through plugins
installed on your Lyrion Music Server (LMS), not on the device itself.

### Available Plugins

| Plugin | Service | Subscription | Audio Quality |
|--------|---------|-------------|---------------|
| **Spotty** | Spotify | Premium | OGG 320 kbps |
| **TIDAL** | Tidal | HiFi/HiFi+ | FLAC, MQA |
| **Qobuz** | Qobuz | Studio/Sublime | FLAC up to 24/192 |
| **Deezer** | Deezer | HiFi | FLAC CD quality |
| **YouTube** | YouTube Music | Free/Premium | AAC/OPUS variable |
| **SoundCloud** | SoundCloud | Free | MP3/AAC 128-256 kbps |
| **RadioParadise** | Radio Paradise | Free | FLAC lossless |
| **BBC Sounds** | BBC Sounds | Free (UK) | AAC 320 kbps |

### Install a Plugin

1. Open LMS web interface: `http://<lms-ip>:9000`
2. Go to **Settings > Plugins**
3. Find the plugin (e.g., Spotty) and click **Install**
4. Restart LMS when prompted
5. Go to **Settings > Advanced > Spotty** to authenticate

### Plugin Setup Tips

**Spotify (Spotty):**
- Requires Spotify Premium
- After installing, go to Spotty settings in LMS
- Click "Authenticate" and log in with your Spotify account
- Your Squeezebox Touch appears as a Spotify Connect device

**Tidal:**
- Requires Tidal HiFi or HiFi+ subscription
- Authenticate via LMS plugin settings
- HiFi+ enables MQA (Master Quality) on supported tracks

**Qobuz:**
- Requires Qobuz Studio or Sublime subscription
- Sublime enables 24-bit/192kHz Hi-Res streaming
- Best quality available on the Squeezebox Touch

---

## Full Deployment Pipeline

For a complete setup from scratch:

```bash
python -m tools deploy full \
    --host 192.168.1.50 \
    --firmware fab4.bin \
    --services shairport-sync,snapclient \
    --audio-path internal-dac
```

### What the Pipeline Does

```
Stage 1: PREFLIGHT
  Check SSH connectivity
  Read current firmware version
  Detect active partition (A or B)
  Check available memory

Stage 2: FIRMWARE
  Upload fab4.bin to device via SCP
  Verify checksum on device
  Flash to inactive partition
  Switch boot partition flag
  Reboot device
  Wait for device to come back online
  Verify new firmware version

Stage 3: PROVISION
  Mount tmpfs (protect NAND flash)
  Configure log rotation
  Set hostname and timezone
  Optimize NAND write settings

Stage 4: AUDIO
  Generate ALSA configuration
  Deploy to /etc/asound.conf
  Restart audio subsystem

Stage 5: SERVICES
  Check memory budget
  Resolve dependencies
  Install and configure services
  Start services

Stage 6: VERIFY
  SSH connectivity check
  Memory usage check
  tmpfs mount verification
  Running services check
  Audio device check
  Network connectivity check
```

### Skip Steps

If you only need part of the pipeline:

```bash
# Just install services (firmware already flashed)
python -m tools deploy full --host 192.168.1.50 \
    --services shairport-sync \
    --skip-firmware --skip-provision

# Just provision (services already installed)
python -m tools deploy full --host 192.168.1.50 \
    --skip-firmware --skip-services
```

### Dry Run

Preview what would happen without making changes:

```bash
python -m tools deploy full \
    --host 192.168.1.50 \
    --firmware fab4.bin \
    --services shairport-sync \
    --dry-run
```

---

## Health Monitoring

After deployment, verify everything is working:

```bash
python -m tools deploy health --host 192.168.1.50
```

### Health Checks

| Check | What It Verifies | Fail Threshold |
|-------|-----------------|----------------|
| **Connectivity** | SSH connection + latency | Unreachable |
| **Firmware** | Firmware version readable | Missing version |
| **Memory** | Free RAM | <10 MB fail, <20 MB warn |
| **Disk** | NAND/tmpfs usage | >95% used |
| **tmpfs** | /var/log, /tmp, /var/run mounted | Not mounted |
| **Services** | Expected processes running | Missing processes |
| **Audio** | ALSA devices visible | No audio device |
| **Network** | Interface UP, IP assigned | No network |
| **NTP** | Time synchronized | Not synced |
| **Flash** | NAND wear estimation | High wear rate |

### JSON Output for Scripting

```bash
python -m tools deploy health --host 192.168.1.50 --json
```

Returns machine-readable JSON for monitoring integration.

---

## Firmware Updates

### Check for Updates

New firmware releases are published on
[GitHub Releases](https://github.com/fdittgen-png/squeezebox/releases).

### Update Process

```bash
# Download new firmware, then:
python -m tools deploy full \
    --host 192.168.1.50 \
    --firmware fab4-v1.2.0.bin \
    --skip-provision --skip-services
```

The update flashes the inactive partition, so your current firmware remains
as a fallback. If the new firmware has issues, rollback:

```bash
python -m tools deploy rollback --host 192.168.1.50 --confirm
```

### Building from Source

```bash
# Build the firmware in Docker
./build/build.sh setup    # One-time: clone sources + build Docker image
./build/build.sh build    # Build firmware (takes ~30-60 minutes)
./build/build.sh verify   # Verify toolchain

# Output: output/squeezeos-image-fab4.bin
```

See [BUILD.md](BUILD.md) for detailed build instructions.

---

## Troubleshooting

### Cannot SSH into the device

**Default credentials:** `root` with password `1234` (stock firmware).
After provisioning with custom firmware, set the password via environment
variable:

```bash
export SQUEEZEBOX_SSH_PASSWORD=yourpassword
python -m tools deploy health --host 192.168.1.50
```

**Device not responding:** Try pinging the IP. If unreachable, connect via
ethernet (more reliable than WiFi for initial setup).

### Device stuck after firmware flash

Hold the **REW button** while powering on to boot from the previous
partition. This is a hardware-level failsafe that always works.

### Audio not working

1. Check ALSA devices: `ssh root@<ip> aplay -l`
2. Regenerate config: `python -m tools alsa generate`
3. Test audio: `ssh root@<ip> aplay -D default /usr/share/sounds/test.wav`
4. Check the audio output cable connections

### Service won't start

```bash
# Check service status
ssh root@192.168.1.50 /etc/init.d/shairport-sync status

# Check logs (if tmpfs is mounted, logs are in RAM)
ssh root@192.168.1.50 cat /var/log/messages | tail -50

# Restart the service
ssh root@192.168.1.50 /etc/init.d/shairport-sync restart
```

### Out of memory

The 128 MB RAM is a hard limit. If services crash or the device is sluggish:

```bash
# Check memory usage
python -m tools deploy health --host 192.168.1.50

# Remove unnecessary services
python -m tools deploy services \
    --host 192.168.1.50 \
    --services gmrender \
    --remove
```

### Device not found on network

1. Try connecting via ethernet instead of WiFi
2. Check your router's DHCP lease table
3. Use LMS to find connected players
4. If all else fails, use RedBoot recovery (see [Advanced Topics](#redboot-recovery))

### Flash wear / NAND warnings

Run the flash audit to check NAND health:

```bash
python -m tools flash audit
```

If tmpfs is not mounted, provision the device:

```bash
python -m tools deploy provision --host 192.168.1.50
```

---

## Advanced Topics

### RedBoot Recovery

If the device won't boot from either partition, use the RedBoot bootloader:

1. Connect a computer to the same network
2. Power off the Squeezebox Touch
3. Hold the **reset button** (pinhole on back) while powering on
4. The screen shows "Rescue mode" or stays blank
5. Connect via telnet:

```bash
telnet 192.168.1.50 9000
```

6. Flash firmware via TFTP:

```
RedBoot> ubi attach /dev/mtd/3
RedBoot> ubi load kernel <your-computer-ip> zImage
RedBoot> ubi load rootfs <your-computer-ip> rootfs.ubi
RedBoot> exec
```

You need a TFTP server running on your computer with `zImage` and
`rootfs.ubi` in its root directory.

### UART Serial Console

For low-level debugging, the Squeezebox Touch has a UART header inside:

| Pin | Signal | Note |
|-----|--------|------|
| 1 | GND | Ground |
| 2 | TXD | Device transmit |
| 3 | RXD | Device receive |
| 4 | VCC | **Do NOT connect** |

- Use a **3.3V** USB-to-UART adapter (5V will damage the device)
- Settings: 115200 baud, 8N1
- Requires opening the device enclosure

### Cross-Compiling Custom Software

Build custom binaries for the Squeezebox Touch:

```bash
# Start the build environment
docker run -it squeezeos-build /bin/bash

# Set up the toolchain
source /build/oe-init-build-env

# Compile
arm-squeezeos-linux-gnueabi-gcc -march=armv6 -o myapp myapp.c

# Deploy to device
scp myapp root@192.168.1.50:/usr/local/bin/
```

### SD Card Boot Scripts

For development, use SD card boot scripts to overlay changes without
flashing:

```bash
# Create a boot script that runs on every boot
python -m tools sd_card_manager generate_boot_script
```

Place the script as `squeezeos-boot.sh` on a FAT32 SD card. The device
executes it on every boot, allowing you to start custom services or mount
NFS shares for development.

### Flash Wear Management

Monitor and protect your NAND flash:

```bash
# Audit current flash write patterns
python -m tools flash audit

# The audit shows which paths write to flash frequently
# and recommends tmpfs offloading
```

**High-risk paths** (should be tmpfs):
- `/var/log` — syslog writes every minute
- `/tmp` — temporary files write every second
- `/var/run` — PID files update every minute

**Safe paths** (can stay on flash):
- `/etc/squeezecenter/prefs` — written only at boot
- `/var/lib/squeezecenter/prefs` — written only at boot

### Environment Variables

| Variable | Purpose | Default |
|----------|---------|---------|
| `SQUEEZEBOX_SSH_PASSWORD` | SSH password for device connections | Empty |
| `BLUOS_AUTH_DISABLED` | Disable BluOS HTTP auth (dev only) | Auth enabled |
| `NVD_API_KEY` | NVD API key for security auditing | Anonymous |

Set these in your shell profile:

```bash
export SQUEEZEBOX_SSH_PASSWORD=1234
```

---

## CLI Reference

All commands: `python -m tools <command> [options]`

All commands support `--json` for machine-readable output.

### Deploy Commands

```
deploy provision   --host IP [--hostname NAME] [--timezone TZ]
                   [--no-tmpfs] [--no-logrotate] [--swap] [--dry-run]

deploy services    --host IP --services LIST [--remove] [--dry-run]

deploy full        --host IP [--firmware FILE] [--services LIST]
                   [--audio-path internal-dac|spdif|usb-dac]
                   [--skip-firmware] [--skip-provision] [--skip-services]
                   [--dry-run]

deploy health      --host IP

deploy rollback    --host IP --confirm
```

### Firmware Commands

```
firmware pack      --manifest FILE --output FILE
firmware verify    FILE
firmware extract   FILE --output DIR
```

### Audio & Streaming

```
alsa generate      [--dmix] [--passthrough]
streaming matrix
lms status         --player MAC [--host LMS_HOST] [--port 9090]
```

### Build & Toolchain

```
build info
build dockerfile
toolchain info
toolchain env-script
```

### System

```
services list
services check-memory
security audit
flash audit
hardware info
analyze [--repo REPO]
dispatch [--repo REPO] [--max-parallel N]
```

### Common Options

| Option | Description |
|--------|-------------|
| `--host IP` | Device IP address (deploy commands) |
| `--port N` | SSH port (default: 22) |
| `--user NAME` | SSH username (default: root) |
| `--password PW` | SSH password |
| `--json` | Machine-readable JSON output |
| `--dry-run` | Preview changes without applying |

---

## Getting Help

- **GitHub Issues**: [github.com/fdittgen-png/squeezebox/issues](https://github.com/fdittgen-png/squeezebox/issues)
- **Documentation**: See the `docs/` directory for technical details
- **CLI Help**: `python -m tools --help`
