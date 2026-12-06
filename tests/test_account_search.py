"""account edit --name alias + search users fallback regressions."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from instagrapi.exceptions import ClientError, LoginRequired
from typer.testing import CliRunner

from igcli.cli import app
from igcli.ops import search_places as search_places_op
from igcli.ops import top_search as top_search_op
from igcli.util import resolve_location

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


def test_search_top_uses_mobile_serp_not_removed_web_route(client):
    """search top must not call the legacy www/web/search/topsearch endpoint."""
    client.fbsearch_topsearch_v2.return_value = {"media_grid": {"sections": []}}
    with patch("igcli.commands.search.get_client", return_value=client), \
         patch("igcli.commands.search.persist_session"):
        result = runner.invoke(app, ["search", "top", "nature"])
    assert result.exit_code == 0, result.output
    client.fbsearch_topsearch_v2.assert_called_once_with("nature")
    client.top_search.assert_not_called()


def test_search_top_falls_back_to_flat_mobile_endpoint(client):
    client.fbsearch_topsearch_v2.side_effect = Exception("top_serp degraded")
    client.fbsearch_topsearch_flat.return_value = []
    with patch("igcli.commands.search.get_client", return_value=client), \
         patch("igcli.commands.search.persist_session"):
        result = runner.invoke(app, ["search", "top", "nature"])
    assert result.exit_code == 0, result.output
    client.fbsearch_topsearch_flat.assert_called_once_with("nature")


def test_top_search_graphql_fallback_uses_reversed_query_shape(client):
    """The last-resort web fallback matches the captured Polaris search request."""
    connection_key = "xdt_api__v1__fbsearch__topsearch_connection"
    client.fbsearch_topsearch_v2.side_effect = Exception("serp down")
    client.fbsearch_topsearch_flat.side_effect = Exception("flat down")
    client.generate_uuid.return_value = "00000000-0000-0000-0000-000000000000"
    client.GRAPHQL_PUBLIC_WEB_API_URL = "https://www.instagram.com/api/graphql"
    client.public_doc_id_graphql_request.return_value = {connection_key: {"users": [], "places": [], "hashtags": []}}

    result = top_search_op(client, "nature")

    assert result == {"users": [], "places": [], "hashtags": []}
    args, kwargs = client.public_doc_id_graphql_request.call_args
    assert args[0] == "27706427925724183"
    assert args[1]["hasQuery"] is True
    assert args[1]["data"]["query"] == "nature"
    assert args[1]["data"]["search_surface"] == "web_top_search"
    assert kwargs["headers"]["X-FB-Friendly-Name"] == "PolarisSearchBoxRefetchableQuery"


def test_top_search_graphql_fallback_tries_direct_api_variant(client):
    connection_key = "xdt_api__v1__fbsearch__topsearch_connection"
    client.fbsearch_topsearch_v2.side_effect = Exception("serp down")
    client.fbsearch_topsearch_flat.side_effect = Exception("flat down")
    client.public_doc_id_graphql_request.side_effect = [
        Exception("stale search-box doc_id"),
        {connection_key: {"users": [], "places": [], "hashtags": []}},
    ]

    assert top_search_op(client, "nature") == {"users": [], "places": [], "hashtags": []}
    args, kwargs = client.public_doc_id_graphql_request.call_args_list[1]
    assert args[0] == "40560838120170065"
    assert "hasQuery" not in args[1]
    assert args[1]["data"]["query"] == "nature"
    assert kwargs["headers"]["X-FB-Friendly-Name"] == "PolarisAPITopsearch"


def test_search_places_uses_mobile_places_endpoint_with_geocode_bias(client):
    """search places must not depend on location_search_name → legacy topsearch."""
    from types import SimpleNamespace

    loc = SimpleNamespace(pk=1, name="Paris", city="France", lat=48.8566, lng=2.3522)
    client.fbsearch_places.return_value = [loc]
    with patch("igcli.ops.geocode_place", return_value=(48.8566, 2.3522)), \
         patch("igcli.commands.search.get_client", return_value=client), \
         patch("igcli.commands.search.persist_session"):
        result = runner.invoke(app, ["search", "places", "Paris"])
    assert result.exit_code == 0, result.output
    client.fbsearch_places.assert_called_once_with("Paris", 48.8566, 2.3522)
    client.location_search_name.assert_not_called()
    assert "Paris" in result.output


def test_search_places_web_graphql_fallback_converts_meta_places(client):
    client.fbsearch_places.side_effect = Exception("places down")
    client.public_doc_id_graphql_request.return_value = {
        "ig_place_search": {
            "meta_places": [
                {
                    "id": "123",
                    "best_page_fbid": "456",
                    "latitude": 48.8566,
                    "longitude": 2.3522,
                    "name": "Paris",
                    "subtitle": "France",
                }
            ]
        }
    }
    client.location_search.side_effect = Exception("lat/lng down")
    with patch("igcli.ops.geocode_place", return_value=(48.8566, 2.3522)):
        places = search_places_op(client, "Paris")

    assert len(places) == 1
    assert places[0].pk == 123
    assert places[0].name == "Paris"
    assert places[0].city == "France"
    assert places[0].external_id == 456
    assert places[0].external_id_source == "facebook_places"
    args, kwargs = client.public_doc_id_graphql_request.call_args
    assert args[0] == "39936483222632937"
    assert args[1] == {"request": {"latitude": 48.8566, "longitude": 2.3522, "search_query": "Paris"}}
    assert kwargs["headers"]["X-FB-Friendly-Name"] == "PolarisAPILocationSearchQuery"


def test_search_places_successful_empty_fallback_returns_empty(client):
    client.fbsearch_places.side_effect = Exception("places down")
    client.public_doc_id_graphql_request.side_effect = Exception("graphql down")
    client.location_search.return_value = []
    with patch("igcli.ops.geocode_place", return_value=(48.8566, 2.3522)):
        assert search_places_op(client, "Paris") == []


def test_search_top_stops_fallback_chain_on_auth_error(client):
    """An expired session must surface as login_required, not a GraphQL traceback."""
    client.fbsearch_topsearch_v2.side_effect = LoginRequired("login_required")
    with pytest.raises(LoginRequired):
        top_search_op(client, "nature")
    client.fbsearch_topsearch_flat.assert_not_called()
    client.public_doc_id_graphql_request.assert_not_called()


def test_search_top_endpoint_failures_surface_as_instagrapi_client_error(client):
    """Replacement-endpoint degradation must follow the CLI error contract, not traceback."""
    client.fbsearch_topsearch_v2.side_effect = Exception("serp down")
    client.fbsearch_topsearch_flat.side_effect = Exception("flat down")
    client.public_doc_id_graphql_request.side_effect = Exception("graphql transport down")
    with pytest.raises(ClientError, match="Web top-search GraphQL failed"):
        top_search_op(client, "nature")


def test_resolve_location_prefers_mobile_places_endpoint(client):
    """Posting with --location should also avoid the removed legacy topsearch route."""
    from types import SimpleNamespace

    loc = SimpleNamespace(pk=1, name="Paris", city="France")
    client.fbsearch_places.return_value = [loc]
    assert resolve_location(client, "Paris") is loc
    client.fbsearch_places.assert_called_once_with("Paris")
    client.location_search_name.assert_not_called()
