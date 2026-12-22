"""Facade for per-user settings: small name -> text values (the last color theme picked, ...)."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from core.db.repository import Repository, TableSpec


@dataclass
class Setting:
    """Storage-internal row shape (not one of the app's record types)."""

    name: str
    value: str


def _to_row(s: Setting) -> tuple[object, ...]:
    return (s.name, s.value)


def _from_row(row: sqlite3.Row) -> Setting:
    return Setting(name=row["name"], value=row["value"])


SETTINGS_SPEC = TableSpec[Setting](
    table="user_settings",
    columns=("name", "value"),
    key=("name",),
    to_row=_to_row,
    from_row=_from_row,
)


class SettingsFacade:
    def __init__(self, repository: Repository[Setting]) -> None:
        self._repo = repository

    def get(self, user_id: str, name: str) -> str | None:
        """The stored value, None if the setting was never set."""
        setting = self._repo.get(user_id, name)
        return None if setting is None else setting.value

    def set(self, user_id: str, name: str, value: str) -> None:
        self._repo.upsert_many(user_id, [Setting(name, value)])
