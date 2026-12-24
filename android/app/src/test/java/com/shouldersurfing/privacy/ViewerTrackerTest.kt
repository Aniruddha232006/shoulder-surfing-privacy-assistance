package com.shouldersurfing.privacy

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ViewerTrackerTest {
    @Test
    fun stableTrackDoesNotCreateRepeatedPendingViewers() {
        val tracker = ViewerTracker()

        val first = tracker.update(
            listOf(face(20, 20, detectorId = 1), face(220, 20, detectorId = 2)),
            0L,
        )
        val next = tracker.update(
            listOf(face(22, 21, detectorId = 1), face(218, 20, detectorId = 2)),
            500L,
        )

        assertEquals(1, first.pendingViewerIds.size)
        assertEquals(first.pendingViewerIds, next.pendingViewerIds)
        assertEquals(1, next.unapprovedViewerIds.size)
    }

    @Test
    fun temporarilyLostViewerRetainsApprovalAndIdentity() {
        val tracker = ViewerTracker()
        tracker.update(listOf(face(20, 20, detectorId = 1), face(220, 20, detectorId = 2)), 0L)
        tracker.resolveNextPending(approved = true, nowMs = 0L)

        val duringGrace = tracker.update(listOf(face(22, 21, detectorId = 1)), 4_000L)
        val returned = tracker.update(
            listOf(face(24, 22, detectorId = 1), face(223, 20, detectorId = 2)),
            8_000L,
        )

        assertEquals(1, duringGrace.viewers.size)
        assertTrue(returned.unapprovedViewerIds.isEmpty())
        assertEquals(true, returned.viewers.first { !it.isPrimary }.isApproved)
    }

    @Test
    fun expiredTracksReturnAsNewPendingViewers() {
        val tracker = ViewerTracker()
        tracker.update(listOf(face(20, 20, detectorId = 1), face(220, 20, detectorId = 2)), 0L)
        tracker.resolveNextPending(approved = true, nowMs = 0L)

        val snapshot = tracker.update(
            listOf(face(20, 20, detectorId = 1), face(220, 20, detectorId = 3)),
            60_000L,
        )

        assertEquals(2, snapshot.pendingViewerIds.size)
        assertEquals(2, snapshot.unapprovedViewerIds.size)
    }

    @Test
    fun riskScoreMatchesDesktopEscalationForMultipleViewers() {
        val tracker = ViewerTracker()
        val snapshot = tracker.update(
            listOf(
                face(20, 20, detectorId = 1),
                face(220, 20, detectorId = 2),
                face(420, 20, detectorId = 3),
            ),
            0L,
        )

        assertEquals(2, snapshot.unapprovedViewerIds.size)
        assertEquals(2, snapshot.facingUnapprovedCount)
        assertEquals(100, snapshot.riskScore)
    }

    @Test
    fun facingAdditionalViewerAddsTenPointsToSingleViewerRisk() {
        val tracker = ViewerTracker()
        val snapshot = tracker.update(
            listOf(face(20, 20, detectorId = 1), face(220, 20, detectorId = 2)),
            0L,
        )

        assertEquals(1, snapshot.unapprovedViewerIds.size)
        assertEquals(70, snapshot.riskScore)
    }

    @Test
    fun riskScoreUsesNinetyPointBaseForMultipleTurnedAwayViewers() {
        val tracker = ViewerTracker()
        val snapshot = tracker.update(
            listOf(
                face(20, 20, detectorId = 1),
                face(220, 20, detectorId = 2, yaw = 40f),
                face(420, 20, detectorId = 3, yaw = -40f),
            ),
            0L,
        )

        assertEquals(0, snapshot.facingUnapprovedCount)
        assertEquals(90, snapshot.riskScore)
    }

    @Test
    fun degenerateBoxesAreIgnored() {
        val tracker = ViewerTracker()
        tracker.update(listOf(face(20, 20, detectorId = null)), 0L)

        val snapshot = tracker.update(
            listOf(FaceDetection(FaceBox(22, 20, 22, 50), null, 0f, 0f)),
            500L,
        )

        assertFalse(snapshot.viewers.any { it.box.width == 0 })
    }

    private fun face(
        x: Int,
        y: Int,
        detectorId: Int?,
        yaw: Float = 0f,
        pitch: Float = 0f,
    ) = FaceDetection(
        box = FaceBox(x, y, x + 100, y + 120),
        detectorTrackId = detectorId,
        yawDegrees = yaw,
        pitchDegrees = pitch,
    )
}
