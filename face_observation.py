from dataclasses import dataclass


ACTIVE_TRACK_GRACE_SECONDS = 3.0
TRACK_REIDENTIFICATION_SECONDS = 60.0
MAX_FACING_YAW_DEGREES = 25.0
MAX_FACING_PITCH_DEGREES = 20.0


@dataclass(frozen=True)
class FaceObservation:
    box: tuple[int, int, int, int]
    confidence: float
    track_id: int
    head_yaw_degrees: float | None = None
    head_pitch_degrees: float | None = None

    @property
    def is_facing_display(self) -> bool | None:
        if self.head_yaw_degrees is None or self.head_pitch_degrees is None:
            return None
        return (
            abs(self.head_yaw_degrees) <= MAX_FACING_YAW_DEGREES
            and abs(self.head_pitch_degrees) <= MAX_FACING_PITCH_DEGREES
        )
