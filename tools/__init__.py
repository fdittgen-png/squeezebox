"""Squeezebox Touch custom firmware tools.

Public API re-exports grouped by domain.
"""

from tools.bluos.api import (
    BluOSEndpoint,
    BluOSHTTPHandler,
    BluOSHTTPServer,
    RequestParams,
)
from tools.bluos.bridge import LMSBridge, StatusField, parse_lms_status, translate_command
from tools.bluos.facade import (
    BluOSAPIHandler,
    BluOSFacade,
    BluOSStatus,
    LMSClient,
    LSDPResponder,
    PlayState,
)
from tools.bluos.lsdp import LSDPPacket, LSDPServer, decode_packet, encode_packet
from tools.bluos.mdns import MDNSAnnouncer, ServiceRecord
from tools.build.pipeline import BuildConfig, BuildPipeline, BuildStage, BuildStatus
from tools.deploy.alsa_config import (
    ALSADevice,
    AudioPath,
    MixerConfig,
    generate_asoundrc,
    validate_alsa_config,
)
from tools.deploy.alsa_deployer import (
    ALSATestResult,
    deploy_alsa_config,
)
from tools.deploy.deployer import DeployResult, DeployTarget, SSHConfig, deploy_all, deploy_config
from tools.device.connector import (
    ConnectionStatus,
    DeviceConfig,
    DeviceConnection,
    discover_devices,
)
from tools.device.hardware_tester import BoardRevision, DeviceInfo, HardwareComponent
from tools.device.simulator import DeviceProfile, SimulatedDevice
from tools.firmware.cramfs_builder import CramFSImage, RootFSEntry
from tools.firmware.cramfs_overlay import PackageConfig, SpaceBudget
from tools.firmware.extractor import FirmwareContents, PartitionLayout, extract_firmware_bin
from tools.firmware.packager import (
    FirmwareManifest,
    FirmwareVersion,
    package_firmware,
    verify_firmware,
)
from tools.firmware.validator import run_validation_suite
from tools.report_format import (
    format_box,
    format_header,
    format_key_value,
    format_section,
    format_status_line,
    format_table,
)
from tools.security.security_auditor import (
    CVEEntry,
    CVESeverity,
    SystemComponent,
    audit_kernel_cves,
    generate_security_report,
)
from tools.services.ha_integration import HAIntegration, IntegrationConfig
from tools.storage.flash_manager import TmpfsMount, WriteAuditEntry, WriteTarget
from tools.storage.flash_simulator import NANDConfig, SimulatedNAND
from tools.streaming.lms_client import LMSCommand, LMSConfig, LMSResponse

# ALSADeployResult is now just DeployResult (consolidated in deployer.py).
# Keep the alias for backwards compatibility.
ALSADeployResult = DeployResult

__all__ = [
    # Device
    "DeviceConfig",
    "DeviceConnection",
    "ConnectionStatus",
    "discover_devices",
    "DeviceProfile",
    "SimulatedDevice",
    "DeviceInfo",
    "BoardRevision",
    "HardwareComponent",
    # Firmware
    "FirmwareContents",
    "PartitionLayout",
    "extract_firmware_bin",
    "FirmwareVersion",
    "FirmwareManifest",
    "package_firmware",
    "verify_firmware",
    "run_validation_suite",
    # Deploy
    "SSHConfig",
    "DeployResult",
    "DeployTarget",
    "deploy_config",
    "deploy_all",
    # ALSA
    "AudioPath",
    "ALSADevice",
    "MixerConfig",
    "generate_asoundrc",
    "validate_alsa_config",
    "ALSATestResult",
    "ALSADeployResult",
    "deploy_alsa_config",
    # BluOS
    "BluOSEndpoint",
    "BluOSHTTPHandler",
    "BluOSHTTPServer",
    "RequestParams",
    "BluOSFacade",
    "BluOSStatus",
    "BluOSAPIHandler",
    "LMSClient",
    "LSDPResponder",
    "PlayState",
    "LMSBridge",
    "StatusField",
    "translate_command",
    "parse_lms_status",
    "LSDPPacket",
    "LSDPServer",
    "encode_packet",
    "decode_packet",
    "MDNSAnnouncer",
    "ServiceRecord",
    # Security
    "CVEEntry",
    "CVESeverity",
    "SystemComponent",
    "audit_kernel_cves",
    "generate_security_report",
    # Build
    "BuildPipeline",
    "BuildStage",
    "BuildStatus",
    "BuildConfig",
    # Flash / Storage
    "WriteTarget",
    "WriteAuditEntry",
    "TmpfsMount",
    "NANDConfig",
    "SimulatedNAND",
    "CramFSImage",
    "RootFSEntry",
    "PackageConfig",
    "SpaceBudget",
    # LMS
    "LMSConfig",
    "LMSCommand",
    "LMSResponse",
    # Home Assistant
    "HAIntegration",
    "IntegrationConfig",
    # Report formatting
    "format_box",
    "format_header",
    "format_key_value",
    "format_section",
    "format_status_line",
    "format_table",
]
