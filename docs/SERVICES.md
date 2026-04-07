# Service Configuration Guide

This document covers configuring the streaming and audio services included in the custom firmware.

## Service Overview

| Service | Protocol | Purpose |
|---------|----------|---------|
| shairport-sync | AirPlay | Receive audio from Apple devices and iTunes |
| BluOS facade | BluOS API | Appear as BluOS device for BluOS controller app |
| Snapcast client | Snapcast | Multi-room audio via Music Assistant |
| gmrender-resurrect | UPnP/DLNA | Receive audio from DLNA controllers |
| LMS client | Slim Protocol | Native Squeezebox server connection |

## AirPlay (shairport-sync)

### Overview

shairport-sync turns the Squeezebox Touch into an AirPlay receiver, enabling streaming from iPhones, iPads, Macs, and iTunes/Apple Music.

### Configuration

The configuration file is located at `/etc/shairport-sync.conf`:

```ini
general = {
  name = "Squeezebox Touch";
  interpolation_threshold = 0.075;
  output_backend = "alsa";
};

alsa = {
  output_device = "default";
  mixer_control_name = "DAC";
};

metadata = {
  enabled = "yes";
  include_cover_art = "yes";
};
```

### Key Settings

| Setting | Description | Default |
|---------|-------------|---------|
| `name` | AirPlay device name shown on Apple devices | `Squeezebox Touch` |
| `output_device` | ALSA output device | `default` |
| `interpolation_threshold` | Sync tolerance in seconds | `0.075` |

### Managing the Service

```bash
# Start
/etc/init.d/shairport-sync start

# Stop
/etc/init.d/shairport-sync stop

# Check status
pidof shairport-sync
```

## BluOS Facade

### Overview

The BluOS facade makes the Squeezebox Touch appear as a BluOS-compatible device, allowing control via the BluOS Controller app on iOS and Android.

### Setup

1. The facade service runs as a Python process exposing the BluOS Custom Integration API on port 11000.
2. Ensure the service is running:
   ```bash
   /etc/init.d/bluos-facade start
   ```

### BluOS App Pairing

1. Open the BluOS Controller app on your phone or tablet.
2. The app should auto-discover the Squeezebox Touch via mDNS/Zeroconf.
3. If not found automatically, manually add the device by IP address.
4. The device will appear with the configured name and support basic transport controls (play, pause, stop, skip, volume).

### Configuration

Edit `/etc/bluos-facade.conf`:

```ini
[device]
name = Squeezebox Touch
model = Squeezebox Touch Custom
```

## Snapcast Client

### Overview

Snapcast provides synchronized multi-room audio. The Squeezebox Touch runs as a Snapcast client, receiving audio from a Snapcast server (often paired with Music Assistant).

### Configuration

Edit `/etc/snapclient.conf`:

```ini
# Snapcast server address
SERVER_HOST=<snapserver-ip>

# Snapcast server port
SERVER_PORT=1704

# Client name
CLIENT_NAME=Squeezebox Touch

# ALSA output device
OUTPUT_DEVICE=default
```

### Managing the Service

```bash
# Start
/etc/init.d/snapclient start

# Stop
/etc/init.d/snapclient stop
```

### Notes

- The Snapcast server must be running and reachable on your network.
- Audio is synchronized across all Snapcast clients, enabling multi-room playback.
- The ARM1136 CPU can handle standard Snapcast streams (PCM, FLAC) but may struggle with high-rate resampling.

## UPnP/DLNA Renderer (gmrender-resurrect)

### Overview

gmrender-resurrect makes the Squeezebox Touch available as a UPnP/DLNA Media Renderer, enabling playback from DLNA controllers like BubbleUPnP, foobar2000, or Windows Media Player.

### Configuration

Edit `/etc/gmrender.conf`:

```ini
# Device name shown to DLNA controllers
DEVICE_NAME="Squeezebox Touch"

# Network interface
INTERFACE=eth0

# ALSA output
OUTPUT_DEVICE=default
```

### Managing the Service

```bash
# Start
/etc/init.d/gmrender start

# Stop
/etc/init.d/gmrender stop
```

## LMS Plugin Configuration

The Squeezebox Touch connects natively to Logitech Media Server (LMS). Streaming services are handled server-side via LMS plugins.

### Setting Up LMS Plugins

On your LMS server web interface (typically `http://<lms-ip>:9000`):

1. Navigate to **Settings > Plugins**.
2. Install the desired plugins from the plugin repository.

### Available Streaming Plugins

| Plugin | Service | Notes |
|--------|---------|-------|
| **Spotty** | Spotify | Requires Spotify Premium account. Uses librespot for playback. |
| **Tidal Connect** | Tidal | Requires Tidal subscription. HiFi/MQA limited by Touch DAC. |
| **Qobuz** | Qobuz | High-resolution streaming. Touch DAC supports up to 96kHz. |
| **Deezer** | Deezer | Requires Deezer Premium or higher. |
| **YouTube** | YouTube Music | Community plugin, search and playback. |

### Plugin Configuration Tips

- **Spotty:** After installation, authenticate via the LMS web UI. The plugin runs a local Spotify Connect endpoint.
- **Tidal:** Enter credentials in the plugin settings. Prefer FLAC over MQA for the Touch hardware.
- **Qobuz:** Configure preferred streaming quality. 16-bit/44.1kHz or 24-bit/96kHz are recommended for the Touch DAC.

## Enabling/Disabling Services via Touch UI

Services can be toggled from the Squeezebox Touch screen:

1. Navigate to **Settings > Advanced > Custom Services** (if the custom UI applet is installed).
2. Toggle individual services on or off.
3. Changes take effect immediately.

Alternatively, manage services via SSH:

```bash
# Enable a service at boot
update-rc.d shairport-sync defaults

# Disable a service at boot
update-rc.d -f shairport-sync remove

# Check which services are enabled
ls /etc/rc3.d/
```

## Resource Considerations

The Squeezebox Touch has limited resources (533 MHz ARM, 128 MB RAM). Running all services simultaneously is not recommended.

| Configuration | RAM Usage (approx.) |
|---------------|---------------------|
| LMS client only | ~40 MB |
| LMS + AirPlay | ~55 MB |
| LMS + AirPlay + Snapcast | ~70 MB |
| All services | ~90 MB+ |

Monitor resource usage:

```bash
free -m
top -b -n 1
```

> **Tip:** Disable services you are not actively using to maintain responsive UI performance.
