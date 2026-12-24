import unittest

from privacy_mode import PrivacyMode, should_cover


class PrivacyModeTests(unittest.TestCase):
    def test_monitor_mode_never_covers_apps(self):
        self.assertFalse(
            should_cover(
                PrivacyMode.MONITOR,
                monitoring=True,
                has_unapproved_viewer=True,
                camera_unavailable=True,
            )
        )

    def test_secure_mode_covers_for_unapproved_viewers_and_camera_failure(self):
        self.assertTrue(
            should_cover(
                PrivacyMode.SECURE,
                monitoring=True,
                has_unapproved_viewer=True,
            )
        )
        self.assertTrue(
            should_cover(
                PrivacyMode.SECURE,
                monitoring=True,
                has_unapproved_viewer=False,
                camera_unavailable=True,
            )
        )
        self.assertFalse(
            should_cover(
                PrivacyMode.SECURE,
                monitoring=True,
                has_unapproved_viewer=False,
            )
        )

    def test_always_cover_only_applies_while_monitoring(self):
        self.assertTrue(
            should_cover(
                PrivacyMode.ALWAYS_COVER,
                monitoring=True,
                has_unapproved_viewer=False,
            )
        )
        self.assertFalse(
            should_cover(
                PrivacyMode.ALWAYS_COVER,
                monitoring=False,
                has_unapproved_viewer=True,
            )
        )


if __name__ == "__main__":
    unittest.main()
