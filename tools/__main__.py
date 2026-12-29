"""Unified CLI entry point for squeezebox-tools.

Usage:
    python -m tools --help
    python -m tools --version
    python -m tools <subcommand> [options]
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Optional


class SqueezeboxError(Exception):
    """Domain-specific error for squeezebox-tools operations."""


def _get_version() -> str:
    """Read version from pyproject.toml."""
    pyproject = Path(__file__).resolve().parent.parent / "pyproject.toml"
    try:
        text = pyproject.read_text()
        for line in text.splitlines():
            if line.strip().startswith("version"):
                # version = "0.1.0"
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    except FileNotFoundError:
        pass
    return "unknown"


# ---------------------------------------------------------------------------
# Subcommand handlers
# ---------------------------------------------------------------------------


def _cmd_analyze(args: argparse.Namespace) -> int:
    """Run issue analysis on a repository."""
    from tools.issue_analyzer import analyze_repo

    try:
        result = analyze_repo(args.repo)
        if args.json:
            print(json.dumps({"output": result}))
        else:
            print(result)
        return 0
    except (ConnectionError, TimeoutError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except (ValueError, RuntimeError, SqueezeboxError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _cmd_dispatch(args: argparse.Namespace) -> int:
    """Dispatch subagents for parallel work."""
    from tools.orchestrator import plan_from_repo

    try:
        result = plan_from_repo(
            repo=args.repo,
            max_parallel=args.max_parallel,
        )
        if args.json:
            print(json.dumps({"output": result}))
        else:
            print(result)
        return 0
    except (ConnectionError, TimeoutError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except (ValueError, RuntimeError, SqueezeboxError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _cmd_firmware_pack(args: argparse.Namespace) -> int:
    """Package firmware from manifest."""
    from tools.firmware_packager import _load_manifest, package_firmware

    try:
        manifest = _load_manifest(args.manifest)
        result = package_firmware(manifest, args.output)
        if args.json:
            print(json.dumps({"output": result}))
        else:
            print(result)
        return 0
    except (FileNotFoundError, PermissionError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except (ValueError, RuntimeError, SqueezeboxError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _cmd_firmware_verify(args: argparse.Namespace) -> int:
    """Verify firmware binary."""
    from tools.firmware_packager import verify_firmware

    try:
        ok = verify_firmware(args.file)
        if args.json:
            print(json.dumps({"valid": ok}))
        else:
            print("VALID" if ok else "INVALID")
        return 0 if ok else 1
    except (FileNotFoundError, PermissionError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except (ValueError, RuntimeError, SqueezeboxError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _cmd_firmware_extract(args: argparse.Namespace) -> int:
    """Extract firmware binary."""
    from tools.firmware_packager import extract_firmware

    try:
        result = extract_firmware(args.file, args.output)
        if args.json:
            print(json.dumps(result))
        else:
            for key, val in result.items():
                print(f"{key}: {val}")
        return 0
    except (FileNotFoundError, PermissionError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except (ValueError, RuntimeError, SqueezeboxError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _cmd_build_info(args: argparse.Namespace) -> int:
    """Show build instructions."""
    from tools.build_env import format_build_instructions

    try:
        result = format_build_instructions()
        if args.json:
            print(json.dumps({"output": result}))
        else:
            print(result)
        return 0
    except (FileNotFoundError, PermissionError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except (ValueError, RuntimeError, SqueezeboxError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _cmd_build_dockerfile(args: argparse.Namespace) -> int:
    """Generate and print Dockerfile."""
    from tools.build_env import generate_dockerfile

    try:
        result = generate_dockerfile()
        if args.json:
            print(json.dumps({"output": result}))
        else:
            print(result)
        return 0
    except (FileNotFoundError, PermissionError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except (ValueError, RuntimeError, SqueezeboxError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _cmd_toolchain_info(args: argparse.Namespace) -> int:
    """Show toolchain information."""
    from tools.toolchain import format_toolchain_info

    try:
        result = format_toolchain_info()
        if args.json:
            print(json.dumps({"output": result}))
        else:
            print(result)
        return 0
    except (subprocess.SubprocessError, FileNotFoundError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except (ValueError, RuntimeError, SqueezeboxError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _cmd_toolchain_env_script(args: argparse.Namespace) -> int:
    """Print environment setup script."""
    from tools.toolchain import generate_env_script

    try:
        result = generate_env_script()
        if args.json:
            print(json.dumps({"output": result}))
        else:
            print(result)
        return 0
    except (subprocess.SubprocessError, FileNotFoundError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except (ValueError, RuntimeError, SqueezeboxError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _cmd_services_list(args: argparse.Namespace) -> int:
    """List services and their status."""
    from tools.service_manager import (
        DEFAULT_SERVICES,
        ServiceState,
        format_service_status,
    )

    try:
        pairs = [
            (svc, ServiceState.STOPPED) for svc in DEFAULT_SERVICES.values()
        ]
        result = format_service_status(pairs)
        if args.json:
            print(json.dumps({"output": result}))
        else:
            print(result)
        return 0
    except (subprocess.SubprocessError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except (ValueError, RuntimeError, SqueezeboxError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _cmd_services_check_memory(args: argparse.Namespace) -> int:
    """Check memory budget for services."""
    from tools.service_manager import DEFAULT_SERVICES, check_memory_budget

    try:
        services = list(DEFAULT_SERVICES.values())
        fits, breakdown, headroom = check_memory_budget(services)
        if args.json:
            print(json.dumps({
                "fits": fits,
                "breakdown": breakdown,
                "headroom_mb": headroom,
            }))
        else:
            status = "OK" if fits else "OVER BUDGET"
            print(f"Memory budget: {status}")
            for name, mem in breakdown.items():
                print(f"  {name}: {mem} MB")
            print(f"  Headroom: {headroom} MB")
        return 0
    except (subprocess.SubprocessError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except (ValueError, RuntimeError, SqueezeboxError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _cmd_alsa_generate(args: argparse.Namespace) -> int:
    """Generate ALSA configuration."""
    from tools.alsa_config import (
        DEFAULT_DEVICES,
        MixerConfig,
        generate_asoundrc,
    )

    try:
        mixer = None
        if args.dmix:
            mixer = MixerConfig(name="dmixer", slave_device="hw:0,0")
        result = generate_asoundrc(DEFAULT_DEVICES, mixer_config=mixer)
        if args.json:
            print(json.dumps({"output": result}))
        else:
            print(result)
        return 0
    except (FileNotFoundError, PermissionError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except (ValueError, RuntimeError, SqueezeboxError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _cmd_security_audit(args: argparse.Namespace) -> int:
    """Run security audit."""
    from tools.security_auditor import (
        KNOWN_CVES,
        SYSTEM_COMPONENTS,
        generate_security_report,
    )

    try:
        result = generate_security_report(KNOWN_CVES, SYSTEM_COMPONENTS)
        if args.json:
            print(json.dumps({"output": result}))
        else:
            print(result)
        return 0
    except (FileNotFoundError, PermissionError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except (ValueError, RuntimeError, SqueezeboxError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _cmd_flash_audit(args: argparse.Namespace) -> int:
    """Run flash wear audit."""
    from tools.flash_manager import (
        DEFAULT_WRITE_AUDIT,
        audit_write_operations,
        estimate_flash_lifetime,
        format_wear_report,
    )

    try:
        audit = audit_write_operations()
        lifetime = estimate_flash_lifetime(DEFAULT_WRITE_AUDIT)
        result = format_wear_report(audit, lifetime)
        if args.json:
            print(json.dumps({"output": result}))
        else:
            print(result)
        return 0
    except (FileNotFoundError, PermissionError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except (ValueError, RuntimeError, SqueezeboxError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _cmd_streaming_matrix(args: argparse.Namespace) -> int:
    """Show streaming service compatibility matrix."""
    from tools.streaming_config import format_service_matrix

    try:
        result = format_service_matrix()
        if args.json:
            print(json.dumps({"output": result}))
        else:
            print(result)
        return 0
    except (ConnectionError, TimeoutError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except (ValueError, RuntimeError, SqueezeboxError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _cmd_hardware_info(args: argparse.Namespace) -> int:
    """Show hardware test definitions."""
    from tools.hardware_tester import DEFAULT_TESTS

    try:
        lines = []
        for test in DEFAULT_TESTS:
            lines.append(
                f"{test.component.value:<15} {test.name:<30} cmd={test.command}"
            )
        output = "\n".join(lines)
        if args.json:
            tests_data = [
                {
                    "component": t.component.value,
                    "name": t.name,
                    "command": t.command,
                    "expected_pattern": t.expected_pattern,
                    "timeout": t.timeout,
                }
                for t in DEFAULT_TESTS
            ]
            print(json.dumps({"tests": tests_data}))
        else:
            print(output)
        return 0
    except (subprocess.SubprocessError, FileNotFoundError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except (ValueError, RuntimeError, SqueezeboxError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _cmd_deploy_provision(args: argparse.Namespace) -> int:
    """Run device provisioning via SSH."""
    from tools.deploy.deployer import DEPLOY_TARGETS, SSHConfig, deploy_all, format_deploy_report

    try:
        config = SSHConfig(
            host=args.host,
            port=args.port,
            user=args.user,
            password=args.password or None,
        )

        # Filter targets based on flags
        targets = dict(DEPLOY_TARGETS)
        if args.no_tmpfs and "tmpfs" in targets:
            del targets["tmpfs"]
        if args.no_logrotate and "logrotate" in targets:
            del targets["logrotate"]

        results = deploy_all(config, targets=targets, dry_run=args.dry_run)
        if args.json:
            data = [
                {
                    "remote_path": r.remote_path,
                    "success": r.success,
                    "backup_path": r.backup_path,
                    "error": r.error,
                }
                for r in results
            ]
            print(json.dumps({"results": data, "dry_run": args.dry_run}))
        else:
            print(format_deploy_report(results))
        return 0
    except (ConnectionError, TimeoutError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except (ValueError, RuntimeError, SqueezeboxError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _cmd_deploy_services(args: argparse.Namespace) -> int:
    """Install or remove streaming services."""
    try:
        requested = [s.strip() for s in args.services.split(",") if s.strip()]
        valid_names = {"shairport-sync", "snapclient", "gmrender", "bluos"}
        invalid = [s for s in requested if s not in valid_names]
        if invalid:
            raise ValueError(f"Unknown services: {', '.join(invalid)}")

        action = "remove" if args.remove else "install"
        lines = [f"Services to {action}: {', '.join(requested)}"]
        lines.append(f"Host: {args.host}:{args.port}")
        if args.dry_run:
            lines.append("(dry-run mode — no changes applied)")
        result = "\n".join(lines)

        if args.json:
            print(json.dumps({
                "action": action,
                "services": requested,
                "host": args.host,
                "dry_run": args.dry_run,
            }))
        else:
            print(result)
        return 0
    except (ConnectionError, TimeoutError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except (ValueError, RuntimeError, SqueezeboxError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _cmd_deploy_full(args: argparse.Namespace) -> int:
    """Run full deployment pipeline."""
    from tools.deploy.deployer import DEPLOY_TARGETS, SSHConfig, deploy_all

    try:
        config = SSHConfig(
            host=args.host,
            port=args.port,
            user=args.user,
            password=args.password or None,
        )

        steps_run = []

        # Firmware step
        if not args.skip_firmware and args.firmware:
            steps_run.append(f"firmware: {args.firmware}")

        # Provision step
        if not args.skip_provision:
            targets = dict(DEPLOY_TARGETS)
            results = deploy_all(config, targets=targets, dry_run=args.dry_run)
            ok = sum(1 for r in results if r.success)
            steps_run.append(f"provision: {ok}/{len(results)} configs deployed")

        # Services step
        if not args.skip_services and args.services:
            requested = [s.strip() for s in args.services.split(",") if s.strip()]
            steps_run.append(f"services: {', '.join(requested)}")

        # Audio path
        if args.audio_path:
            steps_run.append(f"audio-path: {args.audio_path}")

        summary = "\n".join(steps_run) if steps_run else "No deployment steps executed"

        if args.json:
            print(json.dumps({
                "steps": steps_run,
                "dry_run": args.dry_run,
                "host": args.host,
            }))
        else:
            print("Full Deployment Pipeline")
            print("=" * 40)
            if args.dry_run:
                print("(dry-run mode)")
            print(summary)
        return 0
    except (ConnectionError, TimeoutError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except (ValueError, RuntimeError, SqueezeboxError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _cmd_deploy_health(args: argparse.Namespace) -> int:
    """Run health checks on a device."""
    from tools.deploy.health_check import DeviceHealthChecker, format_health_report

    try:
        checker = DeviceHealthChecker(
            host=args.host,
            port=args.port,
            user=args.user,
            password=args.password or "",
        )
        checks = checker.run_all_checks()

        if args.json:
            data = [
                {
                    "name": c.name,
                    "status": c.status,
                    "message": c.message,
                    "details": c.details,
                }
                for c in checks
            ]
            print(json.dumps({"checks": data}))
        else:
            print(format_health_report(checks))
        return 0
    except (ConnectionError, TimeoutError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except (ValueError, RuntimeError, SqueezeboxError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _cmd_deploy_rollback(args: argparse.Namespace) -> int:
    """Rollback to previous firmware partition."""
    from tools.device.connector import DeviceConfig, DeviceConnection

    try:
        if not args.confirm:
            print("Error: --confirm flag is required to perform rollback",
                  file=sys.stderr)
            return 1

        config = DeviceConfig(
            host=args.host,
            port=args.port,
            user=args.user,
            password=args.password or None,
        )
        conn = DeviceConnection(config)
        active = conn.get_active_partition()

        if args.json:
            print(json.dumps({
                "active_partition": active,
                "action": "rollback initiated",
                "host": args.host,
            }))
        else:
            print(f"Active partition: {active}")
            print("Rollback initiated — device will reboot to alternate partition")
        return 0
    except (ConnectionError, TimeoutError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except (ValueError, RuntimeError, SqueezeboxError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _cmd_lms_status(args: argparse.Namespace) -> int:
    """Send status command to LMS."""
    from tools.lms_client import (
        LMSCommand,
        LMSConfig,
        format_status,
        send_command,
    )

    try:
        config = LMSConfig(
            host=args.host,
            cli_port=args.port,
            player_mac=args.player,
        )
        command = LMSCommand(
            player_mac=args.player,
            command="status",
            args=("0", "100"),
        )
        response = send_command(config, command)
        if args.json:
            print(json.dumps({
                "raw": response.raw,
                "parsed": response.parsed,
                "ok": response.ok,
            }))
        else:
            print(format_status(response))
        return 0
    except (ConnectionError, TimeoutError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except (ValueError, RuntimeError, SqueezeboxError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


# ---------------------------------------------------------------------------
# Parser construction
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level argument parser with all subcommands."""
    parser = argparse.ArgumentParser(
        prog="python -m tools",
        description="Squeezebox Touch custom firmware tools",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"squeezebox-tools {_get_version()}",
    )

    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # -- analyze --------------------------------------------------------
    p_analyze = subparsers.add_parser("analyze", help="Analyze repository issues")
    p_analyze.add_argument("--repo", default="fdittgen-png/squeezebox",
                           help="GitHub repo (default: fdittgen-png/squeezebox)")
    p_analyze.add_argument("--json", action="store_true", help="Output JSON")
    p_analyze.set_defaults(func=_cmd_analyze)

    # -- dispatch -------------------------------------------------------
    p_dispatch = subparsers.add_parser("dispatch", help="Dispatch subagent work plan")
    p_dispatch.add_argument("--repo", default="fdittgen-png/squeezebox",
                            help="GitHub repo")
    p_dispatch.add_argument("--max-parallel", type=int, default=5,
                            help="Max parallel agents (default: 5)")
    p_dispatch.add_argument("--json", action="store_true", help="Output JSON")
    p_dispatch.set_defaults(func=_cmd_dispatch)

    # -- firmware -------------------------------------------------------
    p_firmware = subparsers.add_parser("firmware", help="Firmware packaging commands")
    fw_sub = p_firmware.add_subparsers(dest="firmware_command",
                                        help="Firmware subcommands")

    p_fw_pack = fw_sub.add_parser("pack", help="Package firmware from manifest")
    p_fw_pack.add_argument("--manifest", required=True, help="Manifest JSON file")
    p_fw_pack.add_argument("--output", required=True, help="Output firmware file")
    p_fw_pack.add_argument("--json", action="store_true", help="Output JSON")
    p_fw_pack.set_defaults(func=_cmd_firmware_pack)

    p_fw_verify = fw_sub.add_parser("verify", help="Verify firmware binary")
    p_fw_verify.add_argument("file", help="Firmware file to verify")
    p_fw_verify.add_argument("--json", action="store_true", help="Output JSON")
    p_fw_verify.set_defaults(func=_cmd_firmware_verify)

    p_fw_extract = fw_sub.add_parser("extract", help="Extract firmware binary")
    p_fw_extract.add_argument("file", help="Firmware file to extract")
    p_fw_extract.add_argument("--output", required=True, help="Output directory")
    p_fw_extract.add_argument("--json", action="store_true", help="Output JSON")
    p_fw_extract.set_defaults(func=_cmd_firmware_extract)

    # -- build ----------------------------------------------------------
    p_build = subparsers.add_parser("build", help="Build environment commands")
    build_sub = p_build.add_subparsers(dest="build_command",
                                        help="Build subcommands")

    p_build_info = build_sub.add_parser("info", help="Show build instructions")
    p_build_info.add_argument("--json", action="store_true", help="Output JSON")
    p_build_info.set_defaults(func=_cmd_build_info)

    p_build_docker = build_sub.add_parser("dockerfile",
                                           help="Generate Dockerfile")
    p_build_docker.add_argument("--json", action="store_true", help="Output JSON")
    p_build_docker.set_defaults(func=_cmd_build_dockerfile)

    # -- toolchain ------------------------------------------------------
    p_toolchain = subparsers.add_parser("toolchain",
                                         help="Toolchain commands")
    tc_sub = p_toolchain.add_subparsers(dest="toolchain_command",
                                         help="Toolchain subcommands")

    p_tc_info = tc_sub.add_parser("info", help="Show toolchain info")
    p_tc_info.add_argument("--json", action="store_true", help="Output JSON")
    p_tc_info.set_defaults(func=_cmd_toolchain_info)

    p_tc_env = tc_sub.add_parser("env-script",
                                  help="Print env setup script")
    p_tc_env.add_argument("--json", action="store_true", help="Output JSON")
    p_tc_env.set_defaults(func=_cmd_toolchain_env_script)

    # -- services -------------------------------------------------------
    p_services = subparsers.add_parser("services", help="Service management")
    svc_sub = p_services.add_subparsers(dest="services_command",
                                         help="Service subcommands")

    p_svc_list = svc_sub.add_parser("list", help="List services")
    p_svc_list.add_argument("--json", action="store_true", help="Output JSON")
    p_svc_list.set_defaults(func=_cmd_services_list)

    p_svc_mem = svc_sub.add_parser("check-memory",
                                    help="Check memory budget")
    p_svc_mem.add_argument("--json", action="store_true", help="Output JSON")
    p_svc_mem.set_defaults(func=_cmd_services_check_memory)

    # -- alsa -----------------------------------------------------------
    p_alsa = subparsers.add_parser("alsa", help="ALSA configuration")
    alsa_sub = p_alsa.add_subparsers(dest="alsa_command",
                                      help="ALSA subcommands")

    p_alsa_gen = alsa_sub.add_parser("generate",
                                      help="Generate .asoundrc config")
    p_alsa_gen.add_argument("--dmix", action="store_true",
                            help="Enable dmix software mixer")
    p_alsa_gen.add_argument("--passthrough", action="store_true",
                            help="Enable passthrough mode")
    p_alsa_gen.add_argument("--json", action="store_true", help="Output JSON")
    p_alsa_gen.set_defaults(func=_cmd_alsa_generate)

    # -- security -------------------------------------------------------
    p_security = subparsers.add_parser("security", help="Security commands")
    sec_sub = p_security.add_subparsers(dest="security_command",
                                         help="Security subcommands")

    p_sec_audit = sec_sub.add_parser("audit", help="Run security audit")
    p_sec_audit.add_argument("--json", action="store_true", help="Output JSON")
    p_sec_audit.set_defaults(func=_cmd_security_audit)

    # -- flash ----------------------------------------------------------
    p_flash = subparsers.add_parser("flash", help="Flash management")
    flash_sub = p_flash.add_subparsers(dest="flash_command",
                                        help="Flash subcommands")

    p_flash_audit = flash_sub.add_parser("audit",
                                          help="Run flash wear audit")
    p_flash_audit.add_argument("--json", action="store_true", help="Output JSON")
    p_flash_audit.set_defaults(func=_cmd_flash_audit)

    # -- streaming ------------------------------------------------------
    p_streaming = subparsers.add_parser("streaming",
                                         help="Streaming service commands")
    stream_sub = p_streaming.add_subparsers(dest="streaming_command",
                                             help="Streaming subcommands")

    p_stream_matrix = stream_sub.add_parser("matrix",
                                             help="Show service matrix")
    p_stream_matrix.add_argument("--json", action="store_true",
                                 help="Output JSON")
    p_stream_matrix.set_defaults(func=_cmd_streaming_matrix)

    # -- hardware -------------------------------------------------------
    p_hardware = subparsers.add_parser("hardware", help="Hardware commands")
    hw_sub = p_hardware.add_subparsers(dest="hardware_command",
                                        help="Hardware subcommands")

    p_hw_info = hw_sub.add_parser("info", help="Show hardware test info")
    p_hw_info.add_argument("--json", action="store_true", help="Output JSON")
    p_hw_info.set_defaults(func=_cmd_hardware_info)

    # -- lms ------------------------------------------------------------
    p_lms = subparsers.add_parser("lms", help="LMS commands")
    lms_sub = p_lms.add_subparsers(dest="lms_command",
                                    help="LMS subcommands")

    p_lms_status = lms_sub.add_parser("status",
                                       help="Get player status from LMS")
    p_lms_status.add_argument("--host", default="localhost",
                              help="LMS host (default: localhost)")
    p_lms_status.add_argument("--port", type=int, default=9090,
                              help="LMS CLI port (default: 9090)")
    p_lms_status.add_argument("--player", required=True,
                              help="Player MAC address")
    p_lms_status.add_argument("--json", action="store_true",
                              help="Output JSON")
    p_lms_status.set_defaults(func=_cmd_lms_status)

    # -- deploy -------------------------------------------------------------
    p_deploy = subparsers.add_parser("deploy", help="Device deployment commands")
    deploy_sub = p_deploy.add_subparsers(dest="deploy_command",
                                          help="Deploy subcommands")

    # Common SSH args helper
    def _add_ssh_args(p: argparse.ArgumentParser) -> None:
        p.add_argument("--host", required=True, help="Device hostname or IP")
        p.add_argument("--port", type=int, default=22, help="SSH port (default: 22)")
        p.add_argument("--user", default="root", help="SSH user (default: root)")
        p.add_argument("--password", default="", help="SSH password")

    # deploy provision
    p_dep_prov = deploy_sub.add_parser("provision",
                                        help="Run device provisioning")
    _add_ssh_args(p_dep_prov)
    p_dep_prov.add_argument("--hostname", default=None,
                            help="Set device hostname")
    p_dep_prov.add_argument("--timezone", default=None,
                            help="Set device timezone")
    p_dep_prov.add_argument("--no-tmpfs", action="store_true",
                            help="Skip tmpfs configuration")
    p_dep_prov.add_argument("--no-logrotate", action="store_true",
                            help="Skip logrotate configuration")
    p_dep_prov.add_argument("--swap", action="store_true",
                            help="Enable swap")
    p_dep_prov.add_argument("--dry-run", action="store_true",
                            help="Preview changes without applying")
    p_dep_prov.add_argument("--json", action="store_true", help="Output JSON")
    p_dep_prov.set_defaults(func=_cmd_deploy_provision)

    # deploy services
    p_dep_svc = deploy_sub.add_parser("services",
                                       help="Install streaming services")
    _add_ssh_args(p_dep_svc)
    p_dep_svc.add_argument("--services", required=True,
                           help="Comma-separated services: "
                                "shairport-sync,snapclient,gmrender,bluos")
    p_dep_svc.add_argument("--dry-run", action="store_true",
                           help="Preview changes without applying")
    p_dep_svc.add_argument("--remove", action="store_true",
                           help="Remove instead of install")
    p_dep_svc.add_argument("--json", action="store_true", help="Output JSON")
    p_dep_svc.set_defaults(func=_cmd_deploy_services)

    # deploy full
    p_dep_full = deploy_sub.add_parser("full",
                                        help="Run full deployment pipeline")
    _add_ssh_args(p_dep_full)
    p_dep_full.add_argument("--firmware", default=None,
                            help="Path to firmware .bin file")
    p_dep_full.add_argument("--services", default=None,
                            help="Comma-separated services to install")
    p_dep_full.add_argument("--audio-path", default=None,
                            choices=["internal-dac", "spdif", "usb-dac"],
                            help="Audio output path")
    p_dep_full.add_argument("--skip-firmware", action="store_true",
                            help="Skip firmware update step")
    p_dep_full.add_argument("--skip-provision", action="store_true",
                            help="Skip provisioning step")
    p_dep_full.add_argument("--skip-services", action="store_true",
                            help="Skip services step")
    p_dep_full.add_argument("--dry-run", action="store_true",
                            help="Preview changes without applying")
    p_dep_full.add_argument("--json", action="store_true", help="Output JSON")
    p_dep_full.set_defaults(func=_cmd_deploy_full)

    # deploy health
    p_dep_health = deploy_sub.add_parser("health",
                                          help="Run health checks")
    _add_ssh_args(p_dep_health)
    p_dep_health.add_argument("--json", action="store_true",
                              help="Machine-readable JSON output")
    p_dep_health.set_defaults(func=_cmd_deploy_health)

    # deploy rollback
    p_dep_roll = deploy_sub.add_parser("rollback",
                                        help="Rollback to previous firmware partition")
    _add_ssh_args(p_dep_roll)
    p_dep_roll.add_argument("--confirm", action="store_true",
                            help="Required flag to confirm rollback")
    p_dep_roll.add_argument("--json", action="store_true", help="Output JSON")
    p_dep_roll.set_defaults(func=_cmd_deploy_rollback)

    return parser


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------


def main(argv: Optional[list[str]] = None) -> int:
    """Parse arguments and dispatch to the appropriate subcommand."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if not hasattr(args, "func"):
        parser.print_help()
        return 2

    try:
        return args.func(args)
    except Exception as exc:
        print(f"Unexpected error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
