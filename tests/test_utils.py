from __future__ import annotations

import sys

from hwdoctor.core.utils import (
    CommandResult,
    find_any,
    human_bytes,
    parse_os_release,
    read_float,
    read_int,
    read_lines,
    read_text,
    run,
    safe_json,
    split_key_values,
    truncate,
    which,
)


def test_find_any_returns_full_lines_once() -> None:
    text = "line one error\nline two ok\nline three error\n"
    found = find_any(text, [r"error"])
    assert found == ["line one error", "line three error"]


def test_find_any_ignores_invalid_patterns() -> None:
    assert find_any("hello error", ["[invalid", "error"]) == ["hello error"]


def test_find_any_empty() -> None:
    assert find_any("todo correcto", [r"error"]) == []


def test_human_bytes() -> None:
    assert human_bytes(0) == "0.0 B"
    assert human_bytes(1024) == "1.0 KiB"
    assert human_bytes(1024**3) == "1.0 GiB"
    assert human_bytes(None) == "?"


def test_truncate() -> None:
    assert truncate("a  b\n c", 20) == "a b c"
    assert len(truncate("x" * 200, 20)) == 20


def test_parse_os_release(tmp_path) -> None:
    path = tmp_path / "os-release"
    path.write_text('NAME="TestOS"\nPRETTY_NAME="Test OS 1.0"\n# comentario\n')
    data = parse_os_release(str(path))
    assert data["NAME"] == "TestOS"
    assert data["PRETTY_NAME"] == "Test OS 1.0"


def test_read_helpers(tmp_path) -> None:
    path = tmp_path / "value"
    path.write_text("36.5\n")
    assert read_float(path) == 36.5
    assert read_text(path) == "36.5"
    assert read_lines(path) == ["36.5"]
    assert read_text(tmp_path / "missing") is None
    assert read_float(tmp_path / "missing") is None
    assert read_lines(tmp_path / "missing") == []


def test_read_int_accepts_padded_decimals(tmp_path) -> None:
    path = tmp_path / "count"
    path.write_text("0008\n")
    assert read_int(path) == 8
    path.write_text("010\n")
    assert read_int(path) == 10
    path.write_text("no numero\n")
    assert read_int(path) is None
    assert read_int(tmp_path / "missing") is None


def test_safe_json() -> None:
    assert safe_json('{"a": 1}') == {"a": 1}
    assert safe_json("[1, 2]") == [1, 2]
    assert safe_json("no json") is None
    assert safe_json(None) is None


def test_split_key_values() -> None:
    assert split_key_values("driver= e1000e\nversion= 1.2\n") == {
        "driver": "e1000e",
        "version": "1.2",
    }


def test_command_result_properties() -> None:
    ok = CommandResult(args=["true"], rc=0, out="salida\n")
    assert ok.ok
    assert ok.text == "salida"
    missing = CommandResult(args=["herramienta"], missing=True)
    assert not missing.ok
    assert "herramienta" in missing.error_hint()
    timeout = CommandResult(args=["lento"], timed_out=True)
    assert "tiempo" in timeout.error_hint()
    failed = CommandResult(args=["x"], rc=2, err="linea 1\nlinea 2")
    assert failed.error_hint() == "linea 2"


def test_run_never_raises() -> None:
    result = run([sys.executable, "-c", "print('ok')"])
    assert result.ok
    assert result.text == "ok"
    missing = run(["hwdoctor-comando-inexistente-xyz"])
    assert missing.missing
    assert not missing.ok
    assert run([]).rc == 2


def test_which() -> None:
    assert which(sys.executable) is not None
    assert which("hwdoctor-comando-inexistente-xyz") is None
