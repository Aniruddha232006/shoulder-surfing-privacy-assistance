from time import monotonic

import cv2
import mediapipe as mp
import numpy as np
from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QImage

from face_observation import (
    ACTIVE_TRACK_GRACE_SECONDS,
    TRACK_REIDENTIFICATION_SECONDS,
    FaceObservation,
)

_FACE_MODEL_POINTS = np.array(
    [
        (0.0, 0.0, 0.0),
        (0.0, -63.6, -12.5),
        (-43.3, 32.7, -26.0),
        (43.3, 32.7, -26.0),
        (-28.9, -28.9, -24.1),
        (28.9, -28.9, -24.1),
    ],
    dtype=np.float64,
)
_FACE_LANDMARK_INDICES = (1, 152, 33, 263, 61, 291)


class CameraWorker(QThread):
    frame_ready = Signal(object, object)
    error = Signal(str)
    active_track_grace_seconds = ACTIVE_TRACK_GRACE_SECONDS
    track_reidentification_seconds = TRACK_REIDENTIFICATION_SECONDS
    camera_read_failure_timeout_seconds = 2.0

    def __init__(self, camera_index: int = 0, max_width: int = 640):
        super().__init__()
        self.camera_index = camera_index
        self.max_width = max_width
        self._running = False
        self._face_history: list[list[tuple[int, int, int, int]]] = []
        self._stable_faces: list[tuple[int, int, int, int]] = []
        self._stable_face_last_seen: dict[tuple[int, int, int, int], float] = {}
        self._last_observations: list[FaceObservation] = []
        self._track_memory: dict[
            int,
            tuple[tuple[int, int, int, int], float],
        ] = {}
        self._next_track_id = 1

    def run(self) -> None:
        capture = self._open_camera()
        if not capture.isOpened():
            capture.release()
            self.frame_ready.emit(None, [])
            return

        self._running = True
        read_failure_started_at = None
        try:
            with mp.solutions.face_detection.FaceDetection(
                model_selection=1,
                min_detection_confidence=0.65,
            ) as face_detector, mp.solutions.face_mesh.FaceMesh(
                static_image_mode=False,
                max_num_faces=5,
                refine_landmarks=False,
                min_detection_confidence=0.55,
                min_tracking_confidence=0.55,
            ) as face_mesh:
                while self._running:
                    ok, frame = capture.read()
                    if not ok:
                        if read_failure_started_at is None:
                            read_failure_started_at = monotonic()
                        elif (
                            monotonic() - read_failure_started_at
                            >= self.camera_read_failure_timeout_seconds
                        ):
                            message = "Webcam stopped returning frames."
                            self.error.emit(message)
                            self.frame_ready.emit(None, [])
                            break
                        self.msleep(10)
                        continue
                    read_failure_started_at = None

                    frame = cv2.flip(frame, 1)
                    frame = self._resize_for_detection(frame)
                    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                    results = face_detector.process(rgb)
                    face_mesh_results = face_mesh.process(rgb)
                    detections = self._extract_detections(
                        results,
                        frame.shape[1],
                        frame.shape[0],
                    )
                    detected_faces = self._deduplicate_faces(
                        [detection[0] for detection in detections]
                    )
                    confidence_by_box = {
                        detection[0]: detection[1] for detection in detections
                    }
                    head_pose_by_box = self._extract_head_poses(
                        face_mesh_results,
                        detected_faces,
                        frame.shape[1],
                        frame.shape[0],
                    )
                    frame_time = monotonic()
                    faces = self._apply_temporal_filter(
                        detected_faces,
                        timestamp=frame_time,
                    )
                    observations = self._build_observations(
                        faces,
                        detected_faces,
                        confidence_by_box,
                        timestamp=frame_time,
                        head_pose_by_box=head_pose_by_box,
                    )

                    for observation in observations:
                        x, y, width, height = observation.box
                        cv2.rectangle(
                            frame,
                            (x, y),
                            (x + width, y + height),
                            (74, 222, 128),
                            2,
                        )
                        cv2.putText(
                            frame,
                            f"Viewer {observation.track_id}",
                            (x, max(18, y - 8)),
                            cv2.FONT_HERSHEY_SIMPLEX,
                            0.55,
                            (74, 222, 128),
                            2,
                        )

                    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                    height, width, channels = rgb.shape
                    image = QImage(
                        rgb.data,
                        width,
                        height,
                        channels * width,
                        QImage.Format.Format_RGB888,
                    ).copy()
                    self.frame_ready.emit(image, observations)
        except (cv2.error, RuntimeError, ValueError) as error:
            self.error.emit(f"Camera processing failed: {error}")
            self.frame_ready.emit(None, [])
        finally:
            capture.release()
            self._running = False

    def _open_camera(self):
        if self.camera_index >= 0:
            indices = [self.camera_index] + [
                index for index in (0, 1, 2) if index != self.camera_index
            ]
        else:
            indices = [0, 1, 2]

        for index in indices:
            capture = cv2.VideoCapture(index, cv2.CAP_DSHOW)
            capture.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
            capture.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            capture.set(cv2.CAP_PROP_FPS, 30)
            if capture.isOpened():
                return capture
            capture.release()

        return cv2.VideoCapture(0)

    def _resize_for_detection(self, frame):
        height, width = frame.shape[:2]
        if width == self.max_width:
            return frame
        scale = self.max_width / float(width)
        return cv2.resize(
            frame,
            (self.max_width, max(1, int(height * scale))),
            interpolation=cv2.INTER_LINEAR if width < self.max_width else cv2.INTER_AREA,
        )

    def _extract_faces(self, results, frame_width, frame_height):
        return [
            detection[0]
            for detection in self._extract_detections(
                results,
                frame_width,
                frame_height,
            )
        ]

    def _extract_detections(self, results, frame_width, frame_height):
        detections = []
        minimum_size = max(16, int(frame_width * 0.02))

        for detection in results.detections or ():
            if not detection.score or detection.score[0] < 0.65:
                continue

            box = detection.location_data.relative_bounding_box
            left = max(0, min(frame_width - 1, round(box.xmin * frame_width)))
            top = max(0, min(frame_height - 1, round(box.ymin * frame_height)))
            right = max(
                left + 1,
                min(frame_width, round((box.xmin + box.width) * frame_width)),
            )
            bottom = max(
                top + 1,
                min(frame_height, round((box.ymin + box.height) * frame_height)),
            )
            width = right - left
            height = bottom - top

            if width >= minimum_size and height >= minimum_size:
                detections.append(
                    ((left, top, width, height), float(detection.score[0]))
                )

        return detections

    def _deduplicate_faces(self, faces):
        deduplicated = []
        for face in sorted(faces, key=lambda box: box[2] * box[3], reverse=True):
            x, y, width, height = face
            is_duplicate = False
            for kept_x, kept_y, kept_width, kept_height in deduplicated:
                overlap_x = max(
                    0,
                    min(x + width, kept_x + kept_width) - max(x, kept_x),
                )
                overlap_y = max(
                    0,
                    min(y + height, kept_y + kept_height) - max(y, kept_y),
                )
                overlap = overlap_x * overlap_y
                smaller_area = min(width * height, kept_width * kept_height)
                if smaller_area > 0 and overlap / float(smaller_area) > 0.35:
                    is_duplicate = True
                    break
            if not is_duplicate:
                deduplicated.append(face)
        return deduplicated

    def _build_observations(
        self,
        faces,
        detected_faces,
        confidence_by_box,
        timestamp: float | None = None,
        head_pose_by_box: dict[
            tuple[int, int, int, int],
            tuple[float, float],
        ]
        | None = None,
    ) -> list[FaceObservation]:
        current_time = monotonic() if timestamp is None else timestamp
        if head_pose_by_box is None:
            head_pose_by_box = {}
        self._track_memory = {
            track_id: track
            for track_id, track in self._track_memory.items()
            if current_time - track[1] < self.track_reidentification_seconds
        }
        previous_observations = list(self._last_observations)
        observations = []
        used_track_ids = set()
        for face in faces:
            previous_index = next(
                (
                    index
                    for index, observation in enumerate(previous_observations)
                    if self._same_face_track(face, observation.box)
                ),
                None,
            )
            previous = (
                previous_observations.pop(previous_index)
                if previous_index is not None
                else None
            )
            current_face = next(
                (
                    candidate
                    for candidate in detected_faces
                    if self._same_face_track(face, candidate)
                ),
                None,
            )
            if current_face is None and previous is None:
                continue

            track_id = previous.track_id if previous else None
            if track_id is None and current_face is not None:
                track_id = self._find_recent_track(
                    face,
                    current_time,
                    used_track_ids,
                )
            if track_id is None:
                track_id = self._next_track_id
                self._next_track_id += 1
            used_track_ids.add(track_id)
            confidence = (
                confidence_by_box.get(current_face, 0.0)
                if current_face is not None
                else previous.confidence
            )
            head_pose = (
                head_pose_by_box.get(current_face)
                if current_face is not None
                else (previous.head_yaw_degrees, previous.head_pitch_degrees)
            )
            head_yaw, head_pitch = (
                head_pose if head_pose is not None else (None, None)
            )
            observations.append(
                FaceObservation(
                    box=face,
                    confidence=confidence,
                    track_id=track_id,
                    head_yaw_degrees=head_yaw,
                    head_pitch_degrees=head_pitch,
                )
            )
            if current_face is not None:
                self._track_memory[track_id] = (face, current_time)

        self._last_observations = observations
        return observations

    def _extract_head_poses(
        self,
        results,
        detected_faces: list[tuple[int, int, int, int]],
        frame_width: int,
        frame_height: int,
    ) -> dict[tuple[int, int, int, int], tuple[float, float]]:
        poses = {}
        matched_faces = set()
        for face_landmarks in results.multi_face_landmarks or ():
            pose = self._estimate_head_pose(
                face_landmarks,
                frame_width,
                frame_height,
            )
            if pose is None:
                continue

            nose = face_landmarks.landmark[1]
            nose_x = nose.x * frame_width
            nose_y = nose.y * frame_height
            candidates = []
            for index, (x, y, width, height) in enumerate(detected_faces):
                if index in matched_faces:
                    continue
                center_x = x + width / 2
                center_y = y + height / 2
                distance = (
                    abs(nose_x - center_x) / max(width / 2, 1)
                    + abs(nose_y - center_y) / max(height / 2, 1)
                )
                candidates.append((distance, index))
            if not candidates:
                continue

            distance, face_index = min(candidates)
            if distance > 2.0:
                continue
            matched_faces.add(face_index)
            poses[detected_faces[face_index]] = pose
        return poses

    @staticmethod
    def _estimate_head_pose(
        face_landmarks,
        frame_width: int,
        frame_height: int,
    ) -> tuple[float, float] | None:
        if frame_width <= 0 or frame_height <= 0:
            return None
        landmarks = face_landmarks.landmark
        if len(landmarks) <= max(_FACE_LANDMARK_INDICES):
            return None

        image_points = np.array(
            [
                (
                    landmarks[index].x * frame_width,
                    landmarks[index].y * frame_height,
                )
                for index in _FACE_LANDMARK_INDICES
            ],
            dtype=np.float64,
        )
        if not np.isfinite(image_points).all():
            return None

        camera_matrix = np.array(
            [
                [frame_width, 0.0, frame_width / 2],
                [0.0, frame_width, frame_height / 2],
                [0.0, 0.0, 1.0],
            ],
            dtype=np.float64,
        )
        success, rotation_vector, _ = cv2.solvePnP(
            _FACE_MODEL_POINTS,
            image_points,
            camera_matrix,
            np.zeros((4, 1), dtype=np.float64),
            flags=cv2.SOLVEPNP_ITERATIVE,
        )
        if not success:
            return None

        rotation_matrix, _ = cv2.Rodrigues(rotation_vector)
        yaw = np.degrees(
            np.arctan2(
                -rotation_matrix[2, 0],
                np.hypot(rotation_matrix[0, 0], rotation_matrix[1, 0]),
            )
        )
        pitch = np.degrees(
            np.arctan2(rotation_matrix[2, 1], rotation_matrix[2, 2])
        )
        if not np.isfinite((yaw, pitch)).all():
            return None
        return float(yaw), float(pitch)

    def _find_recent_track(
        self,
        face: tuple[int, int, int, int],
        current_time: float,
        used_track_ids: set[int],
    ) -> int | None:
        matching_tracks = []
        for track_id, (previous_box, last_seen) in self._track_memory.items():
            if (
                track_id in used_track_ids
                or current_time - last_seen >= self.track_reidentification_seconds
                or not self._same_face_track(face, previous_box)
            ):
                continue
            matching_tracks.append(
                (self._face_track_distance(face, previous_box), track_id)
            )
        if not matching_tracks:
            return None
        return min(matching_tracks)[1]

    @staticmethod
    def _face_track_distance(first, second) -> float:
        x1, y1, width1, height1 = first
        x2, y2, width2, height2 = second
        center_x1, center_y1 = x1 + width1 / 2, y1 + height1 / 2
        center_x2, center_y2 = x2 + width2 / 2, y2 + height2 / 2
        return (
            abs(center_x1 - center_x2) / max(width1, width2)
            + abs(center_y1 - center_y2) / max(height1, height2)
            + abs(width1 - width2) / max(width1, width2)
            + abs(height1 - height2) / max(height1, height2)
        )

    def _apply_temporal_filter(
        self,
        faces,
        timestamp: float | None = None,
    ):
        current_time = monotonic() if timestamp is None else timestamp
        previous_faces = [
            face
            for face in self._stable_faces
            if current_time - self._stable_face_last_seen.get(face, current_time)
            <= self.active_track_grace_seconds
        ]
        used_previous = set()
        stable_faces = []
        last_seen = {}
        retained_previous_faces = []

        for face in faces:
            match_index = next(
                (
                    index
                    for index, previous in enumerate(previous_faces)
                    if index not in used_previous
                    and self._same_face_track(face, previous)
                ),
                None,
            )
            if match_index is not None:
                used_previous.add(match_index)
                stable_faces.append(face)
                last_seen[face] = current_time
                retained_previous_faces.append(face)
                continue

            recent_matches = sum(
                1
                for previous_faces_in_frame in self._face_history[-3:]
                if any(
                    self._same_face_track(face, previous)
                    for previous in previous_faces_in_frame
                )
            )
            if not self._face_history or recent_matches >= 1:
                stable_faces.append(face)
                last_seen[face] = current_time

        for index, previous in enumerate(previous_faces):
            if index in used_previous:
                continue
            previous_seen = self._stable_face_last_seen.get(previous, current_time)
            if current_time - previous_seen <= self.active_track_grace_seconds:
                stable_faces.append(previous)
                last_seen[previous] = previous_seen
                retained_previous_faces.append(previous)

        self._stable_faces = stable_faces
        self._stable_face_last_seen = last_seen
        self._last_observations = [
            observation
            for observation in self._last_observations
            if any(
                self._same_face_track(observation.box, face)
                for face in retained_previous_faces
            )
        ]

        self._face_history.append(faces)
        if len(self._face_history) > 5:
            self._face_history.pop(0)

        return self._stable_faces

    def _same_face_track(self, first, second):
        x1, y1, width1, height1 = first
        x2, y2, width2, height2 = second
        width_ratio = min(width1, width2) / float(max(width1, width2))
        height_ratio = min(height1, height2) / float(max(height1, height2))
        center_x1, center_y1 = x1 + width1 / 2, y1 + height1 / 2
        center_x2, center_y2 = x2 + width2 / 2, y2 + height2 / 2
        return (
            width_ratio >= 0.35
            and height_ratio >= 0.35
            and abs(center_x1 - center_x2) <= max(width1, width2) * 0.6
            and abs(center_y1 - center_y2) <= max(height1, height2) * 0.55
        )

    def stop(self) -> None:
        self._running = False
