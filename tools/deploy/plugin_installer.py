"""LMS streaming plugin installer for Squeezebox Touch.

Manages discovery, installation, and configuration of streaming service
plugins on Lyrion Media Server (LMS). Plugins are installed on the LMS
server, but this tool helps configure the Squeezebox Touch device to
work with them.

References:
- https://lyrion.org/plugins/directory/
- LMS CLI protocol on port 9090
"""

from __future__ import annotations

import socket
import urllib.parse
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

@dataclass
class StreamingPlugin:
    """Metadata for an LMS streaming service plugin."""
    name: str               # e.g. "Spotty"
    service: str            # e.g. "Spotify"
    repo_url: str           # Plugin repository URL
    min_lms_version: str    # Minimum LMS version required
    requires_account: bool  # Needs paid subscription
    audio_format: str       # e.g. "OGG 320kbps"
    setup_instructions: str # How to configure after install


# ---------------------------------------------------------------------------
# Plugin registry
# ---------------------------------------------------------------------------

PLUGIN_REGISTRY: Dict[str, StreamingPlugin] = {
    "Spotty": StreamingPlugin(
        name="Spotty",
        service="Spotify",
        repo_url="https://github.com/michaelherger/Spotty",
        min_lms_version="7.9.0",
        requires_account=True,
        audio_format="OGG 320kbps",
        setup_instructions=(
            "1. Install Spotty from LMS Settings > Plugins.\n"
            "2. Restart LMS after installation.\n"
            "3. Go to Settings > Advanced > Spotty.\n"
            "4. Enter your Spotify Premium credentials.\n"
            "5. Enable Spotify Connect if desired."
        ),
    ),
    "TIDAL": StreamingPlugin(
        name="TIDAL",
        service="TIDAL",
        repo_url="https://github.com/michaelherger/lms-plugin-tidal",
        min_lms_version="7.9.0",
        requires_account=True,
        audio_format="FLAC/MQA",
        setup_instructions=(
            "1. Install TIDAL plugin from LMS Settings > Plugins.\n"
            "2. Restart LMS after installation.\n"
            "3. Go to Settings > Advanced > TIDAL.\n"
            "4. Log in with your TIDAL account.\n"
            "5. Select preferred audio quality."
        ),
    ),
    "Qobuz": StreamingPlugin(
        name="Qobuz",
        service="Qobuz",
        repo_url="https://github.com/pierreprinetti/lms-plugin-qobuz",
        min_lms_version="7.9.0",
        requires_account=True,
        audio_format="FLAC Hi-Res",
        setup_instructions=(
            "1. Install Qobuz plugin from LMS Settings > Plugins.\n"
            "2. Restart LMS after installation.\n"
            "3. Go to Settings > Advanced > Qobuz.\n"
            "4. Enter your Qobuz credentials.\n"
            "5. Set quality to Hi-Res if your subscription supports it."
        ),
    ),
    "Deezer": StreamingPlugin(
        name="Deezer",
        service="Deezer",
        repo_url="https://github.com/philippe44/lms-deezer",
        min_lms_version="8.0.0",
        requires_account=True,
        audio_format="FLAC CD Quality",
        setup_instructions=(
            "1. Install Deezer plugin from LMS Settings > Plugins.\n"
            "2. Restart LMS after installation.\n"
            "3. Go to Settings > Advanced > Deezer.\n"
            "4. Log in with your Deezer HiFi account.\n"
            "5. FLAC quality requires HiFi subscription tier."
        ),
    ),
    "YouTube": StreamingPlugin(
        name="YouTube",
        service="YouTube Music",
        repo_url="https://github.com/philippe44/lms-youtube",
        min_lms_version="7.9.0",
        requires_account=False,
        audio_format="AAC/OPUS variable",
        setup_instructions=(
            "1. Install YouTube plugin from LMS Settings > Plugins.\n"
            "2. Restart LMS after installation.\n"
            "3. Install yt-dlp helper on the LMS server.\n"
            "4. No account required for basic playback.\n"
            "5. Quality varies by source."
        ),
    ),
    "SoundCloud": StreamingPlugin(
        name="SoundCloud",
        service="SoundCloud",
        repo_url="https://github.com/danielvijge/lms-soundcloud",
        min_lms_version="7.9.0",
        requires_account=False,
        audio_format="MP3/AAC 128-256kbps",
        setup_instructions=(
            "1. Install SoundCloud plugin from LMS Settings > Plugins.\n"
            "2. Restart LMS after installation.\n"
            "3. No account required for free-tier content.\n"
            "4. SoundCloud Go+ provides higher quality streams.\n"
            "5. Browse via My Apps > SoundCloud on the player."
        ),
    ),
    "RadioParadise": StreamingPlugin(
        name="RadioParadise",
        service="Radio Paradise",
        repo_url="https://github.com/michaelherger/lms-radioparadise",
        min_lms_version="7.9.0",
        requires_account=False,
        audio_format="FLAC lossless",
        setup_instructions=(
            "1. Install Radio Paradise plugin from LMS Settings > Plugins.\n"
            "2. Restart LMS after installation.\n"
            "3. No account needed -- free to use.\n"
            "4. Supports lossless FLAC streaming.\n"
            "5. Browse via My Apps > Radio Paradise on the player."
        ),
    ),
    "BBC Sounds": StreamingPlugin(
        name="BBC Sounds",
        service="BBC Sounds",
        repo_url="https://github.com/expectingtofly/LMS_BBC_Sounds_Plugin",
        min_lms_version="7.9.0",
        requires_account=False,
        audio_format="AAC 320kbps",
        setup_instructions=(
            "1. Install BBC Sounds plugin from LMS Settings > Plugins.\n"
            "2. Restart LMS after installation.\n"
            "3. No account required for live radio.\n"
            "4. BBC account needed for on-demand content.\n"
            "5. Browse via My Apps > BBC Sounds on the player."
        ),
    ),
}


# ---------------------------------------------------------------------------
# PluginInstaller class
# ---------------------------------------------------------------------------

class PluginInstaller:
    """Manages LMS streaming plugin installation and configuration."""

    def __init__(self, lms_host: str, lms_port: int = 9000) -> None:
        """Initialize installer with LMS connection details.

        Args:
            lms_host: Hostname or IP of the LMS server.
            lms_port: HTTP port of LMS (default 9000).
        """
        self.lms_host = lms_host
        self.lms_port = lms_port
        self.cli_port = 9090

    def list_available_plugins(self) -> List[StreamingPlugin]:
        """List all plugins in the registry.

        Returns:
            List of all known StreamingPlugin entries.
        """
        return list(PLUGIN_REGISTRY.values())

    def check_lms_connection(self) -> Tuple[bool, str]:
        """Verify LMS is reachable and get version.

        Connects to the LMS CLI port and issues a 'version ?' command.

        Returns:
            Tuple of (success, version_string_or_error).
        """
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(5.0)
            sock.connect((self.lms_host, self.cli_port))
            sock.sendall(b"version ?\n")

            data = b""
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                data += chunk
                if b"\n" in data:
                    break
            sock.close()

            raw = data.decode("utf-8").strip()
            # Response format: "version ? <version>"
            parts = raw.split()
            if len(parts) >= 3:
                version = urllib.parse.unquote(parts[-1])
                return True, version
            return True, raw

        except socket.timeout:
            return False, "Connection timed out"
        except OSError as exc:
            return False, f"Connection failed: {exc}"

    def get_installed_plugins(self) -> List[str]:
        """Query LMS for installed plugins via CLI.

        Sends 'plugins 0 100' to the CLI port and parses plugin names.

        Returns:
            List of installed plugin names.
        """
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(5.0)
            sock.connect((self.lms_host, self.cli_port))
            sock.sendall(b"plugins 0 100\n")

            data = b""
            while True:
                chunk = sock.recv(8192)
                if not chunk:
                    break
                data += chunk
                if b"\n" in data:
                    break
            sock.close()

            raw = data.decode("utf-8").strip()
            plugins: List[str] = []
            tokens = raw.split(" ")
            for token in tokens:
                decoded = urllib.parse.unquote(token)
                if decoded.startswith("name:"):
                    plugins.append(decoded[5:])
            return plugins

        except (socket.timeout, OSError):
            return []

    def install_plugin(self, name: str) -> Tuple[bool, str]:
        """Install a plugin via LMS CLI (port 9090).

        Enables the plugin and sets its repository URL on LMS.

        Args:
            name: Plugin name (must exist in PLUGIN_REGISTRY).

        Returns:
            Tuple of (success, message).
        """
        plugin = PLUGIN_REGISTRY.get(name)
        if plugin is None:
            return False, f"Unknown plugin: {name}"

        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(5.0)
            sock.connect((self.lms_host, self.cli_port))

            # Send install commands
            plugin_id = f"Plugins::{name}"
            enable_cmd = f"pref set plugin.{plugin_id}.enabled 1\n"
            sock.sendall(enable_cmd.encode("utf-8"))

            # Read response
            data = b""
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                data += chunk
                if b"\n" in data:
                    break

            url_cmd = (
                f"pref set plugin.{plugin_id}.url "
                f"{plugin.repo_url}\n"
            )
            sock.sendall(url_cmd.encode("utf-8"))

            data = b""
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                data += chunk
                if b"\n" in data:
                    break

            sock.close()
            return True, f"Plugin {name} installed. Restart LMS to activate."

        except socket.timeout:
            return False, "Connection timed out"
        except OSError as exc:
            return False, f"Installation failed: {exc}"

    def generate_setup_guide(self, plugins: List[str]) -> str:
        """Generate setup instructions for selected plugins.

        Args:
            plugins: List of plugin names to include in the guide.

        Returns:
            Formatted setup guide string.
        """
        lines: List[str] = []
        lines.append("=" * 60)
        lines.append("LMS Streaming Plugin Setup Guide")
        lines.append("=" * 60)

        for name in plugins:
            plugin = PLUGIN_REGISTRY.get(name)
            if plugin is None:
                lines.append(f"\n--- {name} ---")
                lines.append("Unknown plugin. Not in registry.")
                continue

            lines.append(f"\n--- {plugin.name} ({plugin.service}) ---")
            lines.append(f"Repository: {plugin.repo_url}")
            lines.append(f"Audio Format: {plugin.audio_format}")
            lines.append(f"Min LMS Version: {plugin.min_lms_version}")
            requires = "Yes" if plugin.requires_account else "No"
            lines.append(f"Requires Paid Account: {requires}")
            lines.append(f"\nSetup Steps:")
            lines.append(plugin.setup_instructions)

        lines.append("\n" + "=" * 60)
        return "\n".join(lines)

    def recommend_plugins(self) -> List[StreamingPlugin]:
        """Recommend plugins based on free/no-account-needed first.

        Returns plugins sorted so that free services come first,
        followed by paid services.

        Returns:
            Sorted list of StreamingPlugin recommendations.
        """
        all_plugins = list(PLUGIN_REGISTRY.values())
        free = [p for p in all_plugins if not p.requires_account]
        paid = [p for p in all_plugins if p.requires_account]
        return free + paid


# ---------------------------------------------------------------------------
# Formatting
# ---------------------------------------------------------------------------

def format_plugin_report(
    plugins: List[StreamingPlugin],
    installed: List[str],
) -> str:
    """Format available vs installed plugins as a human-readable report.

    Args:
        plugins: List of all available plugins.
        installed: List of installed plugin names.

    Returns:
        Formatted multi-line report string.
    """
    header = (
        f"{'Plugin':<16} {'Service':<16} {'Format':<22} "
        f"{'Account':<10} {'Status':<12}"
    )
    separator = "-" * len(header)
    lines = [header, separator]

    for plugin in plugins:
        account = "Required" if plugin.requires_account else "Free"
        status = "Installed" if plugin.name in installed else "Available"
        lines.append(
            f"{plugin.name:<16} {plugin.service:<16} "
            f"{plugin.audio_format:<22} {account:<10} {status:<12}"
        )

    installed_count = sum(1 for p in plugins if p.name in installed)
    lines.append(separator)
    lines.append(
        f"Total: {len(plugins)} plugins, "
        f"{installed_count} installed, "
        f"{len(plugins) - installed_count} available"
    )

    return "\n".join(lines)
