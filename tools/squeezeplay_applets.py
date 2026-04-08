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
        f'local {class_name} = oo.class({{}}, Applet)',
        '',
        f'local SCREEN_WIDTH = {layout.width}',
        f'local SCREEN_HEIGHT = {layout.height}',
        f'local TITLE_HEIGHT = {layout.title_height}',
        f'local LIST_ITEM_HEIGHT = {layout.list_item_height}',
        f'local ARTWORK_SIZE = {layout.artwork_size}',
        f'local FONT_SIZE = {layout.font_size}',
        '',
        f'function {class_name}:init()',
        f'    self.window = Window("text_list", "{config.name}")',
        f'    self.window:setAllowScreensaver(false)',
        f'    return self',
        'end',
        '',
        f'function {class_name}:show()',
        f'    self.window:show()',
        'end',
        '',
        f'return {class_name}',
        '',
    ]
    return "\n".join(lines)


def generate_settings_applet(services: List[str]) -> str:
    """Generate Lua code for a settings menu with checkbox toggle items.

    Produces a real SqueezePlay Applet.lua using the loop.simple OO
    model, SimpleMenu with checkbox items for each service.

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
        'local ServiceSettingsApplet = oo.class({}, Applet)',
        '',
        'function ServiceSettingsApplet:menu(menuItem)',
        '    local window = Window("text_list", self:string("APPLET_TITLE"))',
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
        '    window:addWidget(menu)',
        '    self:tieAndShowWindow(window)',
        '    return window',
        'end',
        '',
        'function ServiceSettingsApplet:_toggleService(name, enabled)',
        '    self:getSettings()[name .. "_enabled"] = enabled',
        '    self:storeSettings()',
        '    log:info("Service " .. name .. " set to " .. tostring(enabled))',
        'end',
        '',
        'return ServiceSettingsApplet',
        '',
    ])
    return "\n".join(lines)


def generate_browser_applet(services: List[str]) -> str:
    """Generate Lua code for a streaming service browser applet.

    Produces a real SqueezePlay Applet.lua using the loop.simple OO
    model, SimpleMenu with browse callbacks for each service.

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
        'local StreamingBrowserApplet = oo.class({}, Applet)',
        '',
        'function StreamingBrowserApplet:menu(menuItem)',
        '    local window = Window("text_list", self:string("APPLET_TITLE"))',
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
        '    window:addWidget(menu)',
        '    self:tieAndShowWindow(window)',
        '    return window',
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
        '    local window = Window("text_list", "Results")',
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
        '    self:tieAndShowWindow(window)',
        'end',
        '',
        'return StreamingBrowserApplet',
        '',
    ])
    return "\n".join(lines)


def generate_applet_metadata(config: AppletConfig) -> str:
    """Generate applet.lua metadata file content (legacy format).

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


def generate_applet_meta(config: AppletConfig) -> str:
    """Generate AppletMeta.lua for a SqueezePlay applet.

    Produces a proper SqueezePlay AppletMeta file using the loop.simple
    OO model with jiveVersion, defaultSettings, and registerApplet.

    Args:
        config: Applet configuration.

    Returns:
        Lua source code for the AppletMeta.lua file.
    """
    title_key = config.name.upper().replace(" ", "_")
    lines = [
        f'-- AppletMeta for {config.name}',
        '',
        'local oo = require("loop.simple")',
        'local AppletMeta = require("jive.AppletMeta")',
        '',
        'local meta = oo.class({}, AppletMeta)',
        '',
        'function meta:jiveVersion()',
        '    return 1, 1',
        'end',
        '',
        'function meta:defaultSettings()',
        '    return {}',
        'end',
        '',
        'function meta:registerApplet()',
        f'    jiveMain:addItem(self:menuItem("appletTitle", "settings", self:string("{title_key}")))',
        'end',
        '',
        'return meta',
        '',
    ]
    return "\n".join(lines)


def generate_now_playing_applet() -> str:
    """Generate Lua code for an enhanced now-playing applet with artwork.

    Returns:
        Lua source code for the NowPlayingEnhanced applet.
    """
    lines = [
        '-- Enhanced Now Playing Applet',
        '-- Displays album artwork and track information on 480x272 screen',
        '',
        'local oo = require("loop.simple")',
        'local Applet = require("jive.Applet")',
        'local Window = require("jive.ui.Window")',
        'local Icon = require("jive.ui.Icon")',
        'local Label = require("jive.ui.Label")',
        'local Group = require("jive.ui.Group")',
        'local Framework = require("jive.ui.Framework")',
        '',
        'local NowPlayingEnhanced = oo.class({}, Applet)',
        '',
        'function NowPlayingEnhanced:menu(menuItem)',
        '    local window = Window("text_list", self:string("APPLET_TITLE"))',
        '    local artwork = Icon("artwork")',
        '    local trackTitle = Label("text", "")',
        '    local artistName = Label("text", "")',
        '    local albumName = Label("text", "")',
        '',
        '    self.artwork = artwork',
        '    self.trackTitle = trackTitle',
        '    self.artistName = artistName',
        '    self.albumName = albumName',
        '',
        '    local infoGroup = Group("group", {',
        '        artwork = artwork,',
        '        track = trackTitle,',
        '        artist = artistName,',
        '        album = albumName,',
        '    })',
        '',
        '    window:addWidget(infoGroup)',
        '    self:tieAndShowWindow(window)',
        '    self:_subscribePlayerStatus()',
        '    return window',
        'end',
        '',
        'function NowPlayingEnhanced:_subscribePlayerStatus()',
        '    local player = self:getPlayer()',
        '    if not player then',
        '        return',
        '    end',
        '    player:subscribe(',
        '        "/slim/serverstatus",',
        '        function(chunk)',
        '            self:_updateNowPlaying(chunk.data)',
        '        end',
        '    )',
        'end',
        '',
        'function NowPlayingEnhanced:_updateNowPlaying(data)',
        '    if not data then return end',
        '    if data.current_title then',
        '        self.trackTitle:setValue(data.current_title)',
        '    end',
        '    if data.artist then',
        '        self.artistName:setValue(data.artist)',
        '    end',
        '    if data.album then',
        '        self.albumName:setValue(data.album)',
        '    end',
        '    if data.artwork_url then',
        '        self.artwork:setStyle("artwork")',
        '        self.artwork:setValue(Framework:loadImage(data.artwork_url))',
        '    end',
        'end',
        '',
        'return NowPlayingEnhanced',
        '',
    ]
    return "\n".join(lines)


def generate_strings_file(config: AppletConfig) -> str:
    """Generate strings.txt localization file for a SqueezePlay applet.

    Produces EN locale tab-separated format as used by SqueezePlay.

    Args:
        config: Applet configuration.

    Returns:
        strings.txt file content.
    """
    title_key = config.name.upper().replace(" ", "_")
    lines = [
        f'{title_key}',
        f'\tEN\t{config.name}',
        '',
        'APPLET_TITLE',
        f'\tEN\t{config.name}',
        '',
    ]
    return "\n".join(lines)


def validate_lua_syntax(code: str) -> List[str]:
    """Basic Lua syntax validation checking balanced blocks.

    Checks for balanced do/end, function/end, if/then/end blocks.
    This is a best-effort heuristic, not a full parser.

    Args:
        code: Lua source code string.

    Returns:
        List of issue descriptions. Empty if no issues found.
    """
    issues: List[str] = []

    if not code.strip():
        issues.append("Code is empty")
        return issues

    lines = code.split("\n")
    # Track block openers and 'end' closers
    # Lua blocks opened by: function, do, if/then, for/do, while/do
    # Closed by: end
    block_depth = 0
    for i, line in enumerate(lines, 1):
        stripped = line.strip()
        # Skip comments
        if stripped.startswith("--"):
            continue
        # Remove inline comments
        comment_pos = stripped.find("--")
        if comment_pos >= 0:
            stripped = stripped[:comment_pos].strip()

        # Detect single-line if/then/end (e.g. "if x then return end")
        is_single_line_if = (
            "if " in stripped
            and " then" in stripped
            and stripped.endswith("end")
        )

        if is_single_line_if:
            # Self-contained block, no depth change
            continue

        # Count block openers
        # function ... / function(
        if "function " in stripped or "function(" in stripped:
            block_depth += 1
        # do (standalone or at end of for/while line)
        if stripped == "do" or stripped.endswith(" do"):
            block_depth += 1
        # if ... then
        if "if " in stripped and " then" in stripped:
            block_depth += 1

        # Count block closers
        if stripped == "end" or stripped.startswith("end,") or stripped.startswith("end)"):
            block_depth -= 1

    if block_depth > 0:
        issues.append(f"Unbalanced blocks: {block_depth} unclosed block(s) (missing 'end')")
    elif block_depth < 0:
        issues.append(f"Unbalanced blocks: {abs(block_depth)} extra 'end' statement(s)")

    # Check balanced parentheses
    open_parens = code.count("(")
    close_parens = code.count(")")
    if open_parens != close_parens:
        issues.append(
            f"Unbalanced parentheses: {open_parens} opening vs {close_parens} closing"
        )

    # Check balanced braces
    open_braces = code.count("{")
    close_braces = code.count("}")
    if open_braces != close_braces:
        issues.append(
            f"Unbalanced braces: {open_braces} opening vs {close_braces} closing"
        )

    return issues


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
