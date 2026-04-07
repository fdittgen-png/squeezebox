"""Tests for tools.security_auditor module.

Tests cover:
- CVESeverity enum values
- CVEEntry dataclass construction and fields
- SystemComponent dataclass construction
- KNOWN_CVES inventory completeness
- SYSTEM_COMPONENTS inventory completeness
- audit_kernel_cves filtering (ARM-only, kernel component)
- audit_components issue detection
- generate_security_report formatting
- recommend_mitigations ordering and content
- format_cve_table formatting
"""

import pytest

from tools.security_auditor import (
    CVESeverity,
    CVEEntry,
    SystemComponent,
    KNOWN_CVES,
    SYSTEM_COMPONENTS,
    audit_kernel_cves,
    audit_components,
    generate_security_report,
    recommend_mitigations,
    format_cve_table,
)


# ---------------------------------------------------------------------------
# CVESeverity enum
# ---------------------------------------------------------------------------

class TestCVESeverity:
    def test_critical_value(self):
        assert CVESeverity.CRITICAL.value == "CRITICAL"

    def test_high_value(self):
        assert CVESeverity.HIGH.value == "HIGH"

    def test_medium_value(self):
        assert CVESeverity.MEDIUM.value == "MEDIUM"

    def test_low_value(self):
        assert CVESeverity.LOW.value == "LOW"

    def test_informational_value(self):
        assert CVESeverity.INFORMATIONAL.value == "INFORMATIONAL"

    def test_all_severity_levels(self):
        assert len(CVESeverity) == 5


# ---------------------------------------------------------------------------
# CVEEntry dataclass
# ---------------------------------------------------------------------------

class TestCVEEntry:
    def test_basic_construction(self):
        entry = CVEEntry(
            cve_id="CVE-2099-0001",
            severity=CVESeverity.LOW,
            component="test",
            description="Test CVE",
            affects_arm=True,
            mitigated=False,
        )
        assert entry.cve_id == "CVE-2099-0001"
        assert entry.severity == CVESeverity.LOW
        assert entry.affects_arm is True
        assert entry.mitigated is False

    def test_default_mitigation_notes(self):
        entry = CVEEntry(
            cve_id="CVE-2099-0002",
            severity=CVESeverity.MEDIUM,
            component="test",
            description="desc",
            affects_arm=False,
            mitigated=True,
        )
        assert entry.mitigation_notes == ""

    def test_custom_mitigation_notes(self):
        entry = CVEEntry(
            cve_id="CVE-2099-0003",
            severity=CVESeverity.HIGH,
            component="kernel",
            description="desc",
            affects_arm=True,
            mitigated=False,
            mitigation_notes="Apply patch XYZ.",
        )
        assert entry.mitigation_notes == "Apply patch XYZ."


# ---------------------------------------------------------------------------
# SystemComponent dataclass
# ---------------------------------------------------------------------------

class TestSystemComponent:
    def test_basic_construction(self):
        comp = SystemComponent(
            name="test-pkg",
            current_version="1.0",
            latest_version="2.0",
            update_available=True,
        )
        assert comp.name == "test-pkg"
        assert comp.update_available is True

    def test_default_update_notes(self):
        comp = SystemComponent(
            name="pkg",
            current_version="1.0",
            latest_version="1.0",
            update_available=False,
        )
        assert comp.update_notes == ""

    def test_custom_update_notes(self):
        comp = SystemComponent(
            name="pkg",
            current_version="1.0",
            latest_version="2.0",
            update_available=True,
            update_notes="Security fix.",
        )
        assert comp.update_notes == "Security fix."


# ---------------------------------------------------------------------------
# KNOWN_CVES inventory
# ---------------------------------------------------------------------------

class TestKnownCVEs:
    def test_minimum_count(self):
        assert len(KNOWN_CVES) >= 10

    def test_all_have_cve_id_format(self):
        for cve in KNOWN_CVES:
            assert cve.cve_id.startswith("CVE-")

    def test_dirty_cow_present(self):
        ids = {c.cve_id for c in KNOWN_CVES}
        assert "CVE-2016-5195" in ids

    def test_meltdown_present(self):
        ids = {c.cve_id for c in KNOWN_CVES}
        assert "CVE-2017-5754" in ids

    def test_spectre_v1_present(self):
        ids = {c.cve_id for c in KNOWN_CVES}
        assert "CVE-2017-5753" in ids

    def test_stack_clash_present(self):
        ids = {c.cve_id for c in KNOWN_CVES}
        assert "CVE-2017-1000364" in ids

    def test_heartbleed_present(self):
        ids = {c.cve_id for c in KNOWN_CVES}
        assert "CVE-2014-0160" in ids

    def test_all_have_valid_severity(self):
        for cve in KNOWN_CVES:
            assert isinstance(cve.severity, CVESeverity)

    def test_all_have_component(self):
        for cve in KNOWN_CVES:
            assert cve.component != ""

    def test_unique_cve_ids(self):
        ids = [c.cve_id for c in KNOWN_CVES]
        assert len(ids) == len(set(ids))


# ---------------------------------------------------------------------------
# SYSTEM_COMPONENTS inventory
# ---------------------------------------------------------------------------

class TestSystemComponents:
    def test_kernel_present(self):
        names = {c.name for c in SYSTEM_COMPONENTS}
        assert "kernel" in names

    def test_openssl_present(self):
        names = {c.name for c in SYSTEM_COMPONENTS}
        assert "openssl" in names

    def test_dropbear_present(self):
        names = {c.name for c in SYSTEM_COMPONENTS}
        assert "dropbear" in names

    def test_busybox_present(self):
        names = {c.name for c in SYSTEM_COMPONENTS}
        assert "busybox" in names

    def test_glibc_present(self):
        names = {c.name for c in SYSTEM_COMPONENTS}
        assert "glibc" in names

    def test_dropbear_up_to_date(self):
        dropbear = next(c for c in SYSTEM_COMPONENTS if c.name == "dropbear")
        assert dropbear.update_available is False

    def test_kernel_outdated(self):
        kernel = next(c for c in SYSTEM_COMPONENTS if c.name == "kernel")
        assert kernel.update_available is True


# ---------------------------------------------------------------------------
# audit_kernel_cves
# ---------------------------------------------------------------------------

class TestAuditKernelCVEs:
    def test_returns_list(self):
        result = audit_kernel_cves("2.6.26")
        assert isinstance(result, list)

    def test_only_arm_affecting(self):
        result = audit_kernel_cves("2.6.26")
        for cve in result:
            assert cve.affects_arm is True

    def test_only_kernel_component(self):
        result = audit_kernel_cves("2.6.26")
        for cve in result:
            assert cve.component == "kernel"

    def test_dirty_cow_included(self):
        result = audit_kernel_cves("2.6.26")
        ids = {c.cve_id for c in result}
        assert "CVE-2016-5195" in ids

    def test_meltdown_excluded(self):
        result = audit_kernel_cves("2.6.26")
        ids = {c.cve_id for c in result}
        assert "CVE-2017-5754" not in ids  # Not ARM on ARMv6

    def test_spectre_excluded(self):
        result = audit_kernel_cves("2.6.26")
        ids = {c.cve_id for c in result}
        assert "CVE-2017-5753" not in ids


# ---------------------------------------------------------------------------
# audit_components
# ---------------------------------------------------------------------------

class TestAuditComponents:
    def test_returns_list_of_tuples(self):
        result = audit_components()
        assert isinstance(result, list)
        for item in result:
            assert isinstance(item, tuple)
            assert len(item) == 2

    def test_outdated_component_has_issues(self):
        result = audit_components()
        kernel_result = next(r for r in result if r[0].name == "kernel")
        assert len(kernel_result[1]) > 0

    def test_uptodate_component_fewer_issues(self):
        result = audit_components()
        dropbear_result = next(r for r in result if r[0].name == "dropbear")
        # Dropbear is up to date but still has update_notes
        issues = dropbear_result[1]
        assert all("outdated" not in i for i in issues)

    def test_openssl_critical_flag(self):
        result = audit_components()
        openssl_result = next(r for r in result if r[0].name == "openssl")
        issues_text = " ".join(openssl_result[1])
        assert "CRITICAL" in issues_text

    def test_glibc_critical_flag(self):
        result = audit_components()
        glibc_result = next(r for r in result if r[0].name == "glibc")
        issues_text = " ".join(glibc_result[1])
        assert "CRITICAL" in issues_text

    def test_custom_components(self):
        comps = [
            SystemComponent("test", "1.0", "1.0", False),
        ]
        result = audit_components(comps)
        assert len(result) == 1
        assert result[0][0].name == "test"

    def test_none_defaults_to_system_components(self):
        result = audit_components(None)
        assert len(result) == len(SYSTEM_COMPONENTS)


# ---------------------------------------------------------------------------
# generate_security_report
# ---------------------------------------------------------------------------

class TestGenerateSecurityReport:
    def test_contains_header(self):
        report = generate_security_report(KNOWN_CVES, SYSTEM_COMPONENTS)
        assert "SECURITY AUDIT REPORT" in report

    def test_contains_severity_counts(self):
        report = generate_security_report(KNOWN_CVES, SYSTEM_COMPONENTS)
        assert "CRITICAL" in report
        assert "HIGH" in report

    def test_contains_component_status(self):
        report = generate_security_report(KNOWN_CVES, SYSTEM_COMPONENTS)
        assert "kernel" in report
        assert "openssl" in report

    def test_contains_unmitigated_section(self):
        report = generate_security_report(KNOWN_CVES, SYSTEM_COMPONENTS)
        assert "Unmitigated" in report

    def test_empty_cves(self):
        report = generate_security_report([], SYSTEM_COMPONENTS)
        assert "TOTAL" in report
        assert "Unmitigated" not in report

    def test_returns_string(self):
        report = generate_security_report(KNOWN_CVES, SYSTEM_COMPONENTS)
        assert isinstance(report, str)


# ---------------------------------------------------------------------------
# recommend_mitigations
# ---------------------------------------------------------------------------

class TestRecommendMitigations:
    def test_returns_list(self):
        result = recommend_mitigations(KNOWN_CVES)
        assert isinstance(result, list)

    def test_excludes_mitigated(self):
        mitigated_ids = {c.cve_id for c in KNOWN_CVES if c.mitigated}
        recs = recommend_mitigations(KNOWN_CVES)
        for rec in recs:
            for mid in mitigated_ids:
                assert mid not in rec

    def test_critical_first(self):
        recs = recommend_mitigations(KNOWN_CVES)
        if len(recs) >= 2:
            assert "[CRITICAL]" in recs[0]

    def test_includes_mitigation_notes(self):
        recs = recommend_mitigations(KNOWN_CVES)
        # At least one recommendation should have actionable text
        assert any(len(r) > 30 for r in recs)

    def test_empty_input(self):
        recs = recommend_mitigations([])
        assert recs == []

    def test_all_mitigated_returns_empty(self):
        all_mitigated = [
            CVEEntry("CVE-0000-0000", CVESeverity.LOW, "test", "desc", True, True),
        ]
        recs = recommend_mitigations(all_mitigated)
        assert recs == []


# ---------------------------------------------------------------------------
# format_cve_table
# ---------------------------------------------------------------------------

class TestFormatCVETable:
    def test_contains_header(self):
        table = format_cve_table(KNOWN_CVES)
        assert "CVE ID" in table
        assert "Severity" in table

    def test_contains_cve_ids(self):
        table = format_cve_table(KNOWN_CVES)
        assert "CVE-2016-5195" in table

    def test_empty_list(self):
        table = format_cve_table([])
        assert "No CVEs" in table

    def test_returns_string(self):
        table = format_cve_table(KNOWN_CVES)
        assert isinstance(table, str)

    def test_arm_column(self):
        table = format_cve_table(KNOWN_CVES)
        assert "Yes" in table or "No" in table
