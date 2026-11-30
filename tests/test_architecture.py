"""Anti-regression architecture gates — machine-enforced module rules:

1. Command modules must not import from each other (no sideways coupling).
2. The MCP server must not import command modules (interfaces are siblings;
   shared logic lives in ops/util/state).
3. No function-body imports of igcli.output/igcli.util in command modules
   (cargo-culted circular-import defenses hide real dependency direction).
4. Private helpers (leading underscore) must not be imported across modules.
"""

from __future__ import annotations

import ast
from pathlib import Path

IGCLI = Path(__file__).parent.parent / "igcli"
COMMANDS = IGCLI / "commands"


def _imports(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            yield node


def test_no_cross_command_imports():
    offenders = []
    for f in COMMANDS.glob("*.py"):
        if f.name == "__init__.py":
            continue
        tree = ast.parse(f.read_text())
        for node in _imports(tree):
            mod = node.module or ""
            if mod.startswith(".") or mod.startswith(".."):
                for alias in node.names:
                    pass  # relative sibling import within commands checked below
            if "commands" in mod:
                offenders.append((f.name, node.lineno, mod))
            # direct sibling import: 'from .feed import x' inside commands/
            if mod in {"feed", "dm", "post", "user", "media", "story", "search", "auth", "account", "activity"} \
               or any(m in mod for m in (".feed", ".dm", ".post", ".user", ".media", ".story", ".search")):
                offenders.append((f.name, node.lineno, mod))
    assert not offenders, f"command modules importing each other: {offenders}"


def test_mcp_does_not_import_commands():
    tree = ast.parse((IGCLI / "mcp_server.py").read_text())
    offenders = [
        (node.lineno, node.module)
        for node in _imports(tree)
        if "commands" in (node.module or "")
    ]
    assert not offenders, f"mcp_server imports command modules: {offenders}"


def test_no_function_body_infra_imports():
    """output/util/state/client must be imported at module top level."""
    offenders = []
    for f in [*COMMANDS.glob("*.py"), IGCLI / "mcp_server.py"]:
        if f.name == "__init__.py":
            continue
        tree = ast.parse(f.read_text())
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for sub in ast.walk(node):
                    if isinstance(sub, ast.ImportFrom) and sub.module:
                        tail = sub.module.lstrip(".").replace("igcli.", "")
                        if tail in {"output", "util", "state", "client"} or \
                           tail.endswith((".output", ".util", ".state", ".client")):
                            offenders.append((f.name, sub.lineno, sub.module))
    assert not offenders, f"function-body infra imports: {offenders}"


def test_no_private_cross_module_imports():
    """Importing _private names across modules is forbidden."""
    offenders = []
    for f in IGCLI.rglob("*.py"):
        if f.parent.name == "tests":
            continue
        tree = ast.parse(f.read_text())
        for node in _imports(tree):
            for alias in node.names:
                if alias.name.startswith("_") and not alias.name.startswith("__"):
                    # allow re-exports within the same module family
                    offenders.append((str(f.relative_to(IGCLI)), node.lineno, alias.name, node.module))
    assert not offenders, f"private cross-module imports: {offenders}"


def test_shared_logic_not_duplicated():
    """The known-drift implementations must live in ops/util, not be reimplemented."""
    mcp_src = (IGCLI / "mcp_server.py").read_text()
    # timeline extraction must come from ops
    assert "feed_items" not in mcp_src, "mcp_server reimplements timeline extraction"
    # user search fallback must come from ops
    assert "web_search_users" not in mcp_src, "mcp_server reimplements search fallback"
