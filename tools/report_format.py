"""Unified report formatting utilities for Squeezebox Touch tools.

Provides shared primitives for generating consistent, human-readable text
reports across all tool modules.  Individual ``format_*`` functions in other
modules can adopt these helpers incrementally.

Related: Issue #91 - Create unified report formatting utilities
"""

from __future__ import annotations

from typing import Dict, List

# ---------------------------------------------------------------------------
# Header / section helpers
# ---------------------------------------------------------------------------

def format_header(title: str, char: str = "=", width: int = 60) -> str:
    """Create a centered header with a border line.

    Example::

        ======================== My Title =========================


    Args:
        title: Header text.
        char: Character used for the border (default ``"="``).
        width: Total line width (default 60).

    Returns:
        Two-line string: the decorated title followed by a blank line.
    """
    if not char:
        char = "="
    padded = f" {title} "
    line = padded.center(width, char)
    return line


def format_section(title: str, content: str) -> str:
    """Format a titled section with an underline.

    Example::

        Audio Devices
        -------------
        Some content here.

    Args:
        title: Section heading.
        content: Body text (may be multi-line).

    Returns:
        Formatted section string.
    """
    underline = "-" * len(title)
    return f"{title}\n{underline}\n{content}"


# ---------------------------------------------------------------------------
# Table formatting
# ---------------------------------------------------------------------------

def format_table(
    headers: List[str],
    rows: List[List[str]],
    align: str = "left",
) -> str:
    """Render a simple ASCII table.

    Example::

        Name       | Status | Rate
        -----------+--------+------
        internal   | OK     | 44100
        spdif      | FAIL   | 48000

    Args:
        headers: Column header strings.
        rows: List of rows, each a list of cell strings.
        align: ``"left"`` (default), ``"right"``, or ``"center"``.

    Returns:
        Multi-line table string.
    """
    if not headers:
        return ""

    # Ensure all cell values are strings
    str_rows = [[str(cell) for cell in row] for row in rows]

    # Calculate column widths
    col_widths = [len(h) for h in headers]
    for row in str_rows:
        for i, cell in enumerate(row):
            if i < len(col_widths):
                col_widths[i] = max(col_widths[i], len(cell))

    def _align_cell(text: str, width: int) -> str:
        if align == "right":
            return text.rjust(width)
        elif align == "center":
            return text.center(width)
        return text.ljust(width)

    # Header row
    header_line = " | ".join(
        _align_cell(h, col_widths[i]) for i, h in enumerate(headers)
    )

    # Separator
    sep_line = "-+-".join("-" * w for w in col_widths)

    # Data rows
    data_lines = []
    for row in str_rows:
        cells = []
        for i, width in enumerate(col_widths):
            cell = row[i] if i < len(row) else ""
            cells.append(_align_cell(cell, width))
        data_lines.append(" | ".join(cells))

    parts = [header_line, sep_line] + data_lines
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Status / key-value helpers
# ---------------------------------------------------------------------------

def format_status_line(label: str, value: str, ok: bool) -> str:
    """Format a single status line with a pass/fail indicator.

    Example::

        ✓ Kernel version: 2.6.26
        ✗ USB DAC: not detected

    Args:
        label: Description of the check.
        value: Result text.
        ok: ``True`` for a checkmark, ``False`` for an X mark.

    Returns:
        Single formatted line.
    """
    icon = "\u2713" if ok else "\u2717"
    return f"{icon} {label}: {value}"


def format_key_value(
    pairs: Dict[str, str],
    separator: str = ":",
) -> str:
    """Format key-value pairs with aligned keys.

    Example::

        Device     : Squeezebox Touch
        Firmware   : 7.8.0-r1234
        Kernel     : 2.6.26

    Args:
        pairs: Ordered mapping of labels to values.
        separator: Character(s) between key and value (default ``":"``).

    Returns:
        Multi-line aligned output.
    """
    if not pairs:
        return ""

    max_key_len = max(len(k) for k in pairs)
    lines = []
    for key, value in pairs.items():
        lines.append(f"{key:<{max_key_len}} {separator} {value}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Box drawing
# ---------------------------------------------------------------------------

def format_box(text: str, width: int = 60) -> str:
    """Wrap text in a simple box border.

    Example::

        +----------------------------------------------------------+
        | Build complete.                                          |
        | Artifacts saved to ./output                              |
        +----------------------------------------------------------+

    Args:
        text: Text to place inside the box (may be multi-line).
        width: Outer width including border characters (default 60).

    Returns:
        Box-formatted string.
    """
    inner_width = width - 4  # account for "| " and " |"
    if inner_width < 1:
        inner_width = 1
        width = 5

    border = "+" + "-" * (width - 2) + "+"

    lines = []
    for raw_line in text.splitlines():
        # Wrap long lines by splitting into chunks
        while len(raw_line) > inner_width:
            lines.append(raw_line[:inner_width])
            raw_line = raw_line[inner_width:]
        lines.append(raw_line)

    body_lines = [f"| {line:<{inner_width}} |" for line in lines]

    return "\n".join([border] + body_lines + [border])
