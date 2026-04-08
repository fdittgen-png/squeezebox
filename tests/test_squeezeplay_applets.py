"""Tests for tools.squeezeplay_applets module.

Tests cover:
- AppletType enum completeness
- AppletConfig dataclass fields
- ScreenLayout defaults and custom values
- DEFAULT_LAYOUT values
- APPLETS registry completeness
- Lua applet generation (correct syntax, layout values)
- Settings applet generation (toggle switches per service)
- Browser applet generation (service list, callbacks)
- Applet metadata generation (name, version, type)
- Applet config validation (empty fields, invalid extensions, positions)
- Applet list formatting
- Edge cases (empty inputs, boundary values)
"""

import pytest

from tools.squeezeplay_applets import (
    AppletType,
    AppletConfig,
    ScreenLayout,
    DEFAULT_LAYOUT,
    APPLETS,
    generate_lua_applet,
    generate_settings_applet,
    generate_browser_applet,
    generate_applet_metadata,
    validate_applet_config,
    format_applet_list,
)


# ---------------------------------------------------------------------------
# AppletType enum
# ---------------------------------------------------------------------------

class TestAppletType:

    def test_four_types(self):
        assert len(list(AppletType)) == 4

    def test_expected_members(self):
        expected = {"BROWSER", "SETTINGS", "NOW_PLAYING", "MENU"}
        assert set(t.name for t in AppletType) == expected

    def test_values(self):
        assert AppletType.BROWSER.value == "browser"
        assert AppletType.SETTINGS.value == "settings"
        assert AppletType.NOW_PLAYING.value == "now_playing"
        assert AppletType.MENU.value == "menu"


# ---------------------------------------------------------------------------
# AppletConfig dataclass
# ---------------------------------------------------------------------------

class TestAppletConfig:

    def test_required_fields(self):
        config = AppletConfig(
            name="Test",
            applet_type=AppletType.BROWSER,
            lua_file="Test.lua",
            menu_position=10,
            icon="icon.png",
        )
        assert config.name == "Test"
        assert config.applet_type == AppletType.BROWSER
        assert config.lua_file == "Test.lua"
        assert config.menu_position == 10
        assert config.icon == "icon.png"

    def test_optional_requires_service_default(self):
        config = AppletConfig(
            name="Test",
            applet_type=AppletType.BROWSER,
            lua_file="Test.lua",
            menu_position=10,
            icon="icon.png",
        )
        assert config.requires_service is None

    def test_optional_requires_service_set(self):
        config = AppletConfig(
            name="Test",
            applet_type=AppletType.BROWSER,
            lua_file="Test.lua",
            menu_position=10,
            icon="icon.png",
            requires_service="shairport-sync",
        )
        assert config.requires_service == "shairport-sync"


# ---------------------------------------------------------------------------
# ScreenLayout
# ---------------------------------------------------------------------------

class TestScreenLayout:

    def test_default_values(self):
        layout = ScreenLayout()
        assert layout.width == 480
        assert layout.height == 272
        assert layout.title_height == 32
        assert layout.list_item_height == 40
        assert layout.artwork_size == 200
        assert layout.font_size == 14

    def test_custom_values(self):
        layout = ScreenLayout(width=800, height=480, font_size=18)
        assert layout.width == 800
        assert layout.height == 480
        assert layout.font_size == 18

    def test_default_layout_is_touch_screen(self):
        assert DEFAULT_LAYOUT.width == 480
        assert DEFAULT_LAYOUT.height == 272


# ---------------------------------------------------------------------------
# APPLETS registry
# ---------------------------------------------------------------------------

class TestAppletsRegistry:

    def test_three_applets(self):
        assert len(APPLETS) == 3

    def test_streaming_browser(self):
        config = APPLETS["streaming-browser"]
        assert config.name == "Streaming Browser"
        assert config.applet_type == AppletType.BROWSER
        assert config.lua_file == "StreamingBrowserApplet.lua"

    def test_service_settings(self):
        config = APPLETS["service-settings"]
        assert config.name == "Service Settings"
        assert config.applet_type == AppletType.SETTINGS

    def test_now_playing_enhanced(self):
        config = APPLETS["now-playing-enhanced"]
        assert config.name == "Now Playing Enhanced"
        assert config.applet_type == AppletType.NOW_PLAYING

    def test_all_have_icons(self):
        for applet_id, config in APPLETS.items():
            assert config.icon, f"Applet {applet_id} missing icon"

    def test_all_have_lua_files(self):
        for applet_id, config in APPLETS.items():
            assert config.lua_file.endswith(".lua"), f"{applet_id} bad lua file"

    def test_menu_positions_unique(self):
        positions = [c.menu_position for c in APPLETS.values()]
        assert len(positions) == len(set(positions))


# ---------------------------------------------------------------------------
# generate_lua_applet
# ---------------------------------------------------------------------------

class TestGenerateLuaApplet:

    def test_contains_lua_requires(self):
        config = APPLETS["streaming-browser"]
        lua = generate_lua_applet(config, DEFAULT_LAYOUT)
        assert 'require("jive.Applet")' in lua
        assert 'require("jive.ui.Window")' in lua

    def test_contains_screen_dimensions(self):
        config = APPLETS["streaming-browser"]
        lua = generate_lua_applet(config, DEFAULT_LAYOUT)
        assert "SCREEN_WIDTH = 480" in lua
        assert "SCREEN_HEIGHT = 272" in lua

    def test_contains_class_name(self):
        config = APPLETS["streaming-browser"]
        lua = generate_lua_applet(config, DEFAULT_LAYOUT)
        assert "StreamingBrowserApplet" in lua

    def test_contains_init_function(self):
        config = APPLETS["streaming-browser"]
        lua = generate_lua_applet(config, DEFAULT_LAYOUT)
        assert "function StreamingBrowserApplet:init()" in lua

    def test_contains_show_function(self):
        config = APPLETS["streaming-browser"]
        lua = generate_lua_applet(config, DEFAULT_LAYOUT)
        assert "function StreamingBrowserApplet:show()" in lua

    def test_contains_window_title(self):
        config = APPLETS["streaming-browser"]
        lua = generate_lua_applet(config, DEFAULT_LAYOUT)
        assert '"Streaming Browser"' in lua

    def test_custom_layout(self):
        config = APPLETS["now-playing-enhanced"]
        layout = ScreenLayout(width=800, height=480, artwork_size=300)
        lua = generate_lua_applet(config, layout)
        assert "SCREEN_WIDTH = 800" in lua
        assert "ARTWORK_SIZE = 300" in lua

    def test_contains_layout_constants(self):
        config = APPLETS["streaming-browser"]
        lua = generate_lua_applet(config, DEFAULT_LAYOUT)
        assert "TITLE_HEIGHT = 32" in lua
        assert "LIST_ITEM_HEIGHT = 40" in lua
        assert "FONT_SIZE = 14" in lua


# ---------------------------------------------------------------------------
# generate_settings_applet
# ---------------------------------------------------------------------------

class TestGenerateSettingsApplet:

    def test_contains_services(self):
        services = ["AirPlay", "Snapcast", "UPnP"]
        lua = generate_settings_applet(services)
        for svc in services:
            assert f'text = "{svc}"' in lua

    def test_contains_checkbox(self):
        lua = generate_settings_applet(["AirPlay"])
        assert "Checkbox" in lua

    def test_contains_toggle_function(self):
        lua = generate_settings_applet(["AirPlay"])
        assert "_toggleService" in lua
        assert "storeSettings" in lua

    def test_empty_services(self):
        lua = generate_settings_applet([])
        assert "ServiceSettingsApplet:menu(menuItem)" in lua
        assert "window:addWidget(menu)" in lua

    def test_hyphenated_service_name(self):
        lua = generate_settings_applet(["shairport-sync"])
        assert "shairport_sync" in lua


# ---------------------------------------------------------------------------
# generate_browser_applet
# ---------------------------------------------------------------------------

class TestGenerateBrowserApplet:

    def test_contains_services(self):
        services = ["Spotify", "TIDAL"]
        lua = generate_browser_applet(services)
        for svc in services:
            assert f'text = "{svc}"' in lua

    def test_contains_browse_callback(self):
        lua = generate_browser_applet(["Spotify"])
        assert "_browseService" in lua

    def test_contains_server_request(self):
        lua = generate_browser_applet(["Spotify"])
        assert "server:userRequest" in lua

    def test_contains_show_results(self):
        lua = generate_browser_applet(["Spotify"])
        assert "_showResults" in lua

    def test_empty_services(self):
        lua = generate_browser_applet([])
        assert "StreamingBrowserApplet:menu(menuItem)" in lua

    def test_service_icon(self):
        lua = generate_browser_applet(["Spotify"])
        assert "icon_spotify.png" in lua


# ---------------------------------------------------------------------------
# generate_applet_metadata
# ---------------------------------------------------------------------------

class TestGenerateAppletMetadata:

    def test_contains_name(self):
        config = APPLETS["streaming-browser"]
        meta = generate_applet_metadata(config)
        assert '"Streaming Browser"' in meta

    def test_contains_version(self):
        config = APPLETS["streaming-browser"]
        meta = generate_applet_metadata(config)
        assert '"1.0.0"' in meta

    def test_contains_min_max_version(self):
        config = APPLETS["streaming-browser"]
        meta = generate_applet_metadata(config)
        assert "target_min_version" in meta
        assert "target_max_version" in meta

    def test_contains_applet_type(self):
        config = APPLETS["streaming-browser"]
        meta = generate_applet_metadata(config)
        assert '"browser"' in meta

    def test_requires_service_included(self):
        config = AppletConfig(
            name="Test",
            applet_type=AppletType.BROWSER,
            lua_file="Test.lua",
            menu_position=10,
            icon="icon.png",
            requires_service="shairport-sync",
        )
        meta = generate_applet_metadata(config)
        assert "shairport-sync" in meta

    def test_requires_service_excluded(self):
        config = APPLETS["streaming-browser"]
        meta = generate_applet_metadata(config)
        assert "requires_service" not in meta


# ---------------------------------------------------------------------------
# validate_applet_config
# ---------------------------------------------------------------------------

class TestValidateAppletConfig:

    def test_valid_config(self):
        config = APPLETS["streaming-browser"]
        issues = validate_applet_config(config)
        assert issues == []

    def test_empty_name(self):
        config = AppletConfig(
            name="",
            applet_type=AppletType.BROWSER,
            lua_file="Test.lua",
            menu_position=10,
            icon="icon.png",
        )
        issues = validate_applet_config(config)
        assert any("name" in i.lower() for i in issues)

    def test_empty_lua_file(self):
        config = AppletConfig(
            name="Test",
            applet_type=AppletType.BROWSER,
            lua_file="",
            menu_position=10,
            icon="icon.png",
        )
        issues = validate_applet_config(config)
        assert any("lua file" in i.lower() for i in issues)

    def test_bad_lua_extension(self):
        config = AppletConfig(
            name="Test",
            applet_type=AppletType.BROWSER,
            lua_file="Test.py",
            menu_position=10,
            icon="icon.png",
        )
        issues = validate_applet_config(config)
        assert any(".lua" in i for i in issues)

    def test_negative_menu_position(self):
        config = AppletConfig(
            name="Test",
            applet_type=AppletType.BROWSER,
            lua_file="Test.lua",
            menu_position=-1,
            icon="icon.png",
        )
        issues = validate_applet_config(config)
        assert any("non-negative" in i.lower() for i in issues)

    def test_high_menu_position(self):
        config = AppletConfig(
            name="Test",
            applet_type=AppletType.BROWSER,
            lua_file="Test.lua",
            menu_position=150,
            icon="icon.png",
        )
        issues = validate_applet_config(config)
        assert any("0-100" in i for i in issues)

    def test_empty_icon(self):
        config = AppletConfig(
            name="Test",
            applet_type=AppletType.BROWSER,
            lua_file="Test.lua",
            menu_position=10,
            icon="",
        )
        issues = validate_applet_config(config)
        assert any("icon" in i.lower() for i in issues)

    def test_all_default_applets_valid(self):
        for applet_id, config in APPLETS.items():
            issues = validate_applet_config(config)
            assert issues == [], f"Applet {applet_id} has issues: {issues}"


# ---------------------------------------------------------------------------
# format_applet_list
# ---------------------------------------------------------------------------

class TestFormatAppletList:

    def test_contains_header(self):
        result = format_applet_list(APPLETS)
        assert "ID" in result
        assert "Name" in result
        assert "Type" in result

    def test_contains_all_applets(self):
        result = format_applet_list(APPLETS)
        for applet_id in APPLETS:
            assert applet_id in result

    def test_contains_separator(self):
        result = format_applet_list(APPLETS)
        assert "---" in result

    def test_empty_dict(self):
        result = format_applet_list({})
        assert "ID" in result
        lines = result.strip().split("\n")
        assert len(lines) == 2  # header + separator only
