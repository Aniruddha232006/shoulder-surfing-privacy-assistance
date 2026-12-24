from dataclasses import dataclass
from typing import Collection, Sequence

from face_observation import FaceObservation


@dataclass(frozen=True)
class PrivacyState:
    face_count: int
    additional_observers: int
    warning: bool
    risk_score: int
    primary_track_id: int | None
    unauthorized_track_ids: tuple[int, ...]
    facing_observer_count: int


class PrivacyRiskDetector:
    def __init__(self, warning_frames: int = 1, clear_frames: int = 1):
        self.warning_frames = warning_frames
        self.clear_frames = clear_frames
        self._warning_count = 0
        self._clear_count = 0
        self._warning_active = False
        self._primary_track_id: int | None = None

    def update(
        self,
        faces: Sequence[FaceObservation],
        authorized_track_ids: Collection[int] = (),
    ) -> PrivacyState:
        observations = list(faces)
        face_count = len(observations)
        if self._primary_track_id is None and observations:
            self._primary_track_id = observations[0].track_id

        unauthorized_track_ids = tuple(
            face.track_id
            for face in observations
            if face.track_id != self._primary_track_id
            and face.track_id not in authorized_track_ids
        )
        additional_observers = len(unauthorized_track_ids)
        facing_observer_count = sum(
            face.track_id in unauthorized_track_ids
            and face.is_facing_display is True
            for face in observations
        )

        if additional_observers:
            self._warning_count += 1
            self._clear_count = 0
        else:
            self._clear_count += 1
            self._warning_count = 0

        if not self._warning_active and self._warning_count >= self.warning_frames:
            self._warning_active = True
        if self._warning_active and self._clear_count >= self.clear_frames:
            self._warning_active = False

        base_risk_score = (
            60 if additional_observers == 1 else 90 if additional_observers > 1 else 0
        )
        risk_score = min(100, base_risk_score + 10 * facing_observer_count)
        return PrivacyState(
            face_count=face_count,
            additional_observers=additional_observers,
            warning=self._warning_active,
            risk_score=risk_score,
            primary_track_id=self._primary_track_id,
            unauthorized_track_ids=unauthorized_track_ids,
            facing_observer_count=facing_observer_count,
        )
