"""Tests for tools.cramfs_overlay module.

Tests cover:
- OverlayPlacement enum
- PackageConfig defaults
- SpaceBudget calculations (fits, doesn't fit, exact)
- BitBake recipe generation
- Init script generation
- Install order resolution (topological sort)
- Circular dependency detection
- Overlay plan formatting
- Overlay validation
"""

import pytest

from tools.cramfs_overlay import (
    OverlayPlacement,
    PackageConfig,
    SpaceBudget,
    DEFAULT_PACKAGES,
    CRAMFS_BUDGET,
    UBIFS_BUDGET,
    calculate_space_usage,
    generate_bitbake_recipe,
    generate_init_script,
    resolve_install_order,
    format_overlay_plan,
    validate_overlay_config,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def make_pkg(name="test-pkg", placement=OverlayPlacement.CRAMFS,
             size_kb=100, priority=50, depends_on=None, enabled=True):
    return PackageConfig(
        name=name,
        placement=placement,
        size_estimate_kb=size_kb,
        init_priority=priority,
        depends_on=depends_on or [],
        enabled_by_default=enabled,
    )


# ---------------------------------------------------------------------------
# Enum tests
# ---------------------------------------------------------------------------

class TestOverlayPlacement:

    def test_cramfs_value(self):
        assert OverlayPlacement.CRAMFS.value == "cramfs"

    def test_ubifs_value(self):
        assert OverlayPlacement.UBIFS.value == "ubifs"


# ---------------------------------------------------------------------------
# PackageConfig defaults
# ---------------------------------------------------------------------------

class TestPackageConfigDefaults:

    def test_default_depends_on(self):
        pkg = PackageConfig(
            name="test",
            placement=OverlayPlacement.CRAMFS,
            size_estimate_kb=100,
            init_priority=50,
        )
        assert pkg.depends_on == []
        assert pkg.enabled_by_default is True

    def test_custom_values(self):
        pkg = make_pkg("custom", OverlayPlacement.UBIFS, 500, 90,
                       ["dep1", "dep2"], False)
        assert pkg.name == "custom"
        assert pkg.placement == OverlayPlacement.UBIFS
        assert pkg.size_estimate_kb == 500
        assert pkg.init_priority == 90
        assert pkg.depends_on == ["dep1", "dep2"]
        assert pkg.enabled_by_default is False


# ---------------------------------------------------------------------------
# DEFAULT_PACKAGES
# ---------------------------------------------------------------------------

class TestDefaultPackages:

    def test_has_expected_packages(self):
        expected = {"shairport-sync", "bluos-facade", "snapclient",
                    "upnp-renderer", "avahi"}
        assert set(DEFAULT_PACKAGES.keys()) == expected

    def test_shairport_sync(self):
        pkg = DEFAULT_PACKAGES["shairport-sync"]
        assert pkg.placement == OverlayPlacement.CRAMFS
        assert pkg.size_estimate_kb == 800
        assert pkg.init_priority == 80
        assert "avahi" in pkg.depends_on
        assert pkg.enabled_by_default is True

    def test_bluos_facade(self):
        pkg = DEFAULT_PACKAGES["bluos-facade"]
        assert pkg.placement == OverlayPlacement.CRAMFS
        assert pkg.size_estimate_kb == 200
        assert "avahi" in pkg.depends_on
        assert "squeezeplay" in pkg.depends_on

    def test_snapclient_disabled(self):
        pkg = DEFAULT_PACKAGES["snapclient"]
        assert pkg.placement == OverlayPlacement.UBIFS
        assert pkg.enabled_by_default is False

    def test_upnp_renderer_disabled(self):
        pkg = DEFAULT_PACKAGES["upnp-renderer"]
        assert pkg.placement == OverlayPlacement.UBIFS
        assert pkg.enabled_by_default is False

    def test_avahi_no_deps(self):
        pkg = DEFAULT_PACKAGES["avahi"]
        assert pkg.depends_on == []
        assert pkg.init_priority == 50


# ---------------------------------------------------------------------------
# SpaceBudget
# ---------------------------------------------------------------------------

class TestSpaceBudget:

    def test_available_mb(self):
        budget = SpaceBudget(total_mb=22.0, used_mb=18.0)
        assert budget.available_mb == pytest.approx(4.0)

    def test_usage_percent(self):
        budget = SpaceBudget(total_mb=20.0, used_mb=5.0)
        assert budget.usage_percent == pytest.approx(25.0)

    def test_full(self):
        budget = SpaceBudget(total_mb=10.0, used_mb=10.0)
        assert budget.available_mb == pytest.approx(0.0)
        assert budget.usage_percent == pytest.approx(100.0)

    def test_over_budget(self):
        budget = SpaceBudget(total_mb=10.0, used_mb=15.0)
        assert budget.available_mb == pytest.approx(-5.0)

    def test_zero_total(self):
        budget = SpaceBudget(total_mb=0, used_mb=0)
        assert budget.usage_percent == 0.0

    def test_cramfs_budget(self):
        assert CRAMFS_BUDGET.total_mb == 22.0
        assert CRAMFS_BUDGET.used_mb == 18.0
        assert CRAMFS_BUDGET.available_mb == pytest.approx(4.0)

    def test_ubifs_budget(self):
        assert UBIFS_BUDGET.total_mb == 20.0
        assert UBIFS_BUDGET.used_mb == 5.0
        assert UBIFS_BUDGET.available_mb == pytest.approx(15.0)


# ---------------------------------------------------------------------------
# Space calculation
# ---------------------------------------------------------------------------

class TestCalculateSpaceUsage:

    def test_fits(self):
        packages = [
            make_pkg("a", OverlayPlacement.CRAMFS, 500),
            make_pkg("b", OverlayPlacement.UBIFS, 1000),
        ]
        result = calculate_space_usage(packages)
        assert result["fits"] is True
        assert "a" in result["breakdown"]
        assert "b" in result["breakdown"]

    def test_cramfs_overflow(self):
        # 4MB available = 4096 KB, so 5000KB should overflow
        packages = [make_pkg("big", OverlayPlacement.CRAMFS, 5000)]
        result = calculate_space_usage(packages)
        assert result["fits"] is False
        cramfs = result["cramfs_budget"]
        assert cramfs.available_mb < 0

    def test_ubifs_overflow(self):
        # 15MB available = 15360 KB, so 16000KB should overflow
        packages = [make_pkg("big", OverlayPlacement.UBIFS, 16000)]
        result = calculate_space_usage(packages)
        assert result["fits"] is False

    def test_empty_packages(self):
        result = calculate_space_usage([])
        assert result["fits"] is True
        assert result["breakdown"] == {}
        assert result["cramfs_budget"].used_mb == pytest.approx(18.0)
        assert result["ubifs_budget"].used_mb == pytest.approx(5.0)

    def test_exact_fit(self):
        # Exactly 4MB = 4096KB for CramFS
        packages = [make_pkg("exact", OverlayPlacement.CRAMFS, 4096)]
        result = calculate_space_usage(packages)
        assert result["fits"] is True
        assert result["cramfs_budget"].available_mb == pytest.approx(0.0)

    def test_mixed_placement(self):
        packages = [
            make_pkg("c1", OverlayPlacement.CRAMFS, 1024),
            make_pkg("c2", OverlayPlacement.CRAMFS, 512),
            make_pkg("u1", OverlayPlacement.UBIFS, 2048),
        ]
        result = calculate_space_usage(packages)
        cramfs = result["cramfs_budget"]
        ubifs = result["ubifs_budget"]
        assert cramfs.used_mb == pytest.approx(18.0 + 1536 / 1024.0)
        assert ubifs.used_mb == pytest.approx(5.0 + 2048 / 1024.0)

    def test_breakdown_content(self):
        packages = [make_pkg("pkg1", OverlayPlacement.CRAMFS, 300)]
        result = calculate_space_usage(packages)
        assert result["breakdown"]["pkg1"] == ("cramfs", 300)


# ---------------------------------------------------------------------------
# BitBake recipe generation
# ---------------------------------------------------------------------------

class TestGenerateBitbakeRecipe:

    def test_contains_summary(self):
        pkg = make_pkg("shairport-sync")
        recipe = generate_bitbake_recipe(pkg)
        assert 'SUMMARY = "shairport-sync for Squeezebox Touch"' in recipe

    def test_contains_license(self):
        pkg = make_pkg("test")
        recipe = generate_bitbake_recipe(pkg)
        assert 'LICENSE = "MIT"' in recipe

    def test_contains_placement(self):
        pkg = make_pkg("test", OverlayPlacement.CRAMFS)
        recipe = generate_bitbake_recipe(pkg)
        assert 'SQUEEZEBOX_PLACEMENT = "cramfs"' in recipe

    def test_ubifs_placement(self):
        pkg = make_pkg("test", OverlayPlacement.UBIFS)
        recipe = generate_bitbake_recipe(pkg)
        assert 'SQUEEZEBOX_PLACEMENT = "ubifs"' in recipe
        assert "writable UBIFS overlay" in recipe

    def test_contains_src_uri(self):
        pkg = make_pkg("mypackage")
        recipe = generate_bitbake_recipe(pkg)
        assert 'SRC_URI = "file://mypackage.tar.gz"' in recipe

    def test_contains_do_install(self):
        pkg = make_pkg("test")
        recipe = generate_bitbake_recipe(pkg)
        assert "do_install()" in recipe
        assert "${bindir}" in recipe

    def test_contains_initscript(self):
        pkg = make_pkg("test", priority=80)
        recipe = generate_bitbake_recipe(pkg)
        assert 'INITSCRIPT_NAME = "test"' in recipe
        assert 'INITSCRIPT_PARAMS = "defaults 80"' in recipe

    def test_contains_dependencies(self):
        pkg = make_pkg("test", depends_on=["avahi", "dbus"])
        recipe = generate_bitbake_recipe(pkg)
        assert 'DEPENDS = "avahi dbus"' in recipe
        assert 'RDEPENDS_${PN} = "avahi dbus"' in recipe

    def test_no_dependencies(self):
        pkg = make_pkg("test", depends_on=[])
        recipe = generate_bitbake_recipe(pkg)
        assert "DEPENDS" not in recipe

    def test_inherits_update_rcd(self):
        pkg = make_pkg("test")
        recipe = generate_bitbake_recipe(pkg)
        assert "inherit update-rc.d" in recipe


# ---------------------------------------------------------------------------
# Init script generation
# ---------------------------------------------------------------------------

class TestGenerateInitScript:

    def test_starts_with_shebang(self):
        pkg = make_pkg("test")
        script = generate_init_script(pkg)
        assert script.startswith("#!/bin/sh")

    def test_contains_provides(self):
        pkg = make_pkg("myservice")
        script = generate_init_script(pkg)
        assert "# Provides:          myservice" in script

    def test_contains_start_function(self):
        pkg = make_pkg("test")
        script = generate_init_script(pkg)
        assert "start()" in script
        assert "Starting" in script

    def test_contains_stop_function(self):
        pkg = make_pkg("test")
        script = generate_init_script(pkg)
        assert "stop()" in script
        assert "Stopping" in script

    def test_contains_case_statement(self):
        pkg = make_pkg("test")
        script = generate_init_script(pkg)
        assert 'case "$1" in' in script
        assert "start)" in script
        assert "stop)" in script
        assert "restart)" in script

    def test_contains_pidfile(self):
        pkg = make_pkg("test")
        script = generate_init_script(pkg)
        assert "PIDFILE" in script

    def test_contains_binary_path(self):
        pkg = make_pkg("myservice")
        script = generate_init_script(pkg)
        assert 'BINARY="/usr/bin/myservice"' in script

    def test_dependencies_in_header(self):
        pkg = make_pkg("test", depends_on=["avahi", "dbus"])
        script = generate_init_script(pkg)
        assert "# Required-Start:    avahi dbus" in script

    def test_no_dependencies_uses_local_fs(self):
        pkg = make_pkg("test", depends_on=[])
        script = generate_init_script(pkg)
        assert "# Required-Start:    $local_fs" in script


# ---------------------------------------------------------------------------
# Install order resolution
# ---------------------------------------------------------------------------

class TestResolveInstallOrder:

    def test_no_deps(self):
        packages = [make_pkg("a"), make_pkg("b"), make_pkg("c")]
        order = resolve_install_order(packages)
        assert len(order) == 3
        names = [p.name for p in order]
        assert set(names) == {"a", "b", "c"}

    def test_linear_chain(self):
        packages = [
            make_pkg("c", depends_on=["b"]),
            make_pkg("b", depends_on=["a"]),
            make_pkg("a"),
        ]
        order = resolve_install_order(packages)
        names = [p.name for p in order]
        assert names.index("a") < names.index("b")
        assert names.index("b") < names.index("c")

    def test_diamond_dependency(self):
        packages = [
            make_pkg("d", depends_on=["b", "c"]),
            make_pkg("b", depends_on=["a"]),
            make_pkg("c", depends_on=["a"]),
            make_pkg("a"),
        ]
        order = resolve_install_order(packages)
        names = [p.name for p in order]
        assert names.index("a") < names.index("b")
        assert names.index("a") < names.index("c")
        assert names.index("b") < names.index("d")
        assert names.index("c") < names.index("d")

    def test_circular_dependency_raises(self):
        packages = [
            make_pkg("a", depends_on=["b"]),
            make_pkg("b", depends_on=["a"]),
        ]
        with pytest.raises(ValueError, match="Circular dependency"):
            resolve_install_order(packages)

    def test_self_dependency_raises(self):
        packages = [make_pkg("a", depends_on=["a"])]
        with pytest.raises(ValueError, match="Circular dependency"):
            resolve_install_order(packages)

    def test_external_deps_ignored(self):
        """Dependencies not in the package list are silently ignored."""
        packages = [make_pkg("a", depends_on=["external-lib"])]
        order = resolve_install_order(packages)
        assert len(order) == 1
        assert order[0].name == "a"

    def test_single_package(self):
        packages = [make_pkg("solo")]
        order = resolve_install_order(packages)
        assert len(order) == 1

    def test_empty_list(self):
        order = resolve_install_order([])
        assert order == []

    def test_three_node_cycle(self):
        packages = [
            make_pkg("a", depends_on=["c"]),
            make_pkg("b", depends_on=["a"]),
            make_pkg("c", depends_on=["b"]),
        ]
        with pytest.raises(ValueError, match="Circular dependency"):
            resolve_install_order(packages)


# ---------------------------------------------------------------------------
# Overlay plan formatting
# ---------------------------------------------------------------------------

class TestFormatOverlayPlan:

    def test_contains_header(self):
        plan = format_overlay_plan([make_pkg("test")])
        assert "OVERLAY INSTALLATION PLAN" in plan

    def test_contains_space_budget(self):
        plan = format_overlay_plan([make_pkg("test")])
        assert "Space Budget:" in plan
        assert "CramFS:" in plan
        assert "UBIFS:" in plan

    def test_contains_fits_yes(self):
        plan = format_overlay_plan([make_pkg("test", size_kb=100)])
        assert "Fits: YES" in plan

    def test_contains_fits_no(self):
        plan = format_overlay_plan(
            [make_pkg("big", OverlayPlacement.CRAMFS, 5000)]
        )
        assert "SPACE EXCEEDED" in plan

    def test_contains_install_order(self):
        plan = format_overlay_plan([
            make_pkg("b", depends_on=["a"]),
            make_pkg("a"),
        ])
        assert "Install Order:" in plan
        assert "a" in plan
        assert "b" in plan

    def test_contains_package_details(self):
        pkg = make_pkg("test", OverlayPlacement.CRAMFS, 500, 80)
        plan = format_overlay_plan([pkg])
        assert "test" in plan
        assert "cramfs" in plan
        assert "500 KB" in plan
        assert "priority=80" in plan

    def test_empty_packages(self):
        plan = format_overlay_plan([])
        assert "OVERLAY INSTALLATION PLAN" in plan
        assert "Fits: YES" in plan

    def test_circular_deps_error(self):
        packages = [
            make_pkg("a", depends_on=["b"]),
            make_pkg("b", depends_on=["a"]),
        ]
        plan = format_overlay_plan(packages)
        assert "ERROR" in plan
        assert "Circular" in plan

    def test_shows_enabled_disabled(self):
        plan = format_overlay_plan([
            make_pkg("on", enabled=True),
            make_pkg("off", enabled=False),
        ])
        assert "enabled" in plan
        assert "disabled" in plan


# ---------------------------------------------------------------------------
# Overlay validation
# ---------------------------------------------------------------------------

class TestValidateOverlayConfig:

    def test_valid_config(self):
        packages = [
            make_pkg("avahi"),
            make_pkg("shairport", depends_on=["avahi"]),
        ]
        errors = validate_overlay_config(packages)
        assert errors == []

    def test_circular_dependency(self):
        packages = [
            make_pkg("a", depends_on=["b"]),
            make_pkg("b", depends_on=["a"]),
        ]
        errors = validate_overlay_config(packages)
        assert any("Circular" in e for e in errors)

    def test_cramfs_overflow(self):
        packages = [make_pkg("big", OverlayPlacement.CRAMFS, 5000)]
        errors = validate_overlay_config(packages)
        assert any("CramFS space exceeded" in e for e in errors)

    def test_ubifs_overflow(self):
        packages = [make_pkg("big", OverlayPlacement.UBIFS, 16000)]
        errors = validate_overlay_config(packages)
        assert any("UBIFS space exceeded" in e for e in errors)

    def test_duplicate_names(self):
        packages = [make_pkg("dup"), make_pkg("dup")]
        errors = validate_overlay_config(packages)
        assert any("Duplicate" in e for e in errors)

    def test_missing_dependency(self):
        packages = [make_pkg("a", depends_on=["nonexistent"])]
        errors = validate_overlay_config(packages)
        assert any("nonexistent" in e and "not in the package list" in e
                    for e in errors)

    def test_empty_list_valid(self):
        errors = validate_overlay_config([])
        assert errors == []

    def test_multiple_errors(self):
        packages = [
            make_pkg("a", OverlayPlacement.CRAMFS, 5000, depends_on=["b"]),
            make_pkg("b", OverlayPlacement.UBIFS, 16000, depends_on=["a"]),
        ]
        errors = validate_overlay_config(packages)
        # Should have circular dep + space overflow + missing dep errors
        assert len(errors) >= 2

    def test_valid_default_packages(self):
        """The default package set (minus external deps) should have
        only warnings about missing external deps, not hard errors."""
        # Use only packages that have internal deps
        avahi = DEFAULT_PACKAGES["avahi"]
        shairport = DEFAULT_PACKAGES["shairport-sync"]
        packages = [avahi, shairport]
        errors = validate_overlay_config(packages)
        # Should be valid (avahi has no deps, shairport depends on avahi)
        assert errors == []
