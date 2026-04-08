"""Extended tests for tools.squeezeplay_applets — real SqueezePlay Lua generation.

Tests cover:
- generate_applet_meta: AppletMeta.lua with jiveVersion, defaultSettings, registerApplet
- generate_settings_applet: SimpleMenu with checkbox items for service toggles
- generate_browser_applet: SimpleMenu with browse callbacks
- generate_now_playing_applet: artwork widget and player subscription
- generate_strings_file: tab-separated EN locale format
- validate_lua_syntax: balanced blocks, missing end, extra end, parens, braces
- Correct require() statements in generated Lua
"""

import pytest

from tools.squeezeplay_applets import (
    AppletType,
    AppletConfig,
    ScreenLayout,
    DEFAULT_LAYOUT,
    APPLETS,
    generate_applet_meta,
    generate_settings_applet,
    generate_browser_applet,
    generate_now_playing_applet,
    generate_strings_file,
    validate_lua_syntax,
    generate_lua_applet,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_config(**overrides):
    defaults = dict(
        name="Test Applet",
        applet_type=AppletType.BROWSER,
        lua_file="TestApplet.lua",
        menu_position=10,
        icon="icon_test.png",
    )
    defaults.update(overrides)
    return AppletConfig(**defaults)


# ---------------------------------------------------------------------------
# generate_applet_meta
# ---------------------------------------------------------------------------

class TestGenerateAppletMeta:

    def test_contains_loop_simple_require(self):
        meta = generate_applet_meta(_make_config())
        assert 'require("loop.simple")' in meta

    def test_contains_applet_meta_require(self):
        meta = generate_applet_meta(_make_config())
        assert 'require("jive.AppletMeta")' in meta

    def test_contains_oo_class_declaration(self):
        meta = generate_applet_meta(_make_config())
        assert "oo.class({}, AppletMeta)" in meta

    def test_contains_jive_version(self):
        meta = generate_applet_meta(_make_config())
        assert "function meta:jiveVersion()" in meta
        assert "return 1, 1" in meta

    def test_contains_default_settings(self):
        meta = generate_applet_meta(_make_config())
        assert "function meta:defaultSettings()" in meta
        assert "return {}" in meta

    def test_contains_register_applet(self):
        meta = generate_applet_meta(_make_config())
        assert "function meta:registerApplet()" in meta
        assert "jiveMain:addItem" in meta

    def test_returns_meta(self):
        meta = generate_applet_meta(_make_config())
        assert "return meta" in meta

    def test_title_key_from_name(self):
        config = _make_config(name="Streaming Browser")
        meta = generate_applet_meta(config)
        assert "STREAMING_BROWSER" in meta

    def test_no_module_statement(self):
        meta = generate_applet_meta(_make_config())
        assert "module(" not in meta

    def test_valid_lua_syntax(self):
        meta = generate_applet_meta(_make_config())
        issues = validate_lua_syntax(meta)
        assert issues == [], f"Syntax issues: {issues}"


# ---------------------------------------------------------------------------
# generate_settings_applet (updated)
# ---------------------------------------------------------------------------

class TestSettingsAppletExt:

    def test_uses_oo_class_not_module(self):
        lua = generate_settings_applet(["AirPlay"])
        assert "oo.class({}, Applet)" in lua
        assert "module(" not in lua

    def test_has_simple_menu(self):
        lua = generate_settings_applet(["AirPlay"])
        assert 'SimpleMenu("menu")' in lua

    def test_has_checkbox_items(self):
        lua = generate_settings_applet(["AirPlay", "Snapcast"])
        assert 'Checkbox("checkbox"' in lua
        assert 'text = "AirPlay"' in lua
        assert 'text = "Snapcast"' in lua

    def test_has_item_choice_style(self):
        lua = generate_settings_applet(["AirPlay"])
        assert 'style = "item_choice"' in lua

    def test_has_tie_and_show_window(self):
        lua = generate_settings_applet(["AirPlay"])
        assert "self:tieAndShowWindow(window)" in lua

    def test_returns_class(self):
        lua = generate_settings_applet(["AirPlay"])
        assert "return ServiceSettingsApplet" in lua

    def test_has_menu_method(self):
        lua = generate_settings_applet(["AirPlay"])
        assert "function ServiceSettingsApplet:menu(menuItem)" in lua

    def test_has_toggle_service(self):
        lua = generate_settings_applet(["AirPlay"])
        assert "_toggleService" in lua
        assert "storeSettings" in lua

    def test_empty_services_still_valid(self):
        lua = generate_settings_applet([])
        issues = validate_lua_syntax(lua)
        assert issues == [], f"Syntax issues: {issues}"

    def test_has_correct_requires(self):
        lua = generate_settings_applet(["X"])
        assert 'require("loop.simple")' in lua
        assert 'require("jive.Applet")' in lua
        assert 'require("jive.ui.Window")' in lua
        assert 'require("jive.ui.SimpleMenu")' in lua
        assert 'require("jive.ui.Checkbox")' in lua


# ---------------------------------------------------------------------------
# generate_browser_applet (updated)
# ---------------------------------------------------------------------------

class TestBrowserAppletExt:

    def test_uses_oo_class_not_module(self):
        lua = generate_browser_applet(["Spotify"])
        assert "oo.class({}, Applet)" in lua
        assert "module(" not in lua

    def test_has_browse_callbacks(self):
        lua = generate_browser_applet(["Spotify", "TIDAL"])
        assert "callback = function()" in lua
        assert '_browseService("Spotify")' in lua
        assert '_browseService("TIDAL")' in lua

    def test_has_tie_and_show_window(self):
        lua = generate_browser_applet(["Spotify"])
        assert "self:tieAndShowWindow(window)" in lua

    def test_returns_class(self):
        lua = generate_browser_applet(["Spotify"])
        assert "return StreamingBrowserApplet" in lua

    def test_has_menu_method(self):
        lua = generate_browser_applet(["Spotify"])
        assert "function StreamingBrowserApplet:menu(menuItem)" in lua

    def test_has_server_request(self):
        lua = generate_browser_applet(["Spotify"])
        assert "server:userRequest" in lua

    def test_has_show_results_with_tie(self):
        lua = generate_browser_applet(["Spotify"])
        # _showResults should also use tieAndShowWindow
        assert "_showResults" in lua

    def test_has_correct_requires(self):
        lua = generate_browser_applet(["X"])
        assert 'require("loop.simple")' in lua
        assert 'require("jive.Applet")' in lua
        assert 'require("jive.ui.Window")' in lua
        assert 'require("jive.ui.SimpleMenu")' in lua
        assert 'require("jive.ui.Icon")' in lua


# ---------------------------------------------------------------------------
# generate_now_playing_applet
# ---------------------------------------------------------------------------

class TestNowPlayingApplet:

    def test_has_artwork_widget(self):
        lua = generate_now_playing_applet()
        assert 'Icon("artwork")' in lua

    def test_has_track_labels(self):
        lua = generate_now_playing_applet()
        assert "trackTitle" in lua
        assert "artistName" in lua
        assert "albumName" in lua

    def test_has_group_widget(self):
        lua = generate_now_playing_applet()
        assert 'Group("group"' in lua

    def test_has_player_subscription(self):
        lua = generate_now_playing_applet()
        assert "player:subscribe" in lua
        assert "serverstatus" in lua

    def test_has_update_now_playing(self):
        lua = generate_now_playing_applet()
        assert "_updateNowPlaying" in lua

    def test_returns_class(self):
        lua = generate_now_playing_applet()
        assert "return NowPlayingEnhanced" in lua

    def test_uses_oo_class(self):
        lua = generate_now_playing_applet()
        assert "oo.class({}, Applet)" in lua

    def test_has_correct_requires(self):
        lua = generate_now_playing_applet()
        assert 'require("loop.simple")' in lua
        assert 'require("jive.Applet")' in lua
        assert 'require("jive.ui.Icon")' in lua
        assert 'require("jive.ui.Group")' in lua

    def test_has_artwork_url_handling(self):
        lua = generate_now_playing_applet()
        assert "artwork_url" in lua
        assert "loadImage" in lua


# ---------------------------------------------------------------------------
# generate_strings_file
# ---------------------------------------------------------------------------

class TestGenerateStringsFile:

    def test_has_en_locale(self):
        content = generate_strings_file(_make_config(name="My Applet"))
        assert "\tEN\t" in content

    def test_tab_separated(self):
        content = generate_strings_file(_make_config(name="My Applet"))
        lines = content.strip().split("\n")
        en_lines = [l for l in lines if l.startswith("\t")]
        for line in en_lines:
            parts = line.split("\t")
            # Should be: empty, EN, value
            assert parts[1] == "EN"
            assert len(parts[2]) > 0

    def test_has_title_key(self):
        content = generate_strings_file(_make_config(name="Service Settings"))
        assert "SERVICE_SETTINGS" in content

    def test_has_applet_title_key(self):
        content = generate_strings_file(_make_config(name="Test"))
        assert "APPLET_TITLE" in content

    def test_contains_applet_name(self):
        content = generate_strings_file(_make_config(name="Streaming Browser"))
        assert "Streaming Browser" in content


# ---------------------------------------------------------------------------
# validate_lua_syntax
# ---------------------------------------------------------------------------

class TestValidateLuaSyntax:

    def test_valid_code(self):
        code = """
local oo = require("loop.simple")
local Applet = require("jive.Applet")
local MyApp = oo.class({}, Applet)
function MyApp:menu(menuItem)
    local x = 1
end
return MyApp
"""
        issues = validate_lua_syntax(code)
        assert issues == []

    def test_empty_code(self):
        issues = validate_lua_syntax("")
        assert any("empty" in i.lower() for i in issues)

    def test_missing_end(self):
        code = """
function foo()
    local x = 1
"""
        issues = validate_lua_syntax(code)
        assert any("unclosed" in i.lower() or "missing" in i.lower() for i in issues)

    def test_extra_end(self):
        code = """
function foo()
end
end
"""
        issues = validate_lua_syntax(code)
        assert any("extra" in i.lower() for i in issues)

    def test_unbalanced_parens(self):
        code = """
function foo(
end
"""
        issues = validate_lua_syntax(code)
        assert any("parenthes" in i.lower() for i in issues)

    def test_unbalanced_braces(self):
        code = """
local t = {
function foo()
end
"""
        issues = validate_lua_syntax(code)
        assert any("brace" in i.lower() for i in issues)

    def test_if_then_end(self):
        code = """
if x then
    y = 1
end
"""
        issues = validate_lua_syntax(code)
        assert issues == []

    def test_nested_blocks(self):
        code = """
function foo()
    if x then
        for i = 1, 10 do
            print(i)
        end
    end
end
"""
        issues = validate_lua_syntax(code)
        assert issues == []

    def test_generated_meta_is_valid(self):
        meta = generate_applet_meta(_make_config())
        issues = validate_lua_syntax(meta)
        assert issues == []

    def test_generated_settings_is_valid(self):
        lua = generate_settings_applet(["AirPlay", "Snapcast"])
        issues = validate_lua_syntax(lua)
        assert issues == []

    def test_generated_browser_is_valid(self):
        lua = generate_browser_applet(["Spotify", "TIDAL"])
        issues = validate_lua_syntax(lua)
        assert issues == []

    def test_generated_now_playing_is_valid(self):
        lua = generate_now_playing_applet()
        issues = validate_lua_syntax(lua)
        assert issues == []


# ---------------------------------------------------------------------------
# generate_lua_applet (updated structure)
# ---------------------------------------------------------------------------

class TestGenerateLuaAppletExt:

    def test_uses_oo_class_not_module(self):
        config = APPLETS["streaming-browser"]
        lua = generate_lua_applet(config, DEFAULT_LAYOUT)
        assert "oo.class({}, Applet)" in lua
        assert "module(" not in lua

    def test_returns_class(self):
        config = APPLETS["streaming-browser"]
        lua = generate_lua_applet(config, DEFAULT_LAYOUT)
        assert "return StreamingBrowserApplet" in lua

    def test_uses_text_list_window(self):
        config = APPLETS["streaming-browser"]
        lua = generate_lua_applet(config, DEFAULT_LAYOUT)
        assert 'Window("text_list"' in lua
