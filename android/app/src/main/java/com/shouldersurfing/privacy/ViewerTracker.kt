package com.shouldersurfing.privacy

data class FaceBox(val left: Int, val top: Int, val right: Int, val bottom: Int) {
    val width: Int
        get() = (right - left).coerceAtLeast(0)

    val height: Int
        get() = (bottom - top).coerceAtLeast(0)

    val centerX: Float
        get() = (left + right) / 2f

    val centerY: Float
        get() = (top + bottom) / 2f
}

data class FaceDetection(
    val box: FaceBox,
    val detectorTrackId: Int?,
    val yawDegrees: Float?,
    val pitchDegrees: Float?,
)

data class ViewerState(
    val id: Int,
    val box: FaceBox,
    val isPrimary: Boolean,
    val isApproved: Boolean?,
    val isFacingDisplay: Boolean?,
)

data class ViewerSnapshot(
    val viewers: List<ViewerState>,
    val primaryViewerId: Int?,
    val pendingViewerIds: List<Int>,
    val unapprovedViewerIds: List<Int>,
    val facingUnapprovedCount: Int,
) {
    val riskScore: Int
        get() {
            val baseScore = when (unapprovedViewerIds.size) {
                0 -> 0
                1 -> 60
                else -> 90
            }
            return (baseScore + facingUnapprovedCount * 10).coerceAtMost(100)
        }
}

class ViewerTracker(
    private val activeGraceMs: Long = 3_000L,
    private val reidentificationGraceMs: Long = 60_000L,
) {
    private data class Track(
        val id: Int,
        var box: FaceBox,
        var detectorTrackId: Int?,
        var lastSeenMs: Long,
        var yawDegrees: Float?,
        var pitchDegrees: Float?,
    )

    private val tracks = linkedMapOf<Int, Track>()
    private val decisions = mutableMapOf<Int, Boolean>()
    private var nextId = 1
    private var primaryId: Int? = null

    @Synchronized
    fun update(detections: List<FaceDetection>, nowMs: Long): ViewerSnapshot {
        pruneExpiredTracks(nowMs)
        val assignedTrackIds = mutableSetOf<Int>()

        for (detection in detections) {
            if (detection.box.width == 0 || detection.box.height == 0) continue
            val track = findTrack(detection, nowMs, assignedTrackIds)
                ?: Track(
                    id = nextId++,
                    box = detection.box,
                    detectorTrackId = detection.detectorTrackId,
                    lastSeenMs = nowMs,
                    yawDegrees = detection.yawDegrees,
                    pitchDegrees = detection.pitchDegrees,
                ).also { tracks[it.id] = it }

            track.box = detection.box
            track.detectorTrackId = detection.detectorTrackId
            track.lastSeenMs = nowMs
            track.yawDegrees = detection.yawDegrees
            track.pitchDegrees = detection.pitchDegrees
            assignedTrackIds += track.id
            if (primaryId == null) primaryId = track.id
        }

        return buildSnapshot(nowMs)
    }

    @Synchronized
    fun resolveNextPending(approved: Boolean, nowMs: Long): ViewerSnapshot {
        val pendingId = buildSnapshot(nowMs).pendingViewerIds.firstOrNull()
        if (pendingId != null) decisions[pendingId] = approved
        return buildSnapshot(nowMs)
    }

    @Synchronized
    fun snapshot(nowMs: Long): ViewerSnapshot {
        pruneExpiredTracks(nowMs)
        return buildSnapshot(nowMs)
    }

    private fun findTrack(
        detection: FaceDetection,
        nowMs: Long,
        assignedTrackIds: Set<Int>,
    ): Track? {
        val detectorMatch = detection.detectorTrackId?.let { detectorId ->
            tracks.values.firstOrNull {
                it.id !in assignedTrackIds &&
                    it.detectorTrackId == detectorId &&
                    nowMs - it.lastSeenMs < reidentificationGraceMs &&
                    resemblesSameFace(it.box, detection.box)
            }
        }
        if (detectorMatch != null) return detectorMatch

        return tracks.values
            .asSequence()
            .filter {
                it.id !in assignedTrackIds &&
                    nowMs - it.lastSeenMs < reidentificationGraceMs &&
                    resemblesSameFace(it.box, detection.box)
            }
            .minByOrNull { distanceSquared(it.box, detection.box) }
    }

    private fun pruneExpiredTracks(nowMs: Long) {
        val expiredIds = tracks.values
            .filter { nowMs - it.lastSeenMs >= reidentificationGraceMs }
            .map { it.id }
        for (id in expiredIds) {
            tracks.remove(id)
            decisions.remove(id)
        }
    }

    private fun buildSnapshot(nowMs: Long): ViewerSnapshot {
        val activeTracks = tracks.values
            .filter { nowMs - it.lastSeenMs <= activeGraceMs }
            .sortedBy { it.id }
        val viewers = activeTracks.map { track ->
            val yaw = track.yawDegrees
            val pitch = track.pitchDegrees
            ViewerState(
                id = track.id,
                box = track.box,
                isPrimary = track.id == primaryId,
                isApproved = if (track.id == primaryId) true else decisions[track.id],
                isFacingDisplay = if (yaw == null || pitch == null) {
                    null
                } else {
                    kotlin.math.abs(yaw) <= 25f && kotlin.math.abs(pitch) <= 20f
                },
            )
        }
        val pendingIds = viewers
            .filter { !it.isPrimary && it.isApproved == null }
            .map { it.id }
        val unapproved = viewers
            .filter { !it.isPrimary && it.isApproved != true }

        return ViewerSnapshot(
            viewers = viewers,
            primaryViewerId = primaryId,
            pendingViewerIds = pendingIds,
            unapprovedViewerIds = unapproved.map { it.id },
            facingUnapprovedCount = unapproved.count { it.isFacingDisplay == true },
        )
    }

    private fun resemblesSameFace(previous: FaceBox, current: FaceBox): Boolean {
        if (previous.width == 0 || previous.height == 0 || current.width == 0 || current.height == 0) {
            return false
        }
        val widthRatio = current.width.toFloat() / previous.width
        val heightRatio = current.height.toFloat() / previous.height
        if (widthRatio !in 0.35f..2.8f || heightRatio !in 0.35f..2.8f) return false

        val maxDimension = maxOf(previous.width, previous.height, current.width, current.height)
        val dx = previous.centerX - current.centerX
        val dy = previous.centerY - current.centerY
        return dx * dx + dy * dy <= maxDimension * maxDimension * 0.64f
    }

    private fun distanceSquared(first: FaceBox, second: FaceBox): Float {
        val dx = first.centerX - second.centerX
        val dy = first.centerY - second.centerY
        return dx * dx + dy * dy
    }
}
