"""account edit --name alias + search users fallback regressions."""

from __future__ import annotations

from unittest.mock import patch

from typer.testing import CliRunner

from igcli.cli import app

runner = CliRunner()


def test_account_edit_name_alias(client):
    """--name must work as an alias for --full-name (documented in README)."""
    with patch("igcli.commands.account.get_client", return_value=client), \
         patch("igcli.commands.account.persist_session"):
        result = runner.invoke(app, ["account", "edit", "--name", "New Name"])
    assert result.exit_code == 0, result.output
    kwargs = client.account_edit.call_args.kwargs
    assert kwargs["full_name"] == "New Name"


def test_account_edit_full_name_still_works(client):
    with patch("igcli.commands.account.get_client", return_value=client), \
         patch("igcli.commands.account.persist_session"):
        result = runner.invoke(app, ["account", "edit", "--full-name", "New Name"])
    assert result.exit_code == 0, result.output


def test_search_users_fallback_to_web(client):
    """App-endpoint failure falls back to the web endpoint."""
    client.search_users.side_effect = Exception("degraded")
    client.web_search_users.return_value = []
    with patch("igcli.commands.search.get_client", return_value=client), \
         patch("igcli.commands.search.persist_session"):
        result = runner.invoke(app, ["search", "users", "bob"])
    assert result.exit_code == 0, result.output
    client.web_search_users.assert_called_once_with("bob")


def test_search_users_both_fail_clean_error(client):
    """Regression: the both-failed path referenced `err` without importing it."""
    client.search_users.side_effect = Exception("app down")
    client.web_search_users.side_effect = Exception("web down")
    with patch("igcli.commands.search.get_client", return_value=client), \
         patch("igcli.commands.search.persist_session"):
        result = runner.invoke(app, ["search", "users", "bob"])
    assert result.exit_code == 1
    assert "Both app and web search failed" in result.output
    assert "NameError" not in result.output


def test_user_block_does_not_restrict_on_rate_limit(client):
    """RateLimitError must not silently fall back to restrict."""
    from instagrapi.exceptions import RateLimitError

    client.user_id_from_username.return_value = 456
    client.user_block.side_effect = RateLimitError("slow down")
    with patch("igcli.commands.user.get_client", return_value=client), \
         patch("igcli.commands.user.persist_session"):
        result = runner.invoke(app, ["user", "block", "bob"])
    assert result.exit_code == 1
    client.private_request.assert_not_called()
