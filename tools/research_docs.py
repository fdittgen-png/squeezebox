"""Research documentation generator for Squeezebox Touch project.

Generates structured research reports for integration and feasibility
investigations. Covers Amazon Music paths, kernel porting, BluOS protocol
reverse-engineering, and Home Assistant integration.

References:
- Issues #7, #43, #44
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List


# ---------------------------------------------------------------------------
# Research topic enum
# ---------------------------------------------------------------------------

class ResearchTopic(Enum):
    """Research areas for the Squeezebox Touch project."""
    AMAZON_MUSIC = "amazon_music"
    KERNEL_PORT = "kernel_port"
    BLUOS_PROTOCOL = "bluos_protocol"
    HOME_ASSISTANT = "home_assistant"


# ---------------------------------------------------------------------------
# Research finding dataclass
# ---------------------------------------------------------------------------

@dataclass
class ResearchFinding:
    """A structured research finding."""
    topic: ResearchTopic
    title: str
    feasibility: str  # "feasible", "difficult", "infeasible", "unknown"
    effort_estimate: str
    summary: str
    details: str
    blockers: List[str] = field(default_factory=list)
    alternatives: List[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Research findings registry
# ---------------------------------------------------------------------------

RESEARCH_FINDINGS: Dict[ResearchTopic, ResearchFinding] = {
    ResearchTopic.AMAZON_MUSIC: ResearchFinding(
        topic=ResearchTopic.AMAZON_MUSIC,
        title="Amazon Music Integration Paths",
        feasibility="infeasible",
        effort_estimate="N/A (no direct path)",
        summary=(
            "Amazon Music has no public API suitable for LMS plugin development. "
            "Direct integration is infeasible. Workarounds exist via AirPlay, "
            "Alexa Cast, or Music Assistant."
        ),
        details=(
            "Amazon Music does not provide an open streaming API. The Amazon Music "
            "SDK is limited to mobile/web apps with DRM. There is no community LMS "
            "plugin and Amazon has shown no interest in supporting third-party "
            "hardware. The most viable paths are indirect: using AirPlay from a "
            "phone (requires shairport-sync on Touch), using Alexa Cast if an Echo "
            "device is available, or using Music Assistant which can proxy Amazon "
            "Music via browser automation."
        ),
        blockers=[
            "No public streaming API from Amazon",
            "DRM prevents direct stream capture",
            "Amazon Music SDK restricted to approved platforms",
        ],
        alternatives=[
            "AirPlay from phone (shairport-sync already available)",
            "Alexa Cast via Echo device in same room",
            "Music Assistant add-on with browser-based extraction",
        ],
    ),
    ResearchTopic.KERNEL_PORT: ResearchFinding(
        topic=ResearchTopic.KERNEL_PORT,
        title="Modern Kernel Port Feasibility (Linux 5.x/6.x to i.MX35)",
        feasibility="difficult",
        effort_estimate="3-6 months for experienced kernel developer",
        summary=(
            "Porting a modern kernel to the i.MX35 platform is technically possible "
            "but blocked by binary blob drivers for WiFi and touchscreen. The effort "
            "is substantial and the alternative of backporting security patches to "
            "the existing 2.6.26 kernel may be more practical."
        ),
        details=(
            "The i.MX35 SoC has basic upstream support in modern kernels via the "
            "ARM multi-platform effort. However, the Squeezebox Touch relies on "
            "several proprietary drivers: the Marvell 88W8686 WiFi module uses a "
            "binary firmware blob with a kernel-version-specific driver interface, "
            "and the Wolfson WM8750 audio codec driver needs adaptation. The "
            "touchscreen controller (ADS7846 compatible) should work with modern "
            "kernels. The main risk is WiFi: the out-of-tree driver may not compile "
            "against modern kernel headers without significant rework. Device tree "
            "support would need to be written from scratch."
        ),
        blockers=[
            "WiFi driver (Marvell 88W8686) binary blob incompatible with modern kernels",
            "Touchscreen driver may need adaptation",
            "No existing device tree for Squeezebox Touch",
            "Limited community interest reduces maintenance viability",
        ],
        alternatives=[
            "Backport security patches to existing Linux 2.6.26",
            "Disable WiFi and use USB Ethernet adapter with modern kernel",
            "Focus on userspace hardening instead of kernel upgrade",
        ],
    ),
    ResearchTopic.BLUOS_PROTOCOL: ResearchFinding(
        topic=ResearchTopic.BLUOS_PROTOCOL,
        title="BluOS Audio Transport Protocol Reverse-Engineering",
        feasibility="unknown",
        effort_estimate="Unknown - requires hardware captures first",
        summary=(
            "The BluOS audio transport protocol used for multi-room grouping is "
            "proprietary. Reverse-engineering requires network packet captures "
            "from actual BluOS hardware. The alternative of using the BluOS app "
            "for control only (via the existing HTTP facade) is already working."
        ),
        details=(
            "BluOS multi-room audio uses a proprietary transport protocol for "
            "synchronized playback across devices. The control API is HTTP-based "
            "and well-documented (used by our bluos-facade). However, the audio "
            "transport layer is separate and encrypted. Capturing and analyzing "
            "this protocol requires: (1) BluOS hardware (e.g., Bluesound Node), "
            "(2) network capture setup with port mirroring, (3) protocol analysis "
            "tools. Without actual hardware captures, feasibility cannot be "
            "determined. Legal considerations around reverse-engineering "
            "proprietary protocols also apply."
        ),
        blockers=[
            "Proprietary encrypted audio transport",
            "Requires physical BluOS hardware for captures",
            "Legal considerations for reverse-engineering",
            "No community efforts found to build upon",
        ],
        alternatives=[
            "Use BluOS app for control only (already working via facade)",
            "Use Snapcast for multi-room sync instead",
            "Use AirPlay 2 for multi-room (if implemented)",
        ],
    ),
    ResearchTopic.HOME_ASSISTANT: ResearchFinding(
        topic=ResearchTopic.HOME_ASSISTANT,
        title="Home Assistant Integration for Squeezebox Touch",
        feasibility="feasible",
        effort_estimate="1-2 weeks for full integration",
        summary=(
            "Home Assistant has mature LMS integration via the Squeezebox "
            "media_player platform. Music Assistant add-on provides additional "
            "streaming service support and works with Snapcast for multi-room. "
            "This is the most practical orchestration approach."
        ),
        details=(
            "Home Assistant's Squeezebox integration (media_player.squeezebox) "
            "provides play/pause, volume, browse, and TTS functionality out of "
            "the box. The Music Assistant add-on can aggregate multiple streaming "
            "services and output via Snapcast, which the Touch can receive. "
            "Automations can tie the Touch into home routines (e.g., morning "
            "music, doorbell pause, sleep timer). The HA dashboard can also "
            "serve as an alternative control surface. Setup requires: HA instance "
            "on local network, LMS integration configured, optional Music "
            "Assistant and Snapcast add-ons."
        ),
        blockers=[],
        alternatives=[
            "Node-RED as alternative automation engine",
            "Direct LMS CLI scripting without HA",
        ],
    ),
}


# ---------------------------------------------------------------------------
# Report generation
# ---------------------------------------------------------------------------

def generate_research_report(topic: ResearchTopic) -> str:
    """Generate a markdown research report for a topic.

    Args:
        topic: The research topic to report on.

    Returns:
        Markdown-formatted report string.
    """
    finding = RESEARCH_FINDINGS.get(topic)
    if finding is None:
        return f"# No research findings for {topic.value}\n"

    lines = [
        f"# {finding.title}",
        "",
        f"**Feasibility:** {finding.feasibility}",
        f"**Effort estimate:** {finding.effort_estimate}",
        "",
        "## Summary",
        "",
        finding.summary,
        "",
        "## Details",
        "",
        finding.details,
        "",
    ]

    if finding.blockers:
        lines.append("## Blockers")
        lines.append("")
        for blocker in finding.blockers:
            lines.append(f"- {blocker}")
        lines.append("")

    if finding.alternatives:
        lines.append("## Alternatives")
        lines.append("")
        for alt in finding.alternatives:
            lines.append(f"- {alt}")
        lines.append("")

    return "\n".join(lines)


def generate_research_summary() -> str:
    """Generate an overview of all research topics with feasibility matrix.

    Returns:
        Markdown-formatted summary string.
    """
    lines = [
        "# Research Summary",
        "",
        "Overview of all research findings for the Squeezebox Touch project.",
        "",
        format_feasibility_matrix(RESEARCH_FINDINGS),
        "",
    ]

    for topic in ResearchTopic:
        finding = RESEARCH_FINDINGS.get(topic)
        if finding:
            lines.extend([
                f"## {finding.title}",
                "",
                finding.summary,
                "",
            ])

    return "\n".join(lines)


def format_feasibility_matrix(
    findings: Dict[ResearchTopic, ResearchFinding],
) -> str:
    """Format a feasibility matrix table.

    Args:
        findings: Dict mapping topics to research findings.

    Returns:
        Formatted table string with topic, feasibility, effort, and blockers.
    """
    lines = [
        f"{'Topic':<25} {'Feasibility':<15} {'Effort':<35} {'Blockers':<10}",
        "-" * 85,
    ]

    for topic in ResearchTopic:
        finding = findings.get(topic)
        if finding:
            blocker_count = str(len(finding.blockers))
            lines.append(
                f"{finding.title[:24]:<25} {finding.feasibility:<15} "
                f"{finding.effort_estimate[:34]:<35} {blocker_count:<10}"
            )

    return "\n".join(lines)
