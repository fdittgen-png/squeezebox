"""Tests for tools.cross_compiler module.

Tests cover:
- PackageSource and CrossCompileConfig dataclasses
- PACKAGES registry completeness
- Build script generation (shell content, flags, toolchain)
- Autotools command generation (configure/make/install)
- CMake command generation (cmake/make/install)
- Binary size estimation
- Dependency checking
- Integration config generation
- Package summary formatting
"""

import pytest

from tools.cross_compiler import (
    PackageSource,
    CrossCompileConfig,
    PACKAGES,
    generate_build_script,
    generate_autotools_commands,
    generate_cmake_commands,
    estimate_binary_size,
    check_dependencies,
    generate_integration_config,
    format_package_summary,
    _generate_make_commands,
    _DEFAULT_CONFIGURE_ARGS,
    _BINARY_SIZE_ESTIMATES,
)
from tools.toolchain import DEFAULT_TOOLCHAIN


# ---------------------------------------------------------------------------
# PackageSource dataclass
# ---------------------------------------------------------------------------

class TestPackageSource:

    def test_create_minimal(self):
        pkg = PackageSource(
            name="test", repo_url="https://example.com", version="1.0",
            branch="main", build_system="make",
        )
        assert pkg.name == "test"
        assert pkg.dependencies == []

    def test_create_with_dependencies(self):
        pkg = PackageSource(
            name="test", repo_url="https://example.com", version="1.0",
            branch="main", build_system="autotools",
            dependencies=["libfoo", "libbar"],
        )
        assert pkg.dependencies == ["libfoo", "libbar"]

    def test_build_system_field(self):
        for bs in ["autotools", "cmake", "make"]:
            pkg = PackageSource(
                name="t", repo_url="u", version="v", branch="b",
                build_system=bs,
            )
            assert pkg.build_system == bs


# ---------------------------------------------------------------------------
# CrossCompileConfig dataclass
# ---------------------------------------------------------------------------

class TestCrossCompileConfig:

    def test_defaults(self):
        pkg = PackageSource(
            name="t", repo_url="u", version="v", branch="b", build_system="make",
        )
        cfg = CrossCompileConfig(package=pkg)
        assert cfg.toolchain_prefix == ""
        assert cfg.sysroot == ""
        assert cfg.cflags == ""
        assert cfg.ldflags == ""
        assert cfg.configure_args == []
        assert cfg.make_args == []

    def test_custom_fields(self):
        pkg = PackageSource(
            name="t", repo_url="u", version="v", branch="b", build_system="make",
        )
        cfg = CrossCompileConfig(
            package=pkg,
            toolchain_prefix="arm-test-",
            sysroot="/test/sysroot",
            cflags="-O2",
            ldflags="-L/test/lib",
            configure_args=["--enable-foo"],
            make_args=["-j4"],
        )
        assert cfg.toolchain_prefix == "arm-test-"
        assert cfg.sysroot == "/test/sysroot"
        assert cfg.cflags == "-O2"
        assert cfg.configure_args == ["--enable-foo"]


# ---------------------------------------------------------------------------
# PACKAGES registry
# ---------------------------------------------------------------------------

class TestPackagesRegistry:

    def test_shairport_sync_present(self):
        assert "shairport-sync" in PACKAGES

    def test_snapclient_present(self):
        assert "snapclient" in PACKAGES

    def test_gmrender_resurrect_present(self):
        assert "gmrender-resurrect" in PACKAGES

    def test_edo_applet_present(self):
        assert "edo-applet" in PACKAGES

    def test_four_packages(self):
        assert len(PACKAGES) == 4

    def test_shairport_sync_build_system(self):
        assert PACKAGES["shairport-sync"].build_system == "autotools"

    def test_snapclient_build_system(self):
        assert PACKAGES["snapclient"].build_system == "cmake"

    def test_gmrender_build_system(self):
        assert PACKAGES["gmrender-resurrect"].build_system == "autotools"

    def test_edo_build_system(self):
        assert PACKAGES["edo-applet"].build_system == "make"

    def test_shairport_sync_repo(self):
        assert "mikebrady/shairport-sync" in PACKAGES["shairport-sync"].repo_url

    def test_snapclient_repo(self):
        assert "badaix/snapcast" in PACKAGES["snapclient"].repo_url

    def test_gmrender_repo(self):
        assert "hzeller/gmrender-resurrect" in PACKAGES["gmrender-resurrect"].repo_url

    def test_edo_repo(self):
        assert "ralph-irving" in PACKAGES["edo-applet"].repo_url

    def test_shairport_dependencies(self):
        deps = PACKAGES["shairport-sync"].dependencies
        assert "libssl" in deps
        assert "libasound" in deps
        assert "libavahi" in deps
        assert "libpopt" in deps
        assert "libconfig" in deps

    def test_snapclient_dependencies(self):
        deps = PACKAGES["snapclient"].dependencies
        assert "libasound" in deps
        assert "libflac" in deps
        assert "libvorbis" in deps
        assert "libopus" in deps
        assert "libavahi" in deps

    def test_gmrender_dependencies(self):
        deps = PACKAGES["gmrender-resurrect"].dependencies
        assert "libupnp" in deps
        assert "libasound" in deps
        assert "gstreamer" in deps

    def test_edo_no_dependencies(self):
        assert PACKAGES["edo-applet"].dependencies == []

    def test_all_have_versions(self):
        for name, pkg in PACKAGES.items():
            assert pkg.version, f"{name} missing version"

    def test_all_have_branches(self):
        for name, pkg in PACKAGES.items():
            assert pkg.branch, f"{name} missing branch"


# ---------------------------------------------------------------------------
# generate_build_script
# ---------------------------------------------------------------------------

class TestGenerateBuildScript:

    def _make_config(self, name="shairport-sync"):
        return CrossCompileConfig(package=PACKAGES[name])

    def test_contains_shebang(self):
        script = generate_build_script(self._make_config())
        assert script.startswith("#!/bin/bash")

    def test_contains_set_e(self):
        script = generate_build_script(self._make_config())
        assert "set -e" in script

    def test_contains_package_name(self):
        script = generate_build_script(self._make_config())
        assert "shairport-sync" in script

    def test_contains_repo_url(self):
        script = generate_build_script(self._make_config())
        assert "github.com/mikebrady/shairport-sync" in script

    def test_contains_git_clone(self):
        script = generate_build_script(self._make_config())
        assert "git clone" in script

    def test_contains_toolchain_prefix(self):
        script = generate_build_script(self._make_config())
        assert DEFAULT_TOOLCHAIN.prefix in script

    def test_contains_sysroot(self):
        script = generate_build_script(self._make_config())
        assert DEFAULT_TOOLCHAIN.sysroot in script

    def test_autotools_script_has_configure(self):
        script = generate_build_script(self._make_config("shairport-sync"))
        assert "./configure" in script

    def test_cmake_script_has_cmake(self):
        script = generate_build_script(self._make_config("snapclient"))
        assert "cmake" in script

    def test_make_script_has_make(self):
        script = generate_build_script(self._make_config("edo-applet"))
        assert "make" in script

    def test_ends_with_newline(self):
        script = generate_build_script(self._make_config())
        assert script.endswith("\n")

    def test_success_message(self):
        script = generate_build_script(self._make_config())
        assert "built successfully" in script

    def test_custom_toolchain_prefix(self):
        cfg = CrossCompileConfig(
            package=PACKAGES["shairport-sync"],
            toolchain_prefix="custom-prefix-",
        )
        script = generate_build_script(cfg)
        assert "custom-prefix-" in script

    def test_custom_sysroot(self):
        cfg = CrossCompileConfig(
            package=PACKAGES["shairport-sync"],
            sysroot="/custom/sysroot",
        )
        script = generate_build_script(cfg)
        assert "/custom/sysroot" in script


# ---------------------------------------------------------------------------
# generate_autotools_commands
# ---------------------------------------------------------------------------

class TestGenerateAutotoolsCommands:

    def _make_config(self, **kwargs):
        return CrossCompileConfig(
            package=PACKAGES["shairport-sync"], **kwargs
        )

    def test_returns_list(self):
        cmds = generate_autotools_commands(self._make_config())
        assert isinstance(cmds, list)

    def test_has_autoreconf(self):
        cmds = generate_autotools_commands(self._make_config())
        assert any("autoreconf" in c for c in cmds)

    def test_has_configure(self):
        cmds = generate_autotools_commands(self._make_config())
        assert any("./configure" in c for c in cmds)

    def test_has_make(self):
        cmds = generate_autotools_commands(self._make_config())
        assert any(c.startswith("make") for c in cmds)

    def test_has_make_install(self):
        cmds = generate_autotools_commands(self._make_config())
        assert any("make install" in c for c in cmds)

    def test_configure_has_host(self):
        cmds = generate_autotools_commands(self._make_config())
        configure_cmd = [c for c in cmds if "./configure" in c][0]
        assert "--host=" in configure_cmd

    def test_configure_has_cflags(self):
        cmds = generate_autotools_commands(self._make_config())
        configure_cmd = [c for c in cmds if "./configure" in c][0]
        assert "CFLAGS=" in configure_cmd

    def test_configure_has_ldflags(self):
        cmds = generate_autotools_commands(self._make_config())
        configure_cmd = [c for c in cmds if "./configure" in c][0]
        assert "LDFLAGS=" in configure_cmd

    def test_default_configure_args_shairport(self):
        cmds = generate_autotools_commands(self._make_config())
        configure_cmd = [c for c in cmds if "./configure" in c][0]
        assert "--with-alsa" in configure_cmd
        assert "--with-avahi" in configure_cmd
        assert "--with-ssl=openssl" in configure_cmd

    def test_custom_configure_args(self):
        cfg = self._make_config(configure_args=["--enable-custom"])
        cmds = generate_autotools_commands(cfg)
        configure_cmd = [c for c in cmds if "./configure" in c][0]
        assert "--enable-custom" in configure_cmd

    def test_custom_make_args(self):
        cfg = self._make_config(make_args=["-j4"])
        cmds = generate_autotools_commands(cfg)
        make_cmd = [c for c in cmds if c.startswith("make") and "install" not in c][0]
        assert "-j4" in make_cmd

    def test_install_has_destdir(self):
        cmds = generate_autotools_commands(self._make_config())
        install_cmd = [c for c in cmds if "make install" in c][0]
        assert "DESTDIR=" in install_cmd


# ---------------------------------------------------------------------------
# generate_cmake_commands
# ---------------------------------------------------------------------------

class TestGenerateCmakeCommands:

    def _make_config(self, **kwargs):
        return CrossCompileConfig(
            package=PACKAGES["snapclient"], **kwargs
        )

    def test_returns_list(self):
        cmds = generate_cmake_commands(self._make_config())
        assert isinstance(cmds, list)

    def test_has_mkdir_build(self):
        cmds = generate_cmake_commands(self._make_config())
        assert any("mkdir" in c and "build" in c for c in cmds)

    def test_has_cmake(self):
        cmds = generate_cmake_commands(self._make_config())
        assert any(c.strip().startswith("cmake") for c in cmds)

    def test_has_cmake_c_compiler(self):
        cmds = generate_cmake_commands(self._make_config())
        cmake_cmd = [c for c in cmds if c.strip().startswith("cmake")][0]
        assert "CMAKE_C_COMPILER" in cmake_cmd

    def test_has_cmake_cxx_compiler(self):
        cmds = generate_cmake_commands(self._make_config())
        cmake_cmd = [c for c in cmds if c.strip().startswith("cmake")][0]
        assert "CMAKE_CXX_COMPILER" in cmake_cmd

    def test_has_cmake_sysroot(self):
        cmds = generate_cmake_commands(self._make_config())
        cmake_cmd = [c for c in cmds if c.strip().startswith("cmake")][0]
        assert "CMAKE_SYSROOT" in cmake_cmd

    def test_has_cmake_c_flags(self):
        cmds = generate_cmake_commands(self._make_config())
        cmake_cmd = [c for c in cmds if c.strip().startswith("cmake")][0]
        assert "CMAKE_C_FLAGS" in cmake_cmd

    def test_has_cmake_cxx_flags(self):
        cmds = generate_cmake_commands(self._make_config())
        cmake_cmd = [c for c in cmds if c.strip().startswith("cmake")][0]
        assert "CMAKE_CXX_FLAGS" in cmake_cmd

    def test_default_configure_args_snapclient(self):
        cmds = generate_cmake_commands(self._make_config())
        cmake_cmd = [c for c in cmds if c.strip().startswith("cmake")][0]
        assert "BUILD_SERVER=OFF" in cmake_cmd

    def test_has_make(self):
        cmds = generate_cmake_commands(self._make_config())
        assert any(c.startswith("make") for c in cmds)

    def test_has_make_install(self):
        cmds = generate_cmake_commands(self._make_config())
        assert any("make install" in c for c in cmds)

    def test_install_has_destdir(self):
        cmds = generate_cmake_commands(self._make_config())
        install_cmd = [c for c in cmds if "make install" in c][0]
        assert "DESTDIR=" in install_cmd

    def test_custom_cmake_args(self):
        cfg = self._make_config(configure_args=["-DCUSTOM=ON"])
        cmds = generate_cmake_commands(cfg)
        cmake_cmd = [c for c in cmds if c.strip().startswith("cmake")][0]
        assert "-DCUSTOM=ON" in cmake_cmd

    def test_custom_make_args(self):
        cfg = self._make_config(make_args=["-j8"])
        cmds = generate_cmake_commands(cfg)
        make_cmd = [c for c in cmds if c.startswith("make") and "install" not in c][0]
        assert "-j8" in make_cmd


# ---------------------------------------------------------------------------
# _generate_make_commands (plain make)
# ---------------------------------------------------------------------------

class TestGenerateMakeCommands:

    def _make_config(self, **kwargs):
        return CrossCompileConfig(
            package=PACKAGES["edo-applet"], **kwargs
        )

    def test_returns_list(self):
        cmds = _generate_make_commands(self._make_config())
        assert isinstance(cmds, list)

    def test_has_make(self):
        cmds = _generate_make_commands(self._make_config())
        assert any(c.startswith("make") for c in cmds)

    def test_has_cross_compile(self):
        cmds = _generate_make_commands(self._make_config())
        assert any("CROSS_COMPILE=" in c for c in cmds)

    def test_has_cflags(self):
        cmds = _generate_make_commands(self._make_config())
        assert any("CFLAGS=" in c for c in cmds)

    def test_has_ldflags(self):
        cmds = _generate_make_commands(self._make_config())
        assert any("LDFLAGS=" in c for c in cmds)

    def test_has_install(self):
        cmds = _generate_make_commands(self._make_config())
        assert any("make install" in c for c in cmds)


# ---------------------------------------------------------------------------
# estimate_binary_size
# ---------------------------------------------------------------------------

class TestEstimateBinarySize:

    def test_shairport_sync(self):
        sizes = estimate_binary_size("shairport-sync")
        assert "binary_kb" in sizes
        assert "stripped_kb" in sizes
        assert "dependencies_kb" in sizes

    def test_snapclient(self):
        sizes = estimate_binary_size("snapclient")
        assert sizes["binary_kb"] > 0
        assert sizes["stripped_kb"] > 0

    def test_gmrender(self):
        sizes = estimate_binary_size("gmrender-resurrect")
        assert sizes["binary_kb"] > 0

    def test_edo(self):
        sizes = estimate_binary_size("edo-applet")
        assert sizes["dependencies_kb"] == 0

    def test_stripped_smaller_than_binary(self):
        for name in PACKAGES:
            sizes = estimate_binary_size(name)
            assert sizes["stripped_kb"] <= sizes["binary_kb"]

    def test_unknown_package_raises(self):
        with pytest.raises(KeyError, match="Unknown package"):
            estimate_binary_size("nonexistent-package")

    def test_returns_dict_copy(self):
        s1 = estimate_binary_size("shairport-sync")
        s2 = estimate_binary_size("shairport-sync")
        s1["binary_kb"] = 9999
        assert s2["binary_kb"] != 9999


# ---------------------------------------------------------------------------
# check_dependencies
# ---------------------------------------------------------------------------

class TestCheckDependencies:

    def test_all_present(self):
        pkg = PACKAGES["shairport-sync"]
        available = list(pkg.dependencies)
        missing = check_dependencies(pkg, available)
        assert missing == []

    def test_all_missing(self):
        pkg = PACKAGES["shairport-sync"]
        missing = check_dependencies(pkg, [])
        assert set(missing) == set(pkg.dependencies)

    def test_partial_missing(self):
        pkg = PACKAGES["shairport-sync"]
        available = ["libssl", "libasound"]
        missing = check_dependencies(pkg, available)
        assert "libssl" not in missing
        assert "libasound" not in missing
        assert "libavahi" in missing

    def test_no_deps_package(self):
        pkg = PACKAGES["edo-applet"]
        missing = check_dependencies(pkg, [])
        assert missing == []

    def test_extra_libs_ignored(self):
        pkg = PACKAGES["edo-applet"]
        missing = check_dependencies(pkg, ["libfoo", "libbar"])
        assert missing == []


# ---------------------------------------------------------------------------
# generate_integration_config
# ---------------------------------------------------------------------------

class TestGenerateIntegrationConfig:

    def test_shairport_sync(self):
        cfg = generate_integration_config(PACKAGES["shairport-sync"])
        assert cfg["service_name"] == "shairport-sync"
        assert "init_script" in cfg
        assert "alsa_config" in cfg

    def test_snapclient(self):
        cfg = generate_integration_config(PACKAGES["snapclient"])
        assert cfg["service_name"] == "snapclient"

    def test_gmrender(self):
        cfg = generate_integration_config(PACKAGES["gmrender-resurrect"])
        assert cfg["service_name"] == "upnp-renderer"

    def test_edo(self):
        cfg = generate_integration_config(PACKAGES["edo-applet"])
        assert cfg["service_name"] == "edo-applet"

    def test_init_script_paths(self):
        for name in PACKAGES:
            cfg = generate_integration_config(PACKAGES[name])
            assert cfg["init_script"].startswith("/etc/init.d/")

    def test_unknown_package_raises(self):
        unknown = PackageSource(
            name="unknown", repo_url="u", version="v", branch="b",
            build_system="make",
        )
        with pytest.raises(KeyError, match="Unknown package"):
            generate_integration_config(unknown)

    def test_returns_dict_copy(self):
        c1 = generate_integration_config(PACKAGES["shairport-sync"])
        c2 = generate_integration_config(PACKAGES["shairport-sync"])
        c1["service_name"] = "modified"
        assert c2["service_name"] != "modified"


# ---------------------------------------------------------------------------
# format_package_summary
# ---------------------------------------------------------------------------

class TestFormatPackageSummary:

    def test_returns_string(self):
        result = format_package_summary(PACKAGES)
        assert isinstance(result, str)

    def test_contains_header(self):
        result = format_package_summary(PACKAGES)
        assert "Package" in result
        assert "Version" in result

    def test_contains_separator(self):
        result = format_package_summary(PACKAGES)
        assert "---" in result

    def test_contains_all_packages(self):
        result = format_package_summary(PACKAGES)
        for name in PACKAGES:
            assert name in result

    def test_contains_versions(self):
        result = format_package_summary(PACKAGES)
        for pkg in PACKAGES.values():
            assert pkg.version in result

    def test_contains_build_systems(self):
        result = format_package_summary(PACKAGES)
        assert "autotools" in result
        assert "cmake" in result
        assert "make" in result

    def test_empty_dict(self):
        result = format_package_summary({})
        assert "Package" in result  # header still present

    def test_no_deps_shows_none(self):
        single = {"edo-applet": PACKAGES["edo-applet"]}
        result = format_package_summary(single)
        assert "(none)" in result
