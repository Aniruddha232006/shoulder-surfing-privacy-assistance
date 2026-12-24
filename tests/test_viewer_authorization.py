import unittest

from viewer_authorization import ViewerAuthorizations


class ViewerAuthorizationsTests(unittest.TestCase):
    def test_each_new_viewer_requires_a_decision(self):
        authorizations = ViewerAuthorizations()

        new_viewers = authorizations.update([1, 2], primary_track_id=1)

        self.assertEqual(new_viewers, [2])
        self.assertEqual(authorizations.pending_track_ids, {2})
        self.assertEqual(authorizations.authorized_track_ids, frozenset())

    def test_authorization_survives_absence_for_less_than_one_minute(self):
        authorizations = ViewerAuthorizations()
        authorizations.update([1, 2], primary_track_id=1, timestamp=0.0)
        self.assertTrue(authorizations.decide(2, authorized=True))

        self.assertEqual(
            authorizations.update([1, 2], primary_track_id=1, timestamp=1.0),
            [],
        )
        self.assertEqual(authorizations.authorized_track_ids, {2})

        authorizations.update([1], primary_track_id=1, timestamp=59.9)
        self.assertEqual(authorizations.authorized_track_ids, {2})

    def test_authorization_expires_after_one_minute_and_prompts_again(self):
        authorizations = ViewerAuthorizations()
        authorizations.update([1, 2], primary_track_id=1, timestamp=0.0)
        self.assertTrue(authorizations.decide(2, authorized=True))

        authorizations.update([1], primary_track_id=1, timestamp=60.0)
        self.assertEqual(authorizations.authorized_track_ids, frozenset())
        self.assertEqual(
            authorizations.update([1, 2], primary_track_id=1, timestamp=60.1),
            [2],
        )

    def test_pending_viewer_is_prompted_again_after_leaving(self):
        authorizations = ViewerAuthorizations()
        self.assertEqual(
            authorizations.update([1, 2], primary_track_id=1, timestamp=0.0),
            [2],
        )
        authorizations.update([1], primary_track_id=1, timestamp=1.0)
        self.assertEqual(authorizations.pending_track_ids, frozenset())
        self.assertEqual(
            authorizations.update([1, 2], primary_track_id=1, timestamp=2.0),
            [2],
        )

    def test_denied_viewer_is_not_prompted_again_while_track_is_active(self):
        authorizations = ViewerAuthorizations()
        authorizations.update([1, 2], primary_track_id=1)
        self.assertTrue(authorizations.decide(2, authorized=False))

        self.assertEqual(
            authorizations.update([1, 2], primary_track_id=1),
            [],
        )
        self.assertEqual(authorizations.pending_track_ids, frozenset())
        self.assertEqual(authorizations.authorized_track_ids, frozenset())

    def test_unknown_or_resolved_tracks_cannot_be_decided(self):
        authorizations = ViewerAuthorizations()
        authorizations.update([1, 2], primary_track_id=1)

        self.assertFalse(authorizations.decide(3, authorized=True))
        self.assertTrue(authorizations.decide(2, authorized=True))
        self.assertFalse(authorizations.decide(2, authorized=False))


if __name__ == "__main__":
    unittest.main()
