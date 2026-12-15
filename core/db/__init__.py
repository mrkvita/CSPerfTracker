"""Storage layer. The app only imports `Database`; tables carry `user_id`."""

from core.db.database import Database

__all__ = ["Database"]
