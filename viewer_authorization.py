from collections.abc import Collection
from time import monotonic

from face_observation import TRACK_REIDENTIFICATION_SECONDS


class ViewerAuthorizations:
    def __init__(
        self,
        retention_seconds: float = TRACK_REIDENTIFICATION_SECONDS,
    ):
        self.retention_seconds = retention_seconds
        self._decisions: dict[int, bool | None] = {}
        self._last_active: dict[int, float] = {}

    def update(
        self,
        active_track_ids: Collection[int],
        primary_track_id: int | None,
        timestamp: float | None = None,
    ) -> list[int]:
        current_time = monotonic() if timestamp is None else timestamp
        active_ids = set(active_track_ids)
        for track_id, decision in list(self._decisions.items()):
            if track_id == primary_track_id:
                self._decisions.pop(track_id)
                self._last_active.pop(track_id, None)
            elif track_id in active_ids:
                self._last_active[track_id] = current_time
            elif (
                decision is None
                or current_time - self._last_active[track_id] >= self.retention_seconds
            ):
                self._decisions.pop(track_id)
                self._last_active.pop(track_id, None)

        new_viewers = []
        for track_id in active_track_ids:
            if track_id == primary_track_id or track_id in self._decisions:
                continue
            self._decisions[track_id] = None
            self._last_active[track_id] = current_time
            new_viewers.append(track_id)
        return new_viewers

    def decide(self, track_id: int, authorized: bool) -> bool:
        if track_id not in self._decisions or self._decisions[track_id] is not None:
            return False
        self._decisions[track_id] = authorized
        return True

    @property
    def authorized_track_ids(self) -> frozenset[int]:
        return frozenset(
            track_id
            for track_id, decision in self._decisions.items()
            if decision is True
        )

    @property
    def pending_track_ids(self) -> frozenset[int]:
        return frozenset(
            track_id
            for track_id, decision in self._decisions.items()
            if decision is None
        )
