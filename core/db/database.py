"""`Database`: opens the one connection and wires the facades to the generic repository."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import TracebackType

from core.db.connection import Connector
from core.db.facades.day_facade import DAY_SPEC, DayFacade
from core.db.facades.elo_facade import ELO_SPEC, EloFacade
from core.db.facades.match_facade import MATCH_SPEC, MatchFacade
from core.db.facades.settings_facade import SETTINGS_SPEC, SettingsFacade
from core.db.facades.sync_state_facade import SYNC_STATE_SPEC, SyncStateFacade
from core.db.facades.workout_facade import WORKOUT_SPEC, WorkoutFacade
from core.db.repository import Repository
from core.db.schema import init_schema


class Database:
    """Composition root of the storage layer.

    Callers use `db.matches`, `db.days`, ... (the facades) and never see SQL or the connection.
    Create one instance per process (the app does this with `st.cache_resource`). Moving to a
    hosted DB means swapping `Connector`/`Repository` and keeping the facades.
    """

    def __init__(self, path: Path) -> None:
        self._connector = Connector(path)
        try:
            init_schema(self._connector)  # creates, migrates or refuses the file
        except BaseException:
            self._connector.close()  # don't leave the connection open on a refused file
            raise
        self.matches = MatchFacade(Repository(self._connector, MATCH_SPEC))
        self.elo = EloFacade(Repository(self._connector, ELO_SPEC))
        workouts = Repository(self._connector, WORKOUT_SPEC)
        self.days = DayFacade(Repository(self._connector, DAY_SPEC), workouts)
        self.workouts = WorkoutFacade(workouts)
        self.sync_state = SyncStateFacade(Repository(self._connector, SYNC_STATE_SPEC))
        self.settings = SettingsFacade(Repository(self._connector, SETTINGS_SPEC))

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Make several facade calls one atomic write: all are saved, or none if one fails.

        Nested use joins the outer transaction. The connection itself is never exposed.
        """
        with self._connector.transaction():
            yield

    def close(self) -> None:
        self._connector.close()

    def __enter__(self) -> Database:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()
