from __future__ import annotations

import pytest

from hwdoctor.collectors import storage
from hwdoctor.core.models import Severity, Status


def test_normalize_sata_smart(fixture_loader) -> None:
    payload = fixture_loader("smartctl_sata.json")
    smart = storage._normalize_smart(payload, permission=False)

    assert smart["ok"] is True
    assert smart["model"] == "Samsung SSD 860 EVO 500GB"
    assert smart["passed"] is True
    assert smart["temperature_c"] == 35
    assert smart["power_on_hours"] == 12000
    assert smart["attributes"]["reallocated"]["raw"] == 0
    assert "wear_leveling" in smart["attributes"]
    assert "media_wearout" not in smart["attributes"]


def test_wear_leveling_is_not_used_life(fixture_loader, ctx_factory) -> None:
    smart = storage._normalize_smart(fixture_loader("smartctl_sata.json"), False)
    checks = storage._smart_checks({"name": "sda", "smart": smart}, ctx_factory())
    ids = [check.id for check in checks]

    assert "storage.wear.sda" not in ids
    leveling = next(c for c in checks if c.id == "storage.wear_leveling.sda")
    assert leveling.status is Status.OK
    assert leveling.severity is Severity.INFO
    assert "recuento raw 8" in leveling.evidence


def test_normalize_nvme_smart(fixture_loader, ctx_factory) -> None:
    smart = storage._normalize_smart(fixture_loader("smartctl_nvme.json"), False)

    assert smart["passed"] is True
    assert smart["temperature_c"] == 41
    assert smart["power_on_hours"] == 3200
    assert smart["nvme"]["percentage_used"] == 3

    checks = storage._smart_checks({"name": "nvme0", "smart": smart}, ctx_factory())
    assert not any(c.status is Status.FAIL for c in checks)


def test_media_wearout_drives_wear_check(ctx_factory) -> None:
    smart = {
        "ok": True,
        "passed": True,
        "attributes": {
            "media_wearout": {
                "name": "Media_Wearout_Indicator",
                "value": 2,
                "worst": 2,
                "thresh": 0,
                "raw": 2,
            }
        },
        "nvme": {},
        "temperature_c": None,
        "power_on_hours": None,
    }
    checks = storage._smart_checks({"name": "sda", "smart": smart}, ctx_factory())
    wear = next(c for c in checks if c.id == "storage.wear.sda")

    assert wear.status is Status.FAIL
    assert wear.severity is Severity.HIGH
    assert "98%" in wear.evidence


def test_mmc_without_pre_eol_info_does_not_crash(ctx_factory) -> None:
    disk = {
        "name": "mmcblk0",
        "kind": "emmc",
        "mmc": {
            "name": "Test eMMC",
            "date": "2020",
            "life_time": [1, 2],
            "pre_eol_info": None,
        },
    }
    checks = storage._mmc_checks(disk, ctx_factory())
    health = next(c for c in checks if c.id == "storage.health.mmcblk0")

    assert health.status is Status.OK
    assert "pre_eol_info=no expuesto" in health.evidence
    assert "vida consumida" in health.evidence


@pytest.mark.parametrize(
    "pre_eol,life,expected,severity",
    [
        (0x03, None, Status.FAIL, Severity.CRITICAL),
        (0x02, None, Status.WARN, Severity.HIGH),
        (None, None, Status.UNAVAILABLE, Severity.MEDIUM),
    ],
)
def test_mmc_health_levels(ctx_factory, pre_eol, life, expected, severity) -> None:
    disk = {
        "name": "mmcblk0",
        "kind": "emmc",
        "mmc": {"name": "eMMC", "date": "2020", "life_time": life, "pre_eol_info": pre_eol},
    }
    checks = storage._mmc_checks(disk, ctx_factory())
    health = next(c for c in checks if c.id == "storage.health.mmcblk0")

    assert health.status is expected
    assert health.severity is severity


def test_sd_card_is_skipped(ctx_factory) -> None:
    disk = {"name": "mmcblk1", "kind": "sd", "mmc": {"name": "SD"}}
    checks = storage._mmc_checks(disk, ctx_factory())
    assert checks[0].status is Status.SKIP


def test_reallocated_sector_thresholds(ctx_factory) -> None:
    smart = {
        "ok": True,
        "passed": True,
        "attributes": {
            "reallocated": {
                "name": "Reallocated_Sector_Ct",
                "value": 100,
                "worst": 100,
                "thresh": 10,
                "raw": 5,
            }
        },
        "nvme": {},
    }

    def realloc_check(ctx):
        checks = storage._smart_checks({"name": "sda", "smart": smart}, ctx)
        return next(c for c in checks if c.id == "storage.reallocated.sda")

    check = realloc_check(ctx_factory())
    assert check.status is Status.WARN
    assert check.severity is Severity.MEDIUM

    check = realloc_check(ctx_factory(disk_realloc_fail=3))
    assert check.status is Status.FAIL
    assert check.severity is Severity.HIGH

    check = realloc_check(ctx_factory(disk_realloc_warn=10))
    assert check.status is Status.WARN
    assert check.severity is Severity.LOW


def test_smart_unavailable_when_tool_missing(ctx_factory) -> None:
    disk = {"name": "sda", "smart": {"ok": False, "missing": True}}
    checks = storage._smart_checks(disk, ctx_factory())
    health = next(c for c in checks if c.id == "storage.health.sda")

    assert health.status is Status.UNAVAILABLE
    assert "smartctl" in health.evidence
    assert "Instalar smartmontools" in health.recommendation


def test_no_disks_is_a_failure(ctx_factory) -> None:
    checks = storage.analyze({"disks": [], "dmesg": "sin errores"}, ctx_factory())
    detected = next(c for c in checks if c.id == "storage.detected")

    assert detected.status is Status.FAIL
    assert detected.severity is Severity.HIGH
