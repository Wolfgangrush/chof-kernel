"""
Tests for the CHOF-Kernel CLI entry point and subcommands.
"""

from dataclasses import replace

import pytest

from chof_kernel import __version__
from chof_kernel.audit import AuditLog
from chof_kernel.cli import main
from chof_kernel.kernel import GateState
from chof_kernel.simulator import list_scenarios, run_scenario as real_run_scenario


def test_cli_version(capsys):
    rc = main(["version"])
    assert rc == 0
    out = capsys.readouterr().out
    assert f"chof-kernel {__version__}" in out


def test_cli_scenarios(capsys):
    rc = main(["scenarios"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Available engagement scenarios:" in out
    for name in list_scenarios():
        assert name in out


def test_cli_run_known_scenario_and_export(tmp_path, capsys):
    export_path = tmp_path / "audit.json"
    rc = main(["run", "mq9_clean_engagement", "--export", str(export_path)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "SCENARIO: mq9_clean_engagement" in out
    assert "Chain verification: PASS" in out
    assert export_path.exists()
    _, ok, _ = AuditLog.load_for_verification(export_path)
    assert ok


def test_cli_run_unknown_scenario_returns_2(capsys):
    rc = main(["run", "does_not_exist"])
    assert rc == 2
    err = capsys.readouterr().err
    assert "ERROR:" in err


def test_cli_run_all(capsys):
    rc = main(["run-all"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "SUMMARY: 5 steps PASS, 0 steps FAIL across 5 scenarios." in out


def test_cli_missing_subcommand_exits():
    with pytest.raises(SystemExit) as exc_info:
        main([])
    assert exc_info.value.code != 0


def test_cli_run_returns_nonzero_on_step_mismatch(monkeypatch, capsys):
    def _mismatched(name: str):
        kernel, log, scenario, decisions = real_run_scenario(name)
        wrong_state = (
            GateState.RED
            if decisions[0].state != GateState.RED
            else GateState.GREEN
        )
        bad_decisions = [replace(decisions[0], state=wrong_state), *decisions[1:]]
        return kernel, log, scenario, bad_decisions

    monkeypatch.setattr("chof_kernel.cli.run_scenario", _mismatched)
    rc = main(["run", "mq9_clean_engagement"])
    assert rc == 1
    out = capsys.readouterr().out
    assert "Match: FAIL" in out


def test_cli_run_returns_nonzero_on_audit_failure(monkeypatch, capsys):
    monkeypatch.setattr(AuditLog, "verify", lambda self: (False, "tampered"))
    rc = main(["run", "mq9_clean_engagement"])
    assert rc == 1
    out = capsys.readouterr().out
    assert "Chain verification: FAIL" in out


def test_cli_run_all_returns_nonzero_on_audit_failure(monkeypatch, capsys):
    monkeypatch.setattr(AuditLog, "verify", lambda self: (False, "tampered"))
    rc = main(["run-all"])
    assert rc == 1
    out = capsys.readouterr().out
    assert "audit-chain: FAIL" in out
