"""Suunto client against a fake HTTP session: login, cached key, re-login, errors, raw dump."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
import requests

from sources.suunto import SuuntoClient, SuuntoError
from sources.suunto.client import LOGIN_URL, WORKOUTS_PAGE_SIZE, parse_ndjson
from sources.suunto.totp import TotpConstants, generate_xtotp

EMAIL = "me@example.com"
PASSWORD = "pw-secret"  # noqa: S105 - made-up test value
CONSTANTS = TotpConstants(
    part1="AAECAwQFBgcICQoLDA0ODxAREhMUFRYX",
    part2="GBkaGxwdHh8gISIjJCUmJygpKissLS4v",
    xor_key="dummy-xor-key",
)
NOW_MS = 1_700_000_000_000
ENTRY = {"timestamp": "2026-12-01T07:00:00Z", "entryData": {"bedtimeStart": "x"}}
NDJSON = json.dumps(ENTRY) + "\n\n" + json.dumps(ENTRY) + "\n"


def response(status: int = 200, body: str = "", json_body: Any = None) -> requests.Response:
    r = requests.Response()
    r.status_code = status
    r._content = (json.dumps(json_body) if json_body is not None else body).encode()
    return r


class FakeSession:
    """Plays back queued responses and records each call."""

    def __init__(self, *queued: requests.Response | Exception) -> None:
        self.queue = list(queued)
        self.calls: list[dict[str, Any]] = []

    def request(
        self,
        method: str,
        url: str,
        headers: Mapping[str, str],
        params: Mapping[str, int] | None,
        data: Mapping[str, str] | None,
        timeout: int,
    ) -> requests.Response:
        self.calls.append(
            {"method": method, "url": url, "headers": headers, "params": params, "data": data}
        )
        item = self.queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def close(self) -> None:
        pass


def make_client(session: FakeSession, tmp_path: Path, *, cache_dir: bool = False) -> SuuntoClient:
    return SuuntoClient(
        EMAIL,
        PASSWORD,
        CONSTANTS,
        session=session,  # type: ignore[arg-type]
        session_file=tmp_path / "session.json",
        raw_cache_dir=tmp_path / "raw" if cache_dir else None,
        sleep=lambda _s: None,
        now_ms=lambda: NOW_MS,
    )


def login_ok(key: str = "KEY1") -> requests.Response:
    return response(json_body={"sessionkey": key})


def test_requires_credentials_and_constants(tmp_path: Path) -> None:
    with pytest.raises(SuuntoError, match="SUUNTO_EMAIL"):
        SuuntoClient("", "", CONSTANTS)
    with pytest.raises(SuuntoError, match="SUUNTO_TOTP"):
        SuuntoClient(EMAIL, PASSWORD, TotpConstants("", "", ""))


def test_login_then_export_sends_the_expected_headers(tmp_path: Path) -> None:
    session = FakeSession(login_ok(), response(body=NDJSON))
    entries = make_client(session, tmp_path).get_sleep_export(5)

    assert entries == [ENTRY, ENTRY]
    login, export = session.calls
    code = generate_xtotp(EMAIL, CONSTANTS, NOW_MS)
    assert (login["method"], login["url"]) == ("POST", LOGIN_URL)
    assert login["data"] == {"l": EMAIL, "p": PASSWORD, "version": "2"}
    assert login["headers"]["x-totp"] == code
    assert export["url"] == "https://247.sports-tracker.com/v1/sleep/export"
    assert export["params"] == {"since": 5}
    assert export["headers"]["sttauthorization"] == "KEY1"
    assert export["headers"]["x-totp"] == code
    assert export["headers"]["accept"] == "*/*"


def test_session_key_is_cached_in_a_file_and_reused(tmp_path: Path) -> None:
    make_client(FakeSession(login_ok(), response(body=NDJSON)), tmp_path).get_sleep_export()

    second = FakeSession(response(body=NDJSON))  # no login queued: the cached key is used
    make_client(second, tmp_path).get_sleep_export()
    assert [c["method"] for c in second.calls] == ["GET"]
    assert second.calls[0]["headers"]["sttauthorization"] == "KEY1"


def test_cached_key_of_another_account_is_ignored(tmp_path: Path) -> None:
    (tmp_path / "session.json").write_text(json.dumps({"email": "x@y.z", "sessionkey": "OLD"}))
    session = FakeSession(login_ok(), response(body=NDJSON))
    make_client(session, tmp_path).get_sleep_export()
    assert session.calls[0]["method"] == "POST"


def test_expired_key_logs_in_again_once(tmp_path: Path) -> None:
    (tmp_path / "session.json").write_text(json.dumps({"email": EMAIL, "sessionkey": "OLD"}))
    session = FakeSession(response(401), login_ok("NEW"), response(body=NDJSON))
    assert make_client(session, tmp_path).get_sleep_export() == [ENTRY, ENTRY]
    assert [c["method"] for c in session.calls] == ["GET", "POST", "GET"]
    assert session.calls[2]["headers"]["sttauthorization"] == "NEW"
    assert json.loads((tmp_path / "session.json").read_text())["sessionkey"] == "NEW"


def test_still_rejected_after_a_fresh_login_is_an_error(tmp_path: Path) -> None:
    session = FakeSession(login_ok(), response(401), login_ok("K2"), response(401))
    with pytest.raises(SuuntoError, match="even after a fresh login") as error:
        make_client(session, tmp_path).get_sleep_export()
    assert "TOTP" not in str(error.value)  # internals are not shown
    assert "SUUNTO_PASSWORD" not in str(error.value)  # the login itself worked


def test_bad_login_is_reported_without_secrets(tmp_path: Path) -> None:
    session = FakeSession(response(401))
    with pytest.raises(SuuntoError, match="rejected the login") as error:
        make_client(session, tmp_path).get_sleep_export()
    assert PASSWORD not in str(error.value)
    assert "SUUNTO_EMAIL" in str(error.value) and "TOTP" not in str(error.value)
    assert not (tmp_path / "session.json").exists()


def test_login_without_a_session_key_is_an_error(tmp_path: Path) -> None:
    session = FakeSession(response(json_body={"other": 1}))
    with pytest.raises(SuuntoError, match="no session key"):
        make_client(session, tmp_path).get_sleep_export()


@pytest.mark.parametrize(
    ("status", "text"), [(429, "rate limit"), (500, "HTTP 500")], ids=["429", "500"]
)
def test_http_errors(tmp_path: Path, status: int, text: str) -> None:
    session = FakeSession(login_ok(), response(status))
    with pytest.raises(SuuntoError, match=text):
        make_client(session, tmp_path).get_sleep_export()


def test_network_failure_has_no_details(tmp_path: Path) -> None:
    session = FakeSession(requests.ConnectionError(f"boom {PASSWORD}"))
    with pytest.raises(SuuntoError, match="Could not reach") as error:
        make_client(session, tmp_path).get_sleep_export()
    assert PASSWORD not in str(error.value)


def test_raw_response_is_dumped_when_a_cache_dir_is_given(tmp_path: Path) -> None:
    session = FakeSession(login_ok(), response(body=NDJSON))
    make_client(session, tmp_path, cache_dir=True).get_sleep_export()
    assert (tmp_path / "raw" / "sleep.ndjson").read_text() == NDJSON


def test_parse_ndjson_rejects_bad_lines() -> None:
    assert parse_ndjson("") == []
    with pytest.raises(SuuntoError, match="not JSON"):
        parse_ndjson("{oops")
    with pytest.raises(SuuntoError, match="unexpected"):
        parse_ndjson("[1, 2]")


def test_secrets_are_not_in_the_error_of_a_malformed_line() -> None:
    with pytest.raises(SuuntoError) as error:
        parse_ndjson(f'{{"p": "{PASSWORD}"')
    assert PASSWORD not in str(error.value)


def workouts_page(count: int) -> requests.Response:
    items = [{"activityId": 1, "startTime": 1, "totalTime": 60.0} for _ in range(count)]
    return response(json_body={"error": None, "payload": items, "metadata": {}})


def test_workouts_are_read_page_by_page_until_a_short_page(tmp_path: Path) -> None:
    session = FakeSession(
        login_ok(),
        workouts_page(WORKOUTS_PAGE_SIZE),
        workouts_page(WORKOUTS_PAGE_SIZE),
        workouts_page(3),
    )
    found = make_client(session, tmp_path).get_workouts(7)
    assert len(found) == 2 * WORKOUTS_PAGE_SIZE + 3
    pages = session.calls[1:]
    assert [c["url"] for c in pages] == ["https://api.sports-tracker.com/apiserver/v1/workouts"] * 3
    assert [c["params"] for c in pages] == [
        {"limit": WORKOUTS_PAGE_SIZE, "offset": 0, "since": 7},
        {"limit": WORKOUTS_PAGE_SIZE, "offset": WORKOUTS_PAGE_SIZE, "since": 7},
        {"limit": WORKOUTS_PAGE_SIZE, "offset": 2 * WORKOUTS_PAGE_SIZE, "since": 7},
    ]
    assert pages[0]["headers"]["sttauthorization"] == "KEY1"
    assert pages[0]["headers"]["x-totp"] == generate_xtotp(EMAIL, CONSTANTS, NOW_MS)


def test_no_workouts_is_an_empty_list(tmp_path: Path) -> None:
    assert make_client(FakeSession(login_ok(), workouts_page(0)), tmp_path).get_workouts() == []


@pytest.mark.parametrize(
    "body", ["not json", json.dumps([1]), json.dumps({"payload": "x"}), json.dumps({})]
)
def test_workouts_in_an_unexpected_shape_are_an_error(tmp_path: Path, body: str) -> None:
    session = FakeSession(login_ok(), response(body=body))
    with pytest.raises(SuuntoError, match="workouts"):
        make_client(session, tmp_path).get_workouts()


def test_the_first_workouts_page_is_dumped_when_a_cache_dir_is_given(tmp_path: Path) -> None:
    session = FakeSession(login_ok(), workouts_page(2))
    make_client(session, tmp_path, cache_dir=True).get_workouts()
    assert json.loads((tmp_path / "raw" / "workouts.json").read_text())["payload"]


def test_activity_export_uses_the_wellness_host(tmp_path: Path) -> None:
    session = FakeSession(login_ok(), response(body=NDJSON))
    make_client(session, tmp_path).get_activity_export(9)
    assert session.calls[1]["url"] == "https://247.sports-tracker.com/v1/activity/export"
    assert session.calls[1]["params"] == {"since": 9}
