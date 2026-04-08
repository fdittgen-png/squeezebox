# CLI Reference

The `python -m tools` CLI provides subcommands for firmware operations, build management, service control, hardware testing, and more.

```bash
python -m tools --help
python -m tools --version
```

All subcommands support `--json` for machine-readable output.

## Analysis

### analyze

Analyze a GitHub repository for issues and parallelizable work streams.

```bash
python -m tools analyze [--repo REPO] [--json]
```

| Option | Default | Description |
|--------|---------|-------------|
| `--repo` | `fdittgen-png/squeezebox` | GitHub repository to analyze |
| `--json` | | Output JSON format |

Example:

```bash
python -m tools analyze --repo fdittgen-png/squeezebox
```

### dispatch

Generate a parallel subagent work plan from repository issues.

```bash
python -m tools dispatch [--repo REPO] [--max-parallel N] [--json]
```

| Option | Default | Description |
|--------|---------|-------------|
| `--repo` | `fdittgen-png/squeezebox` | GitHub repository |
| `--max-parallel` | `5` | Maximum parallel agents |
| `--json` | | Output JSON format |

Example:

```bash
python -m tools dispatch --max-parallel 3
```

## Firmware

### firmware pack

Package firmware from a manifest file.

```bash
python -m tools firmware pack --manifest FILE --output FILE [--json]
```

| Option | Required | Description |
|--------|----------|-------------|
| `--manifest` | Yes | Path to manifest JSON file |
| `--output` | Yes | Output firmware file path |
| `--json` | | Output JSON format |

Example:

```bash
python -m tools firmware pack --manifest manifest.json --output firmware.bin
```

### firmware verify

Verify a firmware binary for integrity and correctness.

```bash
python -m tools firmware verify FILE [--json]
```

| Argument | Description |
|----------|-------------|
| `FILE` | Firmware file to verify |

Returns exit code 0 if valid, 1 if invalid.

Example:

```bash
python -m tools firmware verify firmware.bin
# Output: VALID
```

### firmware extract

Extract components from a firmware binary.

```bash
python -m tools firmware extract FILE --output DIR [--json]
```

| Argument/Option | Required | Description |
|-----------------|----------|-------------|
| `FILE` | Yes | Firmware file to extract |
| `--output` | Yes | Output directory for extracted components |

Example:

```bash
python -m tools firmware extract firmware.bin --output ./extracted/
```

## Build

### build info

Show build instructions for the SqueezeOS build environment.

```bash
python -m tools build info [--json]
```

Example:

```bash
python -m tools build info
```

### build dockerfile

Generate and print the Dockerfile for the build environment.

```bash
python -m tools build dockerfile [--json]
```

Example:

```bash
python -m tools build dockerfile > Dockerfile.generated
```

## Toolchain

### toolchain info

Show cross-compilation toolchain information.

```bash
python -m tools toolchain info [--json]
```

Example:

```bash
python -m tools toolchain info
```

### toolchain env-script

Print the environment setup script for the cross-compilation toolchain.

```bash
python -m tools toolchain env-script [--json]
```

Example:

```bash
# Source the generated script
eval "$(python -m tools toolchain env-script)"
```

## Services

### services list

List all managed services and their status.

```bash
python -m tools services list [--json]
```

Example:

```bash
python -m tools services list
```

### services check-memory

Check whether the configured services fit within the device memory budget.

```bash
python -m tools services check-memory [--json]
```

Example:

```bash
python -m tools services check-memory
# Output:
# Memory budget: OK
#   shairport-sync: 12 MB
#   squeezelite: 20 MB
#   ...
#   Headroom: 32 MB
```

## Audio

### alsa generate

Generate an ALSA `.asoundrc` configuration file.

```bash
python -m tools alsa generate [--dmix] [--passthrough] [--json]
```

| Option | Description |
|--------|-------------|
| `--dmix` | Enable dmix software mixer |
| `--passthrough` | Enable passthrough mode |
| `--json` | Output JSON format |

Example:

```bash
python -m tools alsa generate --dmix > .asoundrc
```

## Security

### security audit

Run a security audit covering known CVEs and system components.

```bash
python -m tools security audit [--json]
```

Example:

```bash
python -m tools security audit
```

## Flash

### flash audit

Run a flash wear audit to estimate NAND lifetime and write patterns.

```bash
python -m tools flash audit [--json]
```

Example:

```bash
python -m tools flash audit
```

## Streaming

### streaming matrix

Show the streaming service compatibility matrix for the Squeezebox Touch.

```bash
python -m tools streaming matrix [--json]
```

Example:

```bash
python -m tools streaming matrix
```

## Hardware

### hardware info

Show hardware test definitions for the Squeezebox Touch.

```bash
python -m tools hardware info [--json]
```

Example:

```bash
python -m tools hardware info
# Output:
# cpu            CPU frequency check            cmd=cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq
# memory         Memory info                    cmd=cat /proc/meminfo
# ...
```

## LMS

### lms status

Query player status from a Lyrion Music Server (LMS) instance.

```bash
python -m tools lms status --player MAC [--host HOST] [--port PORT] [--json]
```

| Option | Default | Description |
|--------|---------|-------------|
| `--player` | (required) | Player MAC address |
| `--host` | `localhost` | LMS hostname |
| `--port` | `9090` | LMS CLI port |
| `--json` | | Output JSON format |

Example:

```bash
python -m tools lms status --player 00:04:20:ab:cd:ef --host 192.168.1.100
```
