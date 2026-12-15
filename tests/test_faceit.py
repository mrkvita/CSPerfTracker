from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

import pytest
import requests

from sources.base import EloSource, MatchSource
from sources.faceit import FaceitClient, FaceitError, FaceitSource
from sources.faceit.mapper import parse_match, parse_player

PLAYER_ID = "11111111-2222-3333-4444-555555555555"

# Field names follow FACEIT's CS2 stats response as documented; they have not been checked
# against a real response yet (needs an API key), see BACKLOG F2.
PROFILE = {"player_id": PLAYER_ID, "games": {"cs2": {"faceit_elo": 2100, "skill_level": 10}}}


def stats_item(
    match_id: str = "1-a",
    finished_ms: int = 1_767_000_000_000,
    overrides: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    base = {
        "Match Id": match_id,
        "Match Finished At": str(finished_ms),
        "Map": "de_mirage",
        "Rounds": "24",
        "Kills": "20",
        "Deaths": "15",
        "Assists": "4",
        "ADR": "85.5",
        "Headshots %": "48",
        "Result": "1",
    }
    base.update(overrides or {})
    return {"stats": base}


def test_parse_match_maps_every_field() -> None:
    match = parse_match(stats_item())
    assert match is not None
    assert (match.match_id, match.map, match.rounds) == ("1-a", "de_mirage", 24)
    assert (match.kills, match.deaths, match.assists) == (20, 15, 4)
    assert (match.adr, match.hs_pct, match.won) == (85.5, 48.0, True)
    assert (match.rating, match.kast, match.source) == (None, None, "faceit")
    assert match.played_at == datetime.fromtimestamp(1_767_000_000, UTC)
    assert match.played_at.utcoffset() is not None


@pytest.mark.parametrize(
    "broken",
    [
        {"Match Id": ""},
        {"Map": ""},
        {"Rounds": "0"},
        {"Kills": "-1"},
        {"Kills": "abc"},
        {"Kills": "nan"},
        {"Result": "2"},
        {"Match Finished At": "0"},
    ],
)
def test_parse_match_rejects_invalid(broken: dict[str, str]) -> None:
    assert parse_match(stats_item(overrides=broken)) is None


def test_parse_match_without_stats_is_none() -> None:
    assert parse_match({}) is None
    assert parse_match({"stats": "x"}) is None


def test_optional_stats_become_none_when_invalid() -> None:
    match = parse_match(stats_item(overrides={"ADR": "-3", "Headshots %": "150"}))
    assert match is not None
    assert (match.adr, match.hs_pct) == (None, None)
    gone = stats_item()
    del gone["stats"]["ADR"]
    assert parse_match(gone) is not None


def test_parse_player() -> None:
    profile = parse_player(PROFILE)
    assert profile is not None
    assert (profile.player_id, profile.elo) == (PLAYER_ID, 2100)
    assert parse_player({"player_id": PLAYER_ID, "games": {}}) is not None  # no cs2 -> Elo None
    assert parse_player({"player_id": "../admin"}) is None  # not a plain id
    assert parse_player({}) is None


class FakeClient(FaceitClient):
    """Serves pages of match stats from a list, newest first."""

    def __init__(self, items: list[dict[str, Any]], profile: Mapping[str, Any] = PROFILE) -> None:
        self._items = items
        self._profile = profile
        self.pages: list[tuple[int, int]] = []

    def get_player(self, nickname: str) -> Mapping[str, Any]:
        return self._profile

    def get_match_stats(self, player_id: str, offset: int, limit: int) -> Mapping[str, Any]:
        self.pages.append((offset, limit))
        return {"items": self._items[offset : offset + limit]}


def newest_first(count: int) -> list[dict[str, Any]]:
    return [stats_item(f"m{n}", 1_767_000_000_000 + n * 3_600_000) for n in reversed(range(count))]


def test_source_implements_the_interfaces() -> None:
    source = FaceitSource(FakeClient([]), "nick")
    as_match_source: MatchSource = source  # checked by mypy
    assert as_match_source is source
    assert isinstance(source, EloSource)


def test_fetch_all_oldest_first_across_pages() -> None:
    client = FakeClient(newest_first(250))
    matches = FaceitSource(client, "nick").fetch_matches(None)
    assert len(matches) == 250
    assert matches[0].match_id == "m0"
    assert matches[-1].match_id == "m249"
    assert client.pages == [(0, 100), (100, 100), (200, 100)]


def test_fetch_since_stops_at_the_first_older_match() -> None:
    client = FakeClient(newest_first(250))
    since = datetime.fromtimestamp(1_767_000_000 + 247 * 3600, UTC)
    matches = FaceitSource(client, "nick").fetch_matches(since)
    assert [m.match_id for m in matches] == ["m247", "m248", "m249"]  # includes the boundary
    assert client.pages == [(0, 100)]  # didn't read the older pages


def test_invalid_items_are_skipped_not_fatal() -> None:
    items = [stats_item("ok"), {"stats": {"Match Id": "bad"}}]
    matches = FaceitSource(FakeClient(items), "nick").fetch_matches(None)
    assert [m.match_id for m in matches] == ["ok"]


def test_elo_and_bad_profile() -> None:
    assert FaceitSource(FakeClient([]), "nick").fetch_elo() == 2100
    with pytest.raises(FaceitError, match="unexpected player profile"):
        FaceitSource(FakeClient([], profile={}), "nick").fetch_elo()


def test_missing_credentials_are_reported() -> None:
    with pytest.raises(FaceitError, match="FACEIT_API_KEY"):
        FaceitClient("")
    with pytest.raises(FaceitError, match="FACEIT_NICKNAME"):
        FaceitSource(FakeClient([]), "")


class FakeResponse:
    def __init__(self, status: int, body: object = None, *, bad_json: bool = False) -> None:
        self.status_code = status
        self.ok = status < 400
        self._body = body
        self._bad_json = bad_json

    def json(self) -> object:
        if self._bad_json:
            raise ValueError("no json")
        return self._body


class FakeSession(requests.Session):
    def __init__(self, response: FakeResponse | Exception) -> None:
        super().__init__()
        self.response = response
        self.calls: list[tuple[str, dict[str, object], object]] = []

    # Narrower than requests' own signature on purpose: the client only passes these arguments.
    def get(self, url: str, **kwargs: Any) -> Any:  # type: ignore[override]  # noqa: ANN401
        self.calls.append((url, kwargs["params"], kwargs["timeout"]))
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


def client_with(response: FakeResponse | Exception) -> tuple[FaceitClient, FakeSession]:
    session = FakeSession(response)
    return FaceitClient("s3cret-key", session=session, sleep=lambda _: None), session


def test_client_sends_key_in_header_and_a_timeout() -> None:
    client, session = client_with(FakeResponse(200, PROFILE))
    assert client.get_player("nick") == PROFILE
    url, params, timeout = session.calls[0]
    assert url == "https://open.faceit.com/data/v4/players"
    assert params == {"nickname": "nick", "game": "cs2"}
    assert timeout
    assert session.headers["Authorization"] == "Bearer s3cret-key"


@pytest.mark.parametrize(
    ("status", "text"),
    [
        (401, "rejected the API key"),
        (403, "rejected"),
        (404, "not found"),
        (429, "rate limit"),
        (500, "HTTP 500"),
    ],
)
def test_client_errors_are_readable_and_secret_free(status: int, text: str) -> None:
    client, _ = client_with(FakeResponse(status))
    with pytest.raises(FaceitError, match=text) as info:
        client.get_player("nick")
    assert "s3cret-key" not in str(info.value)


def test_client_network_and_json_errors() -> None:
    client, _ = client_with(requests.ConnectionError("https://x?key=s3cret-key"))
    with pytest.raises(FaceitError, match="Could not reach") as info:
        client.get_player("nick")
    assert "s3cret-key" not in str(info.value)
    assert info.value.__cause__ is None  # the original message may contain the URL
    with pytest.raises(FaceitError, match="not JSON"):
        client_with(FakeResponse(200, bad_json=True))[0].get_player("nick")
    with pytest.raises(FaceitError, match="unexpected"):
        client_with(FakeResponse(200, [1, 2]))[0].get_player("nick")
