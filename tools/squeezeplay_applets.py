"""SqueezePlay Lua applet manager for Squeezebox Touch.

Manages configuration, generation, and validation of SqueezePlay Lua applets
for the 480x272 touchscreen. Covers streaming browser, service settings,
and enhanced now-playing applets.

References:
- Issues #4, #29, #34
- SqueezePlay SDK / Lua applet framework
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional


# ---------------------------------------------------------------------------
# Applet type enum
# ---------------------------------------------------------------------------

class AppletType(Enum):
    """Types of SqueezePlay applets."""
    BROWSER = "browser"
    SETTINGS = "settings"
    NOW_PLAYING = "now_playing"
    MENU = "menu"


# ---------------------------------------------------------------------------
# Applet configuration
# ---------------------------------------------------------------------------

@dataclass
class AppletConfig:
    """Configuration for a SqueezePlay Lua applet."""
    name: str
    applet_type: AppletType
    lua_file: str
    menu_position: int
    icon: str
    requires_service: Optional[str] = None


# ---------------------------------------------------------------------------
# Screen layout
# ---------------------------------------------------------------------------

@dataclass
class ScreenLayout:
    """Layout parameters for the Squeezebox Touch 480x272 screen."""
    width: int = 480
    height: int = 272
    title_height: int = 32
    list_item_height: int = 40
    artwork_size: int = 200
    font_size: int = 14


DEFAULT_LAYOUT = ScreenLayout()


# ---------------------------------------------------------------------------
# Applet registry
# ---------------------------------------------------------------------------

APPLETS: Dict[str, AppletConfig] = {
    "streaming-browser": AppletConfig(
        name="Streaming Browser",
        applet_type=AppletType.BROWSER,
        lua_file="StreamingBrowserApplet.lua",
        menu_position=10,
        icon="icon_streaming.png",
    ),
    "service-settings": AppletConfig(
        name="Service Settings",
        applet_type=AppletType.SETTINGS,
        lua_file="ServiceSettingsApplet.lua",
        menu_position=80,
        icon="icon_settings.png",
    ),
    "now-playing-enhanced": AppletConfig(
        name="Now Playing Enhanced",
        applet_type=AppletType.NOW_PLAYING,
        lua_file="NowPlayingEnhancedApplet.lua",
        menu_position=5,
        icon="icon_nowplaying.png",
    ),
}


# ---------------------------------------------------------------------------
# Lua code generation
# ---------------------------------------------------------------------------

def generate_lua_applet(config: AppletConfig, layout: ScreenLayout) -> str:
    """Generate a Lua code template for a SqueezePlay applet.

    Args:
        config: Applet configuration.
        layout: Screen layout parameters.

    Returns:
        Lua source code string for the applet.
    """
    class_name = config.lua_file.replace(".lua", "")
    lines = [
        f'-- {config.name} applet for SqueezePlay',
        f'-- Auto-generated for {layout.width}x{layout.height} touchscreen',
        '',
        'local oo = require("loop.simple")',
        'local Applet = require("jive.Applet")',
        'local Window = require("jive.ui.Window")',
        'local SimpleMenu = require("jive.ui.SimpleMenu")',
        'local Label = require("jive.ui.Label")',
        'local Icon = require("jive.ui.Icon")',
        'local Surface = require("jive.ui.Surface")',
        '',
        f'module(..., Framework.{config.applet_type.value}Applet)',
        f'oo.class(_M, Applet)',
        '',
        f'local SCREEN_WIDTH = {layout.width}',
        f'local SCREEN_HEIGHT = {layout.height}',
        f'local TITLE_HEIGHT = {layout.title_height}',
        f'local LIST_ITEM_HEIGHT = {layout.list_item_height}',
        f'local ARTWORK_SIZE = {layout.artwork_size}',
        f'local FONT_SIZE = {layout.font_size}',
        '',
        f'function {class_name}:init()',
        f'    self.window = Window("window", "{config.name}")',
        f'    self.window:setAllowScreensaver(false)',
        f'    return self',
        'end',
        '',
        f'function {class_name}:show()',
        f'    self.window:show()',
        'end',
        '',
    ]
    return "\n".join(lines)


def generate_settings_applet(services: List[str]) -> str:
    """Generate Lua code for a settings menu with toggle switches.

    Args:
        services: List of service names to include as toggleable items.

    Returns:
        Lua source code for the settings applet.
    """
    lines = [
        '-- Service Settings Applet',
        '-- Toggle switches for custom services on Squeezebox Touch',
        '',
        'local oo = require("loop.simple")',
        'local Applet = require("jive.Applet")',
        'local Window = require("jive.ui.Window")',
        'local SimpleMenu = require("jive.ui.SimpleMenu")',
        'local Checkbox = require("jive.ui.Checkbox")',
        'local Label = require("jive.ui.Label")',
        '',
        'module(..., Framework.settingsApplet)',
        'oo.class(_M, Applet)',
        '',
        'function ServiceSettingsApplet:init()',
        '    self.window = Window("window", "Service Settings")',
        '    local menu = SimpleMenu("menu")',
        '',
    ]

    for service in services:
        safe_name = service.replace("-", "_")
        lines.extend([
            f'    menu:addItem({{',
            f'        text = "{service}",',
            f'        style = "item_choice",',
            f'        check = Checkbox("checkbox",',
            f'            function(_, checked)',
            f'                self:_toggleService("{safe_name}", checked)',
            f'            end,',
            f'            self:getSettings()["{safe_name}_enabled"] or false',
            f'        ),',
            f'    }})',
            '',
        ])

    lines.extend([
        '    self.window:addWidget(menu)',
        '    return self',
        'end',
        '',
        'function ServiceSettingsApplet:_toggleService(name, enabled)',
        '    self:getSettings()[name .. "_enabled"] = enabled',
        '    self:storeSettings()',
        '    log:info("Service " .. name .. " set to " .. tostring(enabled))',
        'end',
        '',
    ])
    return "\n".join(lines)


def generate_browser_applet(services: List[str]) -> str:
    """Generate Lua code for a streaming service browser applet.

    Args:
        services: List of streaming service names to browse.

    Returns:
        Lua source code for the browser applet.
    """
    lines = [
        '-- Streaming Service Browser Applet',
        '-- Browse LMS streaming plugins on 480x272 touchscreen',
        '',
        'local oo = require("loop.simple")',
        'local Applet = require("jive.Applet")',
        'local Window = require("jive.ui.Window")',
        'local SimpleMenu = require("jive.ui.SimpleMenu")',
        'local Label = require("jive.ui.Label")',
        'local Icon = require("jive.ui.Icon")',
        '',
        'module(..., Framework.browserApplet)',
        'oo.class(_M, Applet)',
        '',
        'function StreamingBrowserApplet:init()',
        '    self.window = Window("window", "Streaming Services")',
        '    local menu = SimpleMenu("menu")',
        '',
    ]

    for service in services:
        lines.extend([
            f'    menu:addItem({{',
            f'        text = "{service}",',
            f'        sound = "WINDOWSHOW",',
            f'        callback = function()',
            f'            self:_browseService("{service}")',
            f'        end,',
            f'        icon = Icon("icon_{service.lower()}.png"),',
            f'    }})',
            '',
        ])

    lines.extend([
        '    self.window:addWidget(menu)',
        '    return self',
        'end',
        '',
        'function StreamingBrowserApplet:_browseService(name)',
        '    local server = self:getServer()',
        '    if not server then',
        '        log:warn("No server connected")',
        '        return',
        '    end',
        '    server:userRequest(',
        '        function(chunk, err)',
        '            if err then',
        '                log:warn("Browse error: " .. tostring(err))',
        '                return',
        '            end',
        '            self:_showResults(chunk.data)',
        '        end,',
        '        self:getPlayer():getId(),',
        '        { name .. "items", 0, 100 }',
        '    )',
        'end',
        '',
        'function StreamingBrowserApplet:_showResults(data)',
        '    local window = Window("window", "Results")',
        '    local menu = SimpleMenu("menu")',
        '    if data and data.item_loop then',
        '        for _, item in ipairs(data.item_loop) do',
        '            menu:addItem({',
        '                text = item.text or "Unknown",',
        '                icon = item.icon and Icon(item.icon) or nil,',
        '            })',
        '        end',
        '    end',
        '    window:addWidget(menu)',
        '    window:show()',
        'end',
        '',
    ])
    return "\n".join(lines)


def generate_applet_metadata(config: AppletConfig) -> str:
    """Generate applet.lua metadata file content.

    Args:
        config: Applet configuration.

    Returns:
        Lua source code for the applet metadata file.
    """
    class_name = config.lua_file.replace(".lua", "")
    lines = [
        f'-- Metadata for {config.name}',
        '',
        'return {{',
        f'    name = "{config.name}",',
        f'    version = "1.0.0",',
        f'    target_min_version = "7.8.0",',
        f'    target_max_version = "8.99.99",',
        f'    applet_type = "{config.applet_type.value}",',
        f'    lua_file = "{config.lua_file}",',
        f'    icon = "{config.icon}",',
        f'    menu_position = {config.menu_position},',
    ]
    if config.requires_service:
        lines.append(f'    requires_service = "{config.requires_service}",')
    lines.extend([
        '}}',
    ])
    return "\n".join(lines)


def validate_applet_config(config: AppletConfig) -> List[str]:
    """Validate an applet configuration for correctness.

    Args:
        config: Applet configuration to validate.

    Returns:
        List of issue strings (empty if valid).
    """
    issues: List[str] = []

    if not config.name:
        issues.append("Applet name is empty")

    if not config.lua_file:
        issues.append("Lua file path is empty")
    elif not config.lua_file.endswith(".lua"):
        issues.append("Lua file must have .lua extension")

    if not config.icon:
        issues.append("Icon path is empty")

    if config.menu_position < 0:
        issues.append("Menu position must be non-negative")

    if config.menu_position > 100:
        issues.append("Menu position should be 0-100")

    if config.applet_type not in AppletType:
        issues.append(f"Invalid applet type: {config.applet_type}")

    return issues


def format_applet_list(applets: Dict[str, AppletConfig]) -> str:
    """Format a human-readable list of available applets.

    Args:
        applets: Dict mapping applet ID to configuration.

    Returns:
        Formatted multi-line string.
    """
    lines = [
        f"{'ID':<25} {'Name':<25} {'Type':<15} {'Lua File':<30} {'Position':<10}",
        "-" * 105,
    ]

    for applet_id, config in applets.items():
        lines.append(
            f"{applet_id:<25} {config.name:<25} "
            f"{config.applet_type.value:<15} {config.lua_file:<30} "
            f"{config.menu_position:<10}"
        )

    return "\n".join(lines)
