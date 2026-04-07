"""Tests for tools.service_manager module.

Tests cover:
- Service state enum
- Service configuration dataclass
- Default services configuration
- Dependency resolution (topological sort)
- Circular dependency detection
- Memory budget checking
- Init script generation
- Watchdog script generation
- Service status formatting
- Dependency validation
"""

import pytest

from tools.service_manager import (
    ServiceState,
    ServiceConfig,
    DEFAULT_SERVICES,
    resolve_start_order,
    resolve_stop_order,
    generate_init_script,
    generate_watchdog_script,
    check_memory_budget,
    format_service_status,
    validate_dependencies,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def make_service(name, depends_on=None, memory_limit_mb=10, priority=50,
                 enabled=True, auto_restart=True):
    return ServiceConfig(
        name=name,
        binary_path=f"/usr/bin/{name}",
        init_script=f"/etc/init.d/{name}",
        depends_on=depends_on or [],
        memory_limit_mb=memory_limit_mb,
        priority=priority,
        enabled=enabled,
        auto_restart=auto_restart,
    )


# ---------------------------------------------------------------------------
# ServiceState
# ---------------------------------------------------------------------------

class TestServiceState:

    def test_all_states(self):
        assert ServiceState.RUNNING.value == "running"
        assert ServiceState.STOPPED.value == "stopped"
        assert ServiceState.DISABLED.value == "disabled"
        assert ServiceState.FAILED.value == "failed"
        assert ServiceState.UNKNOWN.value == "unknown"


# ---------------------------------------------------------------------------
# ServiceConfig
# ---------------------------------------------------------------------------

class TestServiceConfig:

    def test_defaults(self):
        svc = ServiceConfig(
            name="test",
            binary_path="/usr/bin/test",
            init_script="/etc/init.d/test",
        )
        assert svc.depends_on == []
        assert svc.memory_limit_mb == 10
        assert svc.priority == 50
        assert svc.enabled is True
        assert svc.auto_restart is True

    def test_custom_values(self):
        svc = make_service("custom", depends_on=["dep1"], memory_limit_mb=64,
                           priority=1, enabled=False, auto_restart=False)
        assert svc.depends_on == ["dep1"]
        assert svc.memory_limit_mb == 64
        assert svc.priority == 1
        assert svc.enabled is False
        assert svc.auto_restart is False


# ---------------------------------------------------------------------------
# DEFAULT_SERVICES
# ---------------------------------------------------------------------------

class TestDefaultServices:

    def test_all_services_present(self):
        expected = {"squeezeplay", "shairport-sync", "bluos-facade",
                    "snapclient", "upnp-renderer", "avahi-daemon", "dropbear"}
        assert set(DEFAULT_SERVICES.keys()) == expected

    def test_squeezeplay_memory(self):
        assert DEFAULT_SERVICES["squeezeplay"].memory_limit_mb == 40

    def test_shairport_memory(self):
        assert DEFAULT_SERVICES["shairport-sync"].memory_limit_mb == 15

    def test_bluos_memory(self):
        assert DEFAULT_SERVICES["bluos-facade"].memory_limit_mb == 10

    def test_snapclient_memory(self):
        assert DEFAULT_SERVICES["snapclient"].memory_limit_mb == 10

    def test_upnp_memory(self):
        assert DEFAULT_SERVICES["upnp-renderer"].memory_limit_mb == 10

    def test_bluos_depends_on_avahi_and_squeezeplay(self):
        deps = DEFAULT_SERVICES["bluos-facade"].depends_on
        assert "avahi-daemon" in deps
        assert "squeezeplay" in deps

    def test_shairport_depends_on_avahi(self):
        assert "avahi-daemon" in DEFAULT_SERVICES["shairport-sync"].depends_on

    def test_dropbear_no_auto_restart(self):
        assert DEFAULT_SERVICES["dropbear"].auto_restart is False

    def test_all_enabled(self):
        for svc in DEFAULT_SERVICES.values():
            assert svc.enabled is True


# ---------------------------------------------------------------------------
# resolve_start_order
# ---------------------------------------------------------------------------

class TestResolveStartOrder:

    def test_no_dependencies(self):
        services = [make_service("a"), make_service("b"), make_service("c")]
        order = resolve_start_order(services)
        assert len(order) == 3

    def test_simple_dependency(self):
        a = make_service("a")
        b = make_service("b", depends_on=["a"])
        order = resolve_start_order([b, a])
        names = [s.name for s in order]
        assert names.index("a") < names.index("b")

    def test_chain_dependency(self):
        a = make_service("a")
        b = make_service("b", depends_on=["a"])
        c = make_service("c", depends_on=["b"])
        order = resolve_start_order([c, b, a])
        names = [s.name for s in order]
        assert names == ["a", "b", "c"]

    def test_diamond_dependency(self):
        a = make_service("a")
        b = make_service("b", depends_on=["a"])
        c = make_service("c", depends_on=["a"])
        d = make_service("d", depends_on=["b", "c"])
        order = resolve_start_order([d, c, b, a])
        names = [s.name for s in order]
        assert names.index("a") < names.index("b")
        assert names.index("a") < names.index("c")
        assert names.index("b") < names.index("d")
        assert names.index("c") < names.index("d")

    def test_circular_dependency_raises(self):
        a = make_service("a", depends_on=["b"])
        b = make_service("b", depends_on=["a"])
        with pytest.raises(ValueError, match="Circular dependency"):
            resolve_start_order([a, b])

    def test_external_dependency_ignored(self):
        """Dependencies on services not in the list are ignored."""
        a = make_service("a", depends_on=["nonexistent"])
        order = resolve_start_order([a])
        assert len(order) == 1
        assert order[0].name == "a"

    def test_default_services_order(self):
        services = list(DEFAULT_SERVICES.values())
        order = resolve_start_order(services)
        names = [s.name for s in order]
        # avahi-daemon must come before shairport-sync and bluos-facade
        assert names.index("avahi-daemon") < names.index("shairport-sync")
        assert names.index("avahi-daemon") < names.index("bluos-facade")
        # squeezeplay must come before bluos-facade
        assert names.index("squeezeplay") < names.index("bluos-facade")


# ---------------------------------------------------------------------------
# resolve_stop_order
# ---------------------------------------------------------------------------

class TestResolveStopOrder:

    def test_reverse_of_start(self):
        a = make_service("a")
        b = make_service("b", depends_on=["a"])
        start = resolve_start_order([b, a])
        stop = resolve_stop_order([b, a])
        assert [s.name for s in stop] == list(reversed([s.name for s in start]))

    def test_dependents_stop_first(self):
        a = make_service("a")
        b = make_service("b", depends_on=["a"])
        stop = resolve_stop_order([a, b])
        names = [s.name for s in stop]
        assert names.index("b") < names.index("a")


# ---------------------------------------------------------------------------
# generate_init_script
# ---------------------------------------------------------------------------

class TestGenerateInitScript:

    def test_contains_shebang(self):
        config = make_service("test-svc")
        script = generate_init_script(config)
        assert script.startswith("#!/bin/sh\n")

    def test_contains_service_name(self):
        config = make_service("squeezeplay")
        script = generate_init_script(config)
        assert 'NAME="squeezeplay"' in script

    def test_contains_binary_path(self):
        config = make_service("squeezeplay")
        script = generate_init_script(config)
        assert 'BINARY="/usr/bin/squeezeplay"' in script

    def test_contains_start_stop_restart_status(self):
        config = make_service("test")
        script = generate_init_script(config)
        assert "start()" in script
        assert "stop()" in script
        assert "restart()" in script
        assert "status()" in script

    def test_contains_memory_limit(self):
        config = make_service("test", memory_limit_mb=40)
        script = generate_init_script(config)
        assert "ulimit -v $((40 * 1024))" in script

    def test_contains_case_statement(self):
        config = make_service("test")
        script = generate_init_script(config)
        assert 'case "$1" in' in script
        assert "start)   start ;;" in script
        assert "stop)    stop ;;" in script


# ---------------------------------------------------------------------------
# generate_watchdog_script
# ---------------------------------------------------------------------------

class TestGenerateWatchdogScript:

    def test_contains_shebang(self):
        services = [make_service("test")]
        script = generate_watchdog_script(services)
        assert script.startswith("#!/bin/sh\n")

    def test_monitors_auto_restart_services(self):
        services = [
            make_service("svc1", auto_restart=True),
            make_service("svc2", auto_restart=False),
        ]
        script = generate_watchdog_script(services)
        assert "svc1" in script
        assert "svc2" not in script.split("check_service")[1]  # svc2 not checked

    def test_monitors_enabled_services_only(self):
        services = [
            make_service("enabled-svc", enabled=True, auto_restart=True),
            make_service("disabled-svc", enabled=False, auto_restart=True),
        ]
        script = generate_watchdog_script(services)
        assert "enabled-svc" in script
        # disabled-svc should not appear in the monitoring section
        parts = script.split("check_service")
        # First part is the function definition, rest are calls
        monitoring_section = "".join(parts[2:]) if len(parts) > 2 else ""
        assert "disabled-svc" not in monitoring_section

    def test_empty_services(self):
        script = generate_watchdog_script([])
        assert "#!/bin/sh" in script
        assert "check_service" in script  # Function still defined

    def test_restart_command(self):
        services = [make_service("squeezeplay")]
        script = generate_watchdog_script(services)
        assert "/etc/init.d/squeezeplay restart" in script


# ---------------------------------------------------------------------------
# check_memory_budget
# ---------------------------------------------------------------------------

class TestCheckMemoryBudget:

    def test_fits_within_budget(self):
        services = [make_service("a", memory_limit_mb=10)]
        fits, breakdown, headroom = check_memory_budget(services)
        assert fits is True
        assert breakdown == {"a": 10}
        assert headroom == 128 - 30 - 10  # 88

    def test_does_not_fit(self):
        services = [make_service("big", memory_limit_mb=200)]
        fits, breakdown, headroom = check_memory_budget(services)
        assert fits is False
        assert headroom < 0

    def test_exact_fit(self):
        # 128 - 30 = 98 available
        services = [make_service("exact", memory_limit_mb=98)]
        fits, breakdown, headroom = check_memory_budget(services)
        assert fits is True
        assert headroom == 0

    def test_multiple_services(self):
        services = [
            make_service("a", memory_limit_mb=30),
            make_service("b", memory_limit_mb=30),
            make_service("c", memory_limit_mb=30),
        ]
        fits, breakdown, headroom = check_memory_budget(services)
        assert fits is True
        assert headroom == 128 - 30 - 90  # 8

    def test_disabled_services_excluded(self):
        services = [
            make_service("enabled", memory_limit_mb=50, enabled=True),
            make_service("disabled", memory_limit_mb=50, enabled=False),
        ]
        fits, breakdown, headroom = check_memory_budget(services)
        assert "disabled" not in breakdown
        assert fits is True
        assert headroom == 128 - 30 - 50  # 48

    def test_custom_total_ram(self):
        services = [make_service("a", memory_limit_mb=10)]
        fits, breakdown, headroom = check_memory_budget(services, total_ram_mb=64)
        # 64 - 30 = 34 available
        assert headroom == 24

    def test_default_services_fit(self):
        services = list(DEFAULT_SERVICES.values())
        fits, breakdown, headroom = check_memory_budget(services)
        assert fits is True
        total = sum(breakdown.values())
        # 40+15+10+10+10+5+3 = 93, available = 98
        assert total == 93
        assert headroom == 5

    def test_empty_services(self):
        fits, breakdown, headroom = check_memory_budget([])
        assert fits is True
        assert breakdown == {}
        assert headroom == 98


# ---------------------------------------------------------------------------
# format_service_status
# ---------------------------------------------------------------------------

class TestFormatServiceStatus:

    def test_single_service(self):
        svc = make_service("test-svc")
        table = format_service_status([(svc, ServiceState.RUNNING)])
        assert "test-svc" in table
        assert "running" in table

    def test_multiple_services(self):
        services = [
            (make_service("svc1"), ServiceState.RUNNING),
            (make_service("svc2"), ServiceState.STOPPED),
            (make_service("svc3"), ServiceState.FAILED),
        ]
        table = format_service_status(services)
        assert "svc1" in table
        assert "svc2" in table
        assert "svc3" in table
        assert "running" in table
        assert "stopped" in table
        assert "failed" in table

    def test_contains_header(self):
        table = format_service_status([])
        assert "Service" in table
        assert "State" in table
        assert "Memory" in table

    def test_auto_restart_shown(self):
        svc_yes = make_service("auto", auto_restart=True)
        svc_no = make_service("manual", auto_restart=False)
        table = format_service_status([
            (svc_yes, ServiceState.RUNNING),
            (svc_no, ServiceState.RUNNING),
        ])
        assert "yes" in table
        assert "no" in table

    def test_empty_list(self):
        table = format_service_status([])
        assert "Service" in table
        # Just header and separator


# ---------------------------------------------------------------------------
# validate_dependencies
# ---------------------------------------------------------------------------

class TestValidateDependencies:

    def test_valid_no_deps(self):
        services = [make_service("a"), make_service("b")]
        result = validate_dependencies(services)
        assert result["valid"] is True
        assert result["circular"] == []
        assert result["missing"] == {}

    def test_valid_with_deps(self):
        a = make_service("a")
        b = make_service("b", depends_on=["a"])
        result = validate_dependencies([a, b])
        assert result["valid"] is True

    def test_missing_dependency(self):
        a = make_service("a", depends_on=["nonexistent"])
        result = validate_dependencies([a])
        assert result["valid"] is False
        assert "a" in result["missing"]
        assert "nonexistent" in result["missing"]["a"]

    def test_circular_dependency(self):
        a = make_service("a", depends_on=["b"])
        b = make_service("b", depends_on=["a"])
        result = validate_dependencies([a, b])
        assert result["valid"] is False
        assert len(result["circular"]) > 0

    def test_self_dependency(self):
        a = make_service("a", depends_on=["a"])
        result = validate_dependencies([a])
        assert result["valid"] is False
        assert len(result["circular"]) > 0

    def test_default_services_valid(self):
        services = list(DEFAULT_SERVICES.values())
        result = validate_dependencies(services)
        assert result["valid"] is True
        assert result["circular"] == []
        assert result["missing"] == {}

    def test_multiple_missing(self):
        a = make_service("a", depends_on=["x", "y"])
        result = validate_dependencies([a])
        assert result["valid"] is False
        assert set(result["missing"]["a"]) == {"x", "y"}

    def test_three_way_cycle(self):
        a = make_service("a", depends_on=["c"])
        b = make_service("b", depends_on=["a"])
        c = make_service("c", depends_on=["b"])
        result = validate_dependencies([a, b, c])
        assert result["valid"] is False
        assert len(result["circular"]) > 0
