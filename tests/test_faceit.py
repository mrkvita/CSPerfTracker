from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

import pytest
import requests

from sources.base import EloSource, MatchSource
from sources.faceit import FaceitClient, FaceitError, FaceitSource
from sources.faceit.client import MAX_OFFSET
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
    base: dict[str, Any] = {
        "Match Id": match_id,
        "Match Finished At": finished_ms,  # a number in the real API, unlike the other stats
        "Map": "de_mirage",
        "Rounds": "24",
        "Kills": "20",
        "Deaths": "15",
        "Assists": "4",
        "ADR": "85.5",
        "Headshots %": "48",
        "Result": "1",
        "Final Score": "13",  # my team's rounds (the other team's = Rounds - Final Score)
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
    assert match.rounds_won == 13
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
        {"Match Finished At": "99999999999999999"},  # would overflow fromtimestamp
        {"Match Finished At": "-5"},
        {"Match Finished At": "32503680000000"},  # year 3000
    ],
)
def test_parse_match_rejects_invalid(broken: dict[str, str]) -> None:
    assert parse_match(stats_item(overrides=broken)) is None


def test_one_bad_timestamp_does_not_abort_the_fetch() -> None:
    items = [stats_item("ok"), stats_item("bad", overrides={"Match Finished At": "9" * 17})]
    matches = FaceitSource(FakeClient(items), "nick").fetch_matches(None)
    assert [m.match_id for m in matches] == ["ok"]


@pytest.mark.parametrize("final_score", ["", "abc", "-1", "25"])  # 25 > the 24 rounds played
def test_parse_match_ignores_an_unusable_score(final_score: str) -> None:
    match = parse_match(stats_item(overrides={"Final Score": final_score}))
    assert match is not None
    assert match.rounds_won is None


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
    """Serves pages of match stats from a list, newest first, with FACEIT's offset limit."""

    def __init__(self, items: list[dict[str, Any]], profile: Mapping[str, Any] = PROFILE) -> None:
        self._items = items
        self._profile = profile
        self.pages: list[tuple[int, int, int | None]] = []

    def get_player(self, nickname: str) -> Mapping[str, Any]:
        return self._profile

    def get_match_stats(
        self, player_id: str, offset: int, limit: int, before_ms: int | None = None
    ) -> Mapping[str, Any]:
        self.pages.append((offset, limit, before_ms))
        if offset > MAX_OFFSET:
            raise FaceitError("FACEIT returned HTTP 400: Offset cannot be greater than 200.")
        older = [
            item
            for item in self._items
            if before_ms is None or item["stats"]["Match Finished At"] < before_ms
        ]
        return {"items": older[offset : offset + limit]}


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
    assert client.pages == [(0, 100, None), (100, 100, None), (200, 100, None)]


def test_history_longer_than_the_offset_limit_is_read_in_windows() -> None:
    client = FakeClient(newest_first(700))
    matches = FaceitSource(client, "nick").fetch_matches(None)
    assert [m.match_id for m in matches] == [f"m{n}" for n in range(700)]  # none lost or doubled
    assert all(offset <= MAX_OFFSET for offset, _, _ in client.pages)
    assert any(before is not None for _, _, before in client.pages)


def test_history_beyond_the_request_cap_is_an_error_not_a_partial_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("sources.faceit.source.MAX_REQUESTS", 4)
    with pytest.raises(FaceitError, match="longer than 4 requests"):
        FaceitSource(FakeClient(newest_first(700)), "nick").fetch_matches(None)


def test_full_window_of_unreadable_matches_is_an_error() -> None:
    items = [stats_item(f"m{n}", overrides={"Kills": "x"}) for n in range(300)]
    with pytest.raises(FaceitError, match="can't be read"):
        FaceitSource(FakeClient(items), "nick").fetch_matches(None)


def test_paging_that_makes_no_progress_is_an_error() -> None:
    class Stuck(FakeClient):
        def get_match_stats(
            self, player_id: str, offset: int, limit: int, before_ms: int | None = None
        ) -> Mapping[str, Any]:
            return super().get_match_stats(player_id, offset, limit, None)  # ignores `to`

    with pytest.raises(FaceitError, match="no progress"):
        FaceitSource(Stuck(newest_first(700)), "nick").fetch_matches(None)


def test_a_match_repeated_across_pages_is_returned_once() -> None:
    # A match that finishes while paging shifts the list, so the last item of one page
    # reappears as the first item of the next.
    items = newest_first(150)
    shifted = FakeClient(items)
    original = shifted.get_match_stats

    def repeating(
        player_id: str, offset: int, limit: int, before_ms: int | None = None
    ) -> Mapping[str, Any]:
        page = dict(original(player_id, offset, limit, before_ms))
        if offset == 100:
            page["items"] = [items[99], *page["items"]]
        return page

    shifted.get_match_stats = repeating  # type: ignore[method-assign]
    matches = FaceitSource(shifted, "nick").fetch_matches(None)
    assert [m.match_id for m in matches] == [f"m{n}" for n in range(150)]


def test_exactly_one_full_window_ends_cleanly() -> None:
    matches = FaceitSource(FakeClient(newest_first(300)), "nick").fetch_matches(None)
    assert len(matches) == 300


def test_fetch_since_stops_at_the_first_older_match() -> None:
    client = FakeClient(newest_first(250))
    since = datetime.fromtimestamp(1_767_000_000 + 247 * 3600, UTC)
    matches = FaceitSource(client, "nick").fetch_matches(since)
    assert [m.match_id for m in matches] == ["m247", "m248", "m249"]  # includes the boundary
    assert client.pages == [(0, 100, None)]  # didn't read the older pages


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


def test_client_closes_its_own_session_but_not_an_injected_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    closed: list[requests.Session] = []
    monkeypatch.setattr(requests.Session, "close", lambda self: closed.append(self))
    with FaceitClient("key") as own:
        pass
    assert closed == [own._session]  # the one it created
    closed.clear()
    injected = requests.Session()
    with FaceitClient("key", session=injected):
        pass
    assert closed == []  # the caller's session stays open
    with pytest.raises(FaceitError), FaceitClient("key"):
        raise FaceitError("boom")
    assert len(closed) == 1  # also closed when the body fails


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


def test_a_404_names_the_endpoint_that_failed() -> None:
    client, _ = client_with(FakeResponse(404))
    with pytest.raises(FaceitError, match="FACEIT_NICKNAME"):
        client.get_player("nick")
    with pytest.raises(FaceitError, match="no CS2 match stats") as info:
        client.get_match_stats(PLAYER_ID, 0, 100)
    assert "FACEIT_NICKNAME" not in str(info.value)  # the player exists, don't blame the nickname


def test_client_error_includes_faceits_own_reason() -> None:
    body = {"errors": [{"message": "Offset cannot be greater than 200.", "code": "err_br0"}]}
    client, _ = client_with(FakeResponse(400, body))
    with pytest.raises(FaceitError, match=r"HTTP 400: Offset cannot be greater than 200\."):
        client.get_player("nick")


def test_client_sends_the_before_timestamp_as_to() -> None:
    client, session = client_with(FakeResponse(200, {"items": []}))
    client.get_match_stats(PLAYER_ID, 0, 100, before_ms=1_767_000_000_000)
    client.get_match_stats(PLAYER_ID, 0, 100)
    assert session.calls[0][1] == {"offset": 0, "limit": 100, "to": 1_767_000_000_000}
    assert "to" not in session.calls[1][1]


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
