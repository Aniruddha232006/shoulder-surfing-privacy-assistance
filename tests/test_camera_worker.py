import unittest
from types import SimpleNamespace

import cv2
import numpy as np

import camera_worker
from camera_worker import CameraWorker
from viewer_authorization import ViewerAuthorizations


def make_detection(score, xmin, ymin, width, height):
    box = SimpleNamespace(xmin=xmin, ymin=ymin, width=width, height=height)
    location = SimpleNamespace(relative_bounding_box=box)
    return SimpleNamespace(score=[score], location_data=location)


class CameraWorkerTests(unittest.TestCase):
    def test_face_detection_box_is_converted_to_pixels(self):
        worker = CameraWorker()
        results = SimpleNamespace(
            detections=[make_detection(0.9, 0.2, 0.25, 0.3, 0.4)]
        )

        faces = worker._extract_faces(results, 640, 480)

        self.assertEqual(faces, [(128, 120, 192, 192)])

    def test_low_confidence_detection_is_ignored(self):
        worker = CameraWorker()
        results = SimpleNamespace(
            detections=[make_detection(0.5, 0.2, 0.25, 0.3, 0.4)]
        )

        self.assertEqual(worker._extract_faces(results, 640, 480), [])

    def test_small_distant_candidate_below_minimum_size_is_ignored(self):
        worker = CameraWorker()
        results = SimpleNamespace(
            detections=[make_detection(0.9, 0.2, 0.25, 0.015, 0.03)]
        )

        self.assertEqual(worker._extract_faces(results, 640, 480), [])

    def test_face_box_is_clipped_to_frame_boundaries(self):
        worker = CameraWorker()
        results = SimpleNamespace(
            detections=[make_detection(0.9, -0.05, 0.1, 0.12, 0.15)]
        )
        self.assertEqual(
            worker._extract_faces(results, 1000, 800),
            [(0, 80, 70, 120)],
        )

    def test_head_pose_estimation_recovers_yaw_and_pitch(self):
        width, height = 640, 480
        camera_matrix = np.array(
            [
                [width, 0, width / 2],
                [0, width, height / 2],
                [0, 0, 1],
            ],
            dtype=np.float64,
        )
        translation = np.array([[0.0], [0.0], [600.0]], dtype=np.float64)
        yaw = np.radians(30.0)
        pitch = np.radians(8.0)
        yaw_rotation = np.array(
            [
                [np.cos(yaw), 0.0, np.sin(yaw)],
                [0.0, 1.0, 0.0],
                [-np.sin(yaw), 0.0, np.cos(yaw)],
            ]
        )
        pitch_rotation = np.array(
            [
                [1.0, 0.0, 0.0],
                [0.0, np.cos(pitch), -np.sin(pitch)],
                [0.0, np.sin(pitch), np.cos(pitch)],
            ]
        )
        rotation, _ = cv2.Rodrigues(yaw_rotation @ pitch_rotation)
        image_points, _ = cv2.projectPoints(
            camera_worker._FACE_MODEL_POINTS,
            rotation,
            translation,
            camera_matrix,
            np.zeros((4, 1)),
        )
        landmarks = [SimpleNamespace(x=0.0, y=0.0) for _ in range(300)]
        for index, (x, y) in zip(
            camera_worker._FACE_LANDMARK_INDICES,
            image_points.reshape(-1, 2),
        ):
            landmarks[index] = SimpleNamespace(x=x / width, y=y / height)

        mesh_face = SimpleNamespace(landmark=landmarks)
        yaw, pitch = CameraWorker._estimate_head_pose(mesh_face, width, height)
        nose = landmarks[1]
        face_box = (
            round(nose.x * width) - 50,
            round(nose.y * height) - 50,
            100,
            100,
        )
        poses = CameraWorker()._extract_head_poses(
            SimpleNamespace(multi_face_landmarks=[mesh_face]),
            [face_box],
            width,
            height,
        )
        observation = CameraWorker()._build_observations(
            [face_box],
            [face_box],
            {face_box: 0.9},
            head_pose_by_box=poses,
        )[0]

        self.assertAlmostEqual(yaw, 30.0, delta=0.25)
        self.assertAlmostEqual(pitch, 8.0, delta=0.25)
        self.assertAlmostEqual(observation.head_yaw_degrees, yaw, places=4)
        self.assertAlmostEqual(observation.head_pitch_degrees, pitch, places=4)

    def test_duplicate_face_boxes_are_removed(self):
        worker = CameraWorker()
        faces = worker._deduplicate_faces(
            [
                (100, 80, 120, 140),
                (105, 85, 115, 135),
                (300, 50, 90, 100),
            ]
        )
        self.assertEqual(len(faces), 2)

    def test_face_track_survives_box_size_and_position_change(self):
        worker = CameraWorker()
        first_box = (100, 80, 120, 140)
        first = worker._build_observations(
            [first_box],
            [first_box],
            {first_box: 0.9},
        )[0]
        moved_box = (120, 85, 100, 120)
        moved = worker._build_observations(
            [moved_box],
            [moved_box],
            {moved_box: 0.88},
        )[0]

        self.assertEqual(moved.track_id, first.track_id)

    def test_face_track_survives_short_detection_misses(self):
        worker = CameraWorker()
        face = (100, 80, 120, 140)
        stable = worker._apply_temporal_filter([face])
        initial = worker._build_observations(stable, [face], {face: 0.9})[0]

        for _ in range(7):
            stable = worker._apply_temporal_filter([])
            current = worker._build_observations(stable, [], {})

        self.assertEqual([observation.track_id for observation in current], [initial.track_id])

    def test_dropped_face_is_not_counted_but_can_reuse_its_track(self):
        worker = CameraWorker()
        first_face = (100, 80, 120, 140)
        second_face = (300, 80, 120, 140)
        stable = worker._apply_temporal_filter(
            [first_face, second_face],
            timestamp=0.0,
        )
        initial = worker._build_observations(
            stable,
            [first_face, second_face],
            {first_face: 0.9, second_face: 0.9},
            timestamp=0.0,
        )
        second_track_id = initial[1].track_id

        for timestamp in (1.0, 2.0, 3.1):
            stable = worker._apply_temporal_filter(
                [first_face],
                timestamp=timestamp,
            )
            observations = worker._build_observations(
                stable,
                [first_face],
                {first_face: 0.9},
                timestamp=timestamp,
            )

        self.assertNotIn(second_track_id, {item.track_id for item in observations})

        for timestamp in (59.8, 59.9):
            stable = worker._apply_temporal_filter(
                [first_face, second_face],
                timestamp=timestamp,
            )
            observations = worker._build_observations(
                stable,
                [first_face, second_face],
                {first_face: 0.9, second_face: 0.9},
                timestamp=timestamp,
            )
        self.assertEqual(
            next(item.track_id for item in observations if item.box == second_face),
            second_track_id,
        )

    def test_track_is_new_after_one_minute_without_detection(self):
        worker = CameraWorker()
        face = (100, 80, 120, 140)
        stable = worker._apply_temporal_filter([face], timestamp=0.0)
        initial = worker._build_observations(
            stable,
            [face],
            {face: 0.9},
            timestamp=0.0,
        )[0]

        stable = worker._apply_temporal_filter([], timestamp=3.1)
        self.assertEqual(stable, [])
        self.assertEqual(
            worker._build_observations(stable, [], {}, timestamp=3.1),
            [],
        )
        returned = worker._build_observations(
            [face],
            [face],
            {face: 0.9},
            timestamp=59.9,
        )[0]
        self.assertEqual(returned.track_id, initial.track_id)

        expired_worker = CameraWorker()
        stable = expired_worker._apply_temporal_filter([face], timestamp=0.0)
        expired_initial = expired_worker._build_observations(
            stable,
            [face],
            {face: 0.9},
            timestamp=0.0,
        )[0]
        stable = expired_worker._apply_temporal_filter([], timestamp=3.1)
        expired_worker._build_observations(stable, [], {}, timestamp=3.1)
        returned = expired_worker._build_observations(
            [face],
            [face],
            {face: 0.9},
            timestamp=60.0,
        )[0]
        self.assertNotEqual(returned.track_id, expired_initial.track_id)

    def test_authorized_viewer_keeps_approval_through_one_minute_dropout(self):
        worker = CameraWorker()
        authorizations = ViewerAuthorizations()
        primary_face = (100, 80, 120, 140)
        additional_face = (300, 80, 120, 140)
        stable = worker._apply_temporal_filter(
            [primary_face, additional_face],
            timestamp=0.0,
        )
        initial = worker._build_observations(
            stable,
            [primary_face, additional_face],
            {primary_face: 0.9, additional_face: 0.9},
            timestamp=0.0,
        )
        primary_id, additional_id = (item.track_id for item in initial)
        authorizations.update(
            [primary_id, additional_id],
            primary_id,
            timestamp=0.0,
        )
        self.assertTrue(authorizations.decide(additional_id, authorized=True))

        for timestamp in (1.0, 2.0, 3.1, 30.0):
            stable = worker._apply_temporal_filter(
                [primary_face],
                timestamp=timestamp,
            )
            observations = worker._build_observations(
                stable,
                [primary_face],
                {primary_face: 0.9},
                timestamp=timestamp,
            )
            authorizations.update(
                [item.track_id for item in observations],
                primary_id,
                timestamp=timestamp,
            )

        for timestamp in (59.8, 59.9):
            stable = worker._apply_temporal_filter(
                [primary_face, additional_face],
                timestamp=timestamp,
            )
            returned = worker._build_observations(
                stable,
                [primary_face, additional_face],
                {primary_face: 0.9, additional_face: 0.9},
                timestamp=timestamp,
            )
            new_viewers = authorizations.update(
                [item.track_id for item in returned],
                primary_id,
                timestamp=timestamp,
            )

        self.assertEqual(new_viewers, [])
        self.assertIn(
            additional_id,
            {item.track_id for item in returned},
        )
        self.assertIn(additional_id, authorizations.authorized_track_ids)


if __name__ == "__main__":
    unittest.main()
