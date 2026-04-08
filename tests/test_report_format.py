"""Tests for tools.report_format unified formatting utilities."""

from __future__ import annotations

import pytest

from tools.report_format import (
    format_box,
    format_header,
    format_key_value,
    format_section,
    format_status_line,
    format_table,
)


# ---------------------------------------------------------------------------
# format_header
# ---------------------------------------------------------------------------

class TestFormatHeader:
    def test_default_char_and_width(self):
        result = format_header("My Title")
        assert "My Title" in result
        assert len(result) == 60
        assert result[0] == "="
        assert result[-1] == "="

    def test_custom_char(self):
        result = format_header("Test", char="-")
        assert "-" in result
        assert "=" not in result
        assert " Test " in result

    def test_custom_width(self):
        result = format_header("Hi", width=40)
        assert len(result) == 40

    def test_title_centered(self):
        result = format_header("X", char="=", width=20)
        # The title should be roughly centered
        idx = result.index(" X ")
        assert idx > 0

    def test_empty_char_falls_back(self):
        result = format_header("Ok", char="")
        assert "Ok" in result
        # Should fall back to "="
        assert "=" in result


# ---------------------------------------------------------------------------
# format_section
# ---------------------------------------------------------------------------

class TestFormatSection:
    def test_basic_section(self):
        result = format_section("Devices", "Line 1\nLine 2")
        lines = result.split("\n")
        assert lines[0] == "Devices"
        assert lines[1] == "-" * len("Devices")
        assert lines[2] == "Line 1"
        assert lines[3] == "Line 2"

    def test_underline_length_matches_title(self):
        title = "A Longer Section Title"
        result = format_section(title, "body")
        underline = result.split("\n")[1]
        assert len(underline) == len(title)
        assert set(underline) == {"-"}

    def test_empty_content(self):
        result = format_section("Empty", "")
        assert result == "Empty\n-----\n"


# ---------------------------------------------------------------------------
# format_table
# ---------------------------------------------------------------------------

class TestFormatTable:
    def test_basic_table(self):
        headers = ["Name", "Status"]
        rows = [["foo", "OK"], ["bar", "FAIL"]]
        result = format_table(headers, rows)
        lines = result.split("\n")
        assert len(lines) == 4  # header + separator + 2 data rows
        assert "Name" in lines[0]
        assert "Status" in lines[0]
        assert "-+-" in lines[1]
        assert "foo" in lines[2]
        assert "FAIL" in lines[3]

    def test_right_alignment(self):
        result = format_table(["Num"], [["42"]], align="right")
        # "42" should be right-justified within column width
        data_line = result.split("\n")[2]
        assert data_line.strip() == "42"

    def test_center_alignment(self):
        result = format_table(["Value"], [["x"]], align="center")
        data_line = result.split("\n")[2]
        assert "x" in data_line

    def test_empty_headers(self):
        assert format_table([], [["a"]]) == ""

    def test_column_width_adapts_to_data(self):
        headers = ["A"]
        rows = [["LongerText"]]
        result = format_table(headers, rows)
        # Column width should accommodate "LongerText" (10 chars)
        header_line = result.split("\n")[0]
        assert len(header_line) >= len("LongerText")
        data_line = result.split("\n")[2]
        assert "LongerText" in data_line

    def test_missing_cells_padded(self):
        headers = ["A", "B", "C"]
        rows = [["only_one"]]
        result = format_table(headers, rows)
        # Should not raise, missing cells become empty
        assert "only_one" in result

    def test_non_string_cells(self):
        headers = ["Count"]
        rows = [[42]]
        result = format_table(headers, rows)
        assert "42" in result


# ---------------------------------------------------------------------------
# format_status_line
# ---------------------------------------------------------------------------

class TestFormatStatusLine:
    def test_ok_line(self):
        result = format_status_line("Kernel", "2.6.26", ok=True)
        assert result == "\u2713 Kernel: 2.6.26"

    def test_fail_line(self):
        result = format_status_line("USB DAC", "not found", ok=False)
        assert result == "\u2717 USB DAC: not found"

    def test_contains_label_and_value(self):
        result = format_status_line("label", "value", ok=True)
        assert "label" in result
        assert "value" in result


# ---------------------------------------------------------------------------
# format_key_value
# ---------------------------------------------------------------------------

class TestFormatKeyValue:
    def test_basic_pairs(self):
        pairs = {"Device": "Touch", "Firmware": "7.8.0"}
        result = format_key_value(pairs)
        lines = result.split("\n")
        assert len(lines) == 2
        assert "Device" in lines[0]
        assert "Touch" in lines[0]
        assert "Firmware" in lines[1]

    def test_alignment(self):
        pairs = {"A": "1", "LongKey": "2"}
        result = format_key_value(pairs)
        lines = result.split("\n")
        # Both colons should be at the same column
        colon_positions = [line.index(":") for line in lines]
        assert colon_positions[0] == colon_positions[1]

    def test_custom_separator(self):
        pairs = {"X": "Y"}
        result = format_key_value(pairs, separator="=>")
        assert "=>" in result

    def test_empty_dict(self):
        assert format_key_value({}) == ""


# ---------------------------------------------------------------------------
# format_box
# ---------------------------------------------------------------------------

class TestFormatBox:
    def test_basic_box(self):
        result = format_box("Hello", width=20)
        lines = result.split("\n")
        assert lines[0] == "+------------------+"
        assert lines[-1] == "+------------------+"
        assert "| Hello" in lines[1]
        assert lines[1].endswith("|")
        # All lines same length
        assert all(len(l) == 20 for l in lines)

    def test_multiline_text(self):
        result = format_box("Line 1\nLine 2", width=30)
        lines = result.split("\n")
        assert len(lines) == 4  # top border + 2 content + bottom border
        assert "Line 1" in lines[1]
        assert "Line 2" in lines[2]

    def test_long_line_wraps(self):
        long_text = "A" * 100
        result = format_box(long_text, width=20)
        lines = result.split("\n")
        # Should have wrapped into multiple lines
        assert len(lines) > 3
        # All lines should be exactly width characters
        for line in lines:
            assert len(line) == 20

    def test_default_width(self):
        result = format_box("test")
        lines = result.split("\n")
        assert len(lines[0]) == 60

    def test_very_narrow_box(self):
        result = format_box("abc", width=5)
        lines = result.split("\n")
        # Should still produce valid output
        assert lines[0].startswith("+")
        assert lines[0].endswith("+")
