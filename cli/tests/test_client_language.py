"""The language a tool asks for reaches the backend as Accept-Language."""

import sys
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from ca_mcp import client  # noqa: E402


@pytest.fixture
def no_transport():
    client.set_transport(None)
    yield
    client.set_transport(None)


def _sent_headers(language: str | None) -> dict:
    with (
        patch.object(client.requests, "post", Mock()) as post,
        patch.object(client, "get_request_token", return_value="pat"),
    ):
        client.make_post_request("/risk-assessments/", {}, language=language)
    return post.call_args.kwargs["headers"]


def test_a_requested_language_is_sent(no_transport: None) -> None:
    assert _sent_headers("fr")["Accept-Language"] == "fr"


def test_no_language_leaves_the_header_out(no_transport: None) -> None:
    assert "Accept-Language" not in _sent_headers(None)


def test_the_remote_transport_receives_the_language(no_transport: None) -> None:
    transport = Mock()
    client.set_transport(transport)

    client.make_post_request("/risk-assessments/", {}, language="fr")

    assert transport.call_args.kwargs["headers"] == {"Accept-Language": "fr"}
