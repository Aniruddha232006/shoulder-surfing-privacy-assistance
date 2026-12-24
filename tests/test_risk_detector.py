import unittest

from face_observation import FaceObservation
from risk_detector import PrivacyRiskDetector


def face(track_id, yaw=None, pitch=None):
    return FaceObservation(
        (track_id * 100, 0, 100, 100),
        0.9,
        track_id,
        head_yaw_degrees=yaw,
        head_pitch_degrees=pitch,
    )


class PrivacyRiskDetectorTests(unittest.TestCase):
    def test_one_viewer_is_safe_and_becomes_primary(self):
        detector = PrivacyRiskDetector()

        state = detector.update([face(1)])

        self.assertEqual(state.face_count, 1)
        self.assertEqual(state.additional_observers, 0)
        self.assertEqual(state.primary_track_id, 1)
        self.assertFalse(state.warning)

    def test_unapproved_additional_viewer_triggers_immediate_warning(self):
        detector = PrivacyRiskDetector()
        detector.update([face(1)])

        state = detector.update([face(1), face(2)])

        self.assertEqual(state.additional_observers, 1)
        self.assertEqual(state.unauthorized_track_ids, (2,))
        self.assertEqual(state.risk_score, 60)
        self.assertTrue(state.warning)

    def test_facing_unapproved_viewer_increases_risk_without_clearing_threat(self):
        detector = PrivacyRiskDetector()
        detector.update([face(1)])

        state = detector.update([face(1), face(2, yaw=10, pitch=5)])

        self.assertEqual(state.additional_observers, 1)
        self.assertEqual(state.unauthorized_track_ids, (2,))
        self.assertEqual(state.facing_observer_count, 1)
        self.assertEqual(state.risk_score, 70)
        self.assertTrue(state.warning)

    def test_turned_unapproved_viewer_remains_a_threat(self):
        detector = PrivacyRiskDetector()
        detector.update([face(1)])

        state = detector.update([face(1), face(2, yaw=40, pitch=0)])

        self.assertEqual(state.additional_observers, 1)
        self.assertEqual(state.facing_observer_count, 0)
        self.assertEqual(state.risk_score, 60)
        self.assertTrue(state.warning)

    def test_authorized_viewer_does_not_trigger_warning(self):
        detector = PrivacyRiskDetector()
        detector.update([face(1)])

        state = detector.update([face(1), face(2)], authorized_track_ids={2})

        self.assertEqual(state.face_count, 2)
        self.assertEqual(state.additional_observers, 0)
        self.assertFalse(state.warning)

    def test_unapproved_viewer_remains_a_threat_if_primary_leaves(self):
        detector = PrivacyRiskDetector()
        detector.update([face(1)])
        detector.update([face(1), face(2)])

        state = detector.update([face(2)])

        self.assertEqual(state.additional_observers, 1)
        self.assertEqual(state.unauthorized_track_ids, (2,))
        self.assertTrue(state.warning)

    def test_warning_clears_when_all_additional_viewers_are_approved(self):
        detector = PrivacyRiskDetector()
        detector.update([face(1)])
        detector.update([face(1), face(2)])

        state = detector.update([face(1), face(2)], authorized_track_ids={2})

        self.assertEqual(state.additional_observers, 0)
        self.assertFalse(state.warning)


if __name__ == "__main__":
    unittest.main()
