"""R28: the audit seat must prove at least seven days of logs, not merely that a collector ran."""
import gzip
import importlib.util
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]


def load_module():
    spec = importlib.util.spec_from_file_location("cloud_log_retention", REPO / "ops" / "cloud_log_retention.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix == ".gz":
        path.write_bytes(gzip.compress(text.encode("utf-8")))
    else:
        path.write_text(text, encoding="utf-8")
    return path


def test_journal_and_both_nginx_formats_have_a_real_oldest_timestamp(tmp_path):
    clr = load_module()
    journal = write(tmp_path / "journal" / "compass.log", "2026-12-20T01:02:03+0800 host compass[1]: started\n")
    access = write(tmp_path / "nginx" / "compass-access.log.2.gz", '127.0.0.1 - - [21/Dec/2026:03:04:05 +0800] "GET / HTTP/1.1" 200 1\n')
    error = write(tmp_path / "nginx" / "compass-error.log", "2026/12/22 04:05:06 [notice] 1#1: started\n")
    now = clr.parse_line("2026-12-28T04:05:06+0800 host x[1]: now")
    rows = clr.measure({"compass": [journal], "nginx-access": [access], "nginx-error": [error]}, now=now)
    assert [round(row.days, 1) for row in rows] == [8.1, 7.0, 6.0]
    assert clr.verdict(rows, required_days=7) == (False, ["nginx-error"])


def test_rotated_nginx_logs_use_the_oldest_file_not_the_newest_one(tmp_path):
    clr = load_module()
    old = write(tmp_path / "compass-access.log.14.gz", 'x [14/Dec/2026:23:58:00 +0800] old\n')
    new = write(tmp_path / "compass-access.log", 'x [28/Dec/2026:00:01:00 +0800] new\n')
    now = clr.parse_line("2026-12-28T00:02:00+0800 host x[1]: now")
    row = clr.measure({"nginx-access": [new, old]}, now=now)[0]
    assert row.days == pytest.approx(13.001, abs=0.01)


def test_missing_or_unreadable_logs_never_count_as_retained(tmp_path):
    clr = load_module()
    rows = clr.measure({"compass": [tmp_path / "missing.log"]}, now=1_800_000_000)
    assert rows[0].oldest is None
    assert clr.verdict(rows) == (False, ["compass"])


def test_tcp_retention_reads_its_actual_append_file_instead_of_an_empty_journal(tmp_path):
    clr = load_module()
    sources = clr.default_sources(tmp_path)
    assert sources["compass-mcp-tcp"] == [tmp_path / "journal" / "compass-mcp-tcp.file.log"]
    assert sources["compass-mcp-http"] == [tmp_path / "journal" / "compass-mcp-http.log"]


def test_cli_prints_one_machine_readable_result_and_per_source_readings(tmp_path, capsys):
    clr = load_module()
    journal = write(tmp_path / "compass.log", "2026-12-28T00:00:00+0800 host compass[1]: started\n")
    sources = {"compass": [journal]}
    rc = clr.main_for(sources, now=clr.parse_line("2026-12-28T01:00:00+0800 host x[1]: now"), required_days=7)
    out = capsys.readouterr().out
    assert rc == 1 and out.startswith("RESULT SHORT required_days=7 sources=1 short=compass\n")
    assert "compass oldest=2026-12-28T00:00:00+0800 days=0.0" in out
