"""Every command must at least render --help — the broadest cheap smoke test."""

from __future__ import annotations

import pytest
from typer.main import get_command
from typer.testing import CliRunner

from igcli.cli import app

runner = CliRunner()
root = get_command(app)


def _all_commands():
    cmds = []
    for gname, gcmd in sorted(root.commands.items()):
        if hasattr(gcmd, "commands"):
            for cname in sorted(gcmd.commands):
                cmds.append((gname, cname))
        else:
            cmds.append((gname, None))
    return cmds


COMMANDS = _all_commands()


def test_command_count():
    # guard against commands silently disappearing
    assert len(COMMANDS) >= 100


@pytest.mark.parametrize("group,command", COMMANDS, ids=[f"{g} {c or ''}".strip() for g, c in COMMANDS])
def test_help_renders(group, command):
    args = [group] + ([command] if command else []) + ["--help"]
    result = runner.invoke(app, args)
    assert result.exit_code == 0, f"{group} {command} --help failed: {result.output[-500:]}"


def test_root_help():
    assert runner.invoke(app, ["--help"]).exit_code == 0


def test_version():
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
