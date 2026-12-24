import sqlite3
from pathlib import Path


class EventStore:
    def __init__(self, database_path: str = "privacy_events.db"):
        self.database_path = str(Path(database_path).resolve())
        self.connection = sqlite3.connect(self.database_path)
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS privacy_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                face_count INTEGER NOT NULL,
                additional_observers INTEGER NOT NULL,
                risk_score INTEGER NOT NULL,
                status TEXT NOT NULL,
                action TEXT NOT NULL
            )
            """
        )
        self.connection.commit()

    def add_event(
        self,
        face_count: int,
        additional_observers: int,
        risk_score: int,
        status: str,
        action: str,
    ) -> None:
        self.connection.execute(
            """
            INSERT INTO privacy_events
            (created_at, face_count, additional_observers, risk_score, status, action)
            VALUES (datetime('now', 'localtime'), ?, ?, ?, ?, ?)
            """,
            (face_count, additional_observers, risk_score, status, action),
        )
        self.connection.commit()

    def recent_events(self, limit: int = 50):
        return self.connection.execute(
            """
            SELECT created_at, face_count, additional_observers, risk_score, status, action
            FROM privacy_events
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()

    def close(self) -> None:
        self.connection.close()
