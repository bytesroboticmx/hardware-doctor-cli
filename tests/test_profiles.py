from __future__ import annotations

from hwdoctor.core.profiles import (
    DEFAULT_PROFILE,
    _deep_merge,
    _matches,
    available_profiles,
    load_profile,
    profile_summary,
)


def test_deep_merge_does_not_mutate_base() -> None:
    base = {"a": 1, "nested": {"x": 1, "y": 2}}
    merged = _deep_merge(base, {"nested": {"y": 3}, "b": 4})

    assert merged == {"a": 1, "b": 4, "nested": {"x": 1, "y": 3}}
    assert base["nested"]["y"] == 2


def test_matches_regex_over_vendor_model_board(machine_factory) -> None:
    profile = {"match": {"vendor": "^Fabrico$", "model": "Modelo"}}
    assert _matches(profile, machine_factory())
    assert not _matches(profile, machine_factory(vendor="Otro"))

    assert not _matches({"match": {}}, machine_factory())
    assert not _matches({"match": {"vendor": "[invalid"}}, machine_factory())


def test_load_profile_picks_specific_profile(machine_factory) -> None:
    profile_id, profile = load_profile(machine_factory(vendor="Google", model="Treeya"))

    assert profile_id == "google-treeya"
    assert profile["thresholds"]["cpu_temp_warn"] == 80
    assert profile["thresholds"]["expect_fan"] is False
    assert profile["known_issues"]
    assert profile["thresholds"]["net_error_warn"] == DEFAULT_PROFILE["thresholds"][
        "net_error_warn"
    ]


def test_load_profile_falls_back_to_default(machine_factory) -> None:
    profile_id, profile = load_profile(machine_factory(vendor="Desconocido"))

    assert profile_id == "default"
    assert profile["thresholds"]["cpu_temp_warn"] == 85
    assert profile["thresholds"]["expect_battery"] is False


def test_user_profile_is_discovered(tmp_path, monkeypatch, machine_factory) -> None:
    monkeypatch.setattr("hwdoctor.core.config.user_profiles_dir", lambda: tmp_path)
    (tmp_path / "custom.yaml").write_text(
        "id: custom\n"
        "description: Perfil de prueba\n"
        "match:\n"
        "  vendor: '^Fabrico$'\n"
        "thresholds:\n"
        "  cpu_temp_warn: 42\n"
    )

    assert any(p["id"] == "custom" for p in available_profiles())
    profile_id, profile = load_profile(machine_factory())
    assert profile_id == "custom"
    assert profile["thresholds"]["cpu_temp_warn"] == 42


def test_profile_summary() -> None:
    assert profile_summary({"id": "x", "description": "Prueba"}) == "x - Prueba"
