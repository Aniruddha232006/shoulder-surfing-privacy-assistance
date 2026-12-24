package com.shouldersurfing.privacy

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.Manifest
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.graphics.Color
import android.graphics.PixelFormat
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.provider.Settings
import android.view.Gravity
import android.view.WindowManager
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.ImageProxy
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import androidx.lifecycle.LifecycleService
import com.google.mlkit.vision.common.InputImage
import com.google.mlkit.vision.face.FaceDetection
import com.google.mlkit.vision.face.FaceDetector
import com.google.mlkit.vision.face.FaceDetectorOptions
import java.util.concurrent.ExecutionException
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors
import kotlin.math.roundToInt

class MonitoringService : LifecycleService() {
    private val mainHandler = Handler(Looper.getMainLooper())
    private val tracker = ViewerTracker()
    private lateinit var faceDetector: FaceDetector
    private lateinit var analysisExecutor: ExecutorService
    private lateinit var windowManager: WindowManager
    private var cameraProvider: ProcessCameraProvider? = null
    private var overlayView: LinearLayout? = null
    private var mode = PrivacyMode.SECURE
    private var snapshot = ViewerSnapshot(emptyList(), null, emptyList(), emptyList(), 0)
    private var activityVisible = false
    private var cameraUnavailable = false
    private var isRunning = false
    private var cameraError = ""
    private var overlayError = ""
    private var overlayStateKey: String? = null
    private var lastStatusBroadcastMs = 0L
    private var lastNotificationUpdateMs = 0L

    private val controlReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            when (intent.action) {
                ACTION_UI_VISIBILITY -> {
                    activityVisible = intent.getBooleanExtra(EXTRA_VISIBLE, false)
                    refreshOverlay()
                    publishStatus(force = true)
                }
                ACTION_MODE_CHANGED -> {
                    mode = PrivacyMode.fromStoredValue(intent.getStringExtra(EXTRA_MODE))
                    persistMode()
                    if (mode == PrivacyMode.MONITOR_ONLY) overlayError = ""
                    refreshOverlay()
                    updateForegroundNotification(force = true)
                    publishStatus(force = true)
                }
                ACTION_APPROVE_NEXT -> resolveNextViewer(approved = true)
                ACTION_DENY_NEXT -> resolveNextViewer(approved = false)
            }
        }
    }

    override fun onCreate() {
        super.onCreate()
        windowManager = getSystemService(WINDOW_SERVICE) as WindowManager
        analysisExecutor = Executors.newSingleThreadExecutor()
        faceDetector = FaceDetection.getClient(
            FaceDetectorOptions.Builder()
                .setPerformanceMode(FaceDetectorOptions.PERFORMANCE_MODE_FAST)
                .enableTracking()
                .setMinFaceSize(0.035f)
                .build(),
        )
        mode = PrivacyMode.fromStoredValue(
            getSharedPreferences(PREFERENCES, MODE_PRIVATE).getString(KEY_MODE, null),
        )
        registerControlReceiver()
        createNotificationChannel()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        super.onStartCommand(intent, flags, startId)
        when (intent?.action) {
            ACTION_STOP -> {
                stopMonitoring()
                return START_NOT_STICKY
            }
            ACTION_START -> {
                activityVisible = intent.getBooleanExtra(EXTRA_VISIBLE, false)
                startMonitoring()
            }
        }
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        isRunning = false
        getSharedPreferences(PREFERENCES, MODE_PRIVATE)
            .edit()
            .putBoolean(KEY_RUNNING, false)
            .apply()
        cameraProvider?.unbindAll()
        cameraProvider = null
        removeOverlay()
        unregisterReceiver(controlReceiver)
        faceDetector.close()
        analysisExecutor.shutdown()
        super.onDestroy()
    }

    private fun registerControlReceiver() {
        val filter = IntentFilter().apply {
            addAction(ACTION_UI_VISIBILITY)
            addAction(ACTION_MODE_CHANGED)
            addAction(ACTION_APPROVE_NEXT)
            addAction(ACTION_DENY_NEXT)
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            registerReceiver(controlReceiver, filter, Context.RECEIVER_NOT_EXPORTED)
        } else {
            @Suppress("DEPRECATION")
            registerReceiver(controlReceiver, filter)
        }
    }

    private fun startMonitoring() {
        if (isRunning) return
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) !=
            PackageManager.PERMISSION_GRANTED
        ) {
            failToStart("Camera permission is required to start monitoring.")
            return
        }
        isRunning = true
        getSharedPreferences(PREFERENCES, MODE_PRIVATE)
            .edit()
            .putBoolean(KEY_RUNNING, true)
            .apply()
        try {
            val notification = buildNotification()
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                startForeground(
                    NOTIFICATION_ID,
                    notification,
                    ServiceInfo.FOREGROUND_SERVICE_TYPE_CAMERA,
                )
            } else {
                startForeground(NOTIFICATION_ID, notification)
            }
        } catch (error: SecurityException) {
            failToStart("Android denied camera foreground-service access: ${error.localizedMessage}")
            return
        } catch (error: IllegalStateException) {
            failToStart("Android could not start camera monitoring: ${error.localizedMessage}")
            return
        }
        lastNotificationUpdateMs = SystemClock.elapsedRealtime()
        publishStatus(force = true)
        bindCamera()
    }

    private fun failToStart(message: String) {
        isRunning = false
        cameraUnavailable = true
        cameraError = message
        getSharedPreferences(PREFERENCES, MODE_PRIVATE)
            .edit()
            .putBoolean(KEY_RUNNING, false)
            .apply()
        publishStatus(force = true)
        stopSelf()
    }

    private fun stopMonitoring() {
        isRunning = false
        getSharedPreferences(PREFERENCES, MODE_PRIVATE)
            .edit()
            .putBoolean(KEY_RUNNING, false)
            .apply()
        cameraProvider?.unbindAll()
        cameraProvider = null
        removeOverlay()
        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    private fun bindCamera() {
        val providerFuture = try {
            ProcessCameraProvider.getInstance(this)
        } catch (error: IllegalStateException) {
            reportCameraError("Could not initialize the camera: ${error.localizedMessage}")
            return
        }

        providerFuture.addListener({
            if (!isRunning) return@addListener
            try {
                val provider = providerFuture.get()
                val analysis = ImageAnalysis.Builder()
                    .setTargetResolution(android.util.Size(640, 480))
                    .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
                    .build()
                analysis.setAnalyzer(analysisExecutor, ::analyzeFrame)
                provider.bindToLifecycle(this, CameraSelector.DEFAULT_FRONT_CAMERA, analysis)
                cameraProvider = provider
                cameraUnavailable = false
                cameraError = ""
                publishStatus(force = true)
            } catch (error: ExecutionException) {
                reportCameraError("Could not open the camera: ${error.cause?.localizedMessage ?: error.localizedMessage}")
            } catch (error: InterruptedException) {
                Thread.currentThread().interrupt()
                reportCameraError("Camera startup was interrupted.")
            } catch (error: SecurityException) {
                reportCameraError("Camera access was denied. Check camera permission in Android settings.")
            } catch (error: IllegalStateException) {
                reportCameraError("Could not bind the camera: ${error.localizedMessage}")
            } catch (error: IllegalArgumentException) {
                reportCameraError("The camera does not support this analysis configuration.")
            }
        }, ContextCompat.getMainExecutor(this))
    }

    private fun analyzeFrame(imageProxy: ImageProxy) {
        val mediaImage = imageProxy.image
        if (mediaImage == null) {
            imageProxy.close()
            return
        }

        try {
            val image = InputImage.fromMediaImage(mediaImage, imageProxy.imageInfo.rotationDegrees)
            faceDetector.process(image)
                .addOnSuccessListener(analysisExecutor) { faces ->
                    val detections = faces.map { face ->
                        FaceDetection(
                            box = FaceBox(
                                face.boundingBox.left,
                                face.boundingBox.top,
                                face.boundingBox.right,
                                face.boundingBox.bottom,
                            ),
                            detectorTrackId = face.trackingId,
                            yawDegrees = face.headEulerAngleY,
                            pitchDegrees = face.headEulerAngleX,
                        )
                    }
                    val updated = tracker.update(detections, SystemClock.elapsedRealtime())
                    mainHandler.post {
                        if (isRunning) {
                            snapshot = updated
                            cameraUnavailable = false
                            cameraError = ""
                            refreshOverlay()
                            updateForegroundNotification()
                            publishStatus()
                        }
                    }
                }
                .addOnFailureListener(analysisExecutor) { error ->
                    reportCameraError("Face detection failed: ${error.localizedMessage ?: "unknown error"}")
                }
                .addOnCompleteListener(analysisExecutor) {
                    imageProxy.close()
                }
        } catch (error: IllegalArgumentException) {
            imageProxy.close()
            reportCameraError("Could not process a camera frame: ${error.localizedMessage}")
        }
    }

    private fun resolveNextViewer(approved: Boolean) {
        snapshot = tracker.resolveNextPending(approved, SystemClock.elapsedRealtime())
        refreshOverlay()
        updateForegroundNotification(force = true)
        publishStatus(force = true)
    }

    private fun reportCameraError(message: String) {
        mainHandler.post {
            cameraUnavailable = true
            cameraError = message
            refreshOverlay()
            updateForegroundNotification(force = true)
            publishStatus(force = true)
        }
    }

    private fun refreshOverlay() {
        if (!isRunning) {
            removeOverlay()
            return
        }
        val hasThreat = snapshot.unapprovedViewerIds.isNotEmpty()
        val shouldCover = when (mode) {
            PrivacyMode.MONITOR_ONLY -> false
            PrivacyMode.SECURE -> hasThreat || cameraUnavailable
            PrivacyMode.ALWAYS_COVER -> true
        }
        if (!shouldCover || activityVisible) {
            removeOverlay()
            return
        }
        if (!Settings.canDrawOverlays(this)) {
            removeOverlay()
            overlayError = "Display-over-other-apps permission was removed; screen cover is unavailable."
            publishStatus(force = true)
            return
        }
        overlayError = ""

        val view = overlayView ?: createOverlay().also { overlay ->
            val params = WindowManager.LayoutParams(
                WindowManager.LayoutParams.MATCH_PARENT,
                WindowManager.LayoutParams.MATCH_PARENT,
                WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
                WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,
                PixelFormat.OPAQUE,
            ).apply {
                gravity = Gravity.TOP or Gravity.START
            }
            try {
                windowManager.addView(overlay, params)
                overlayView = overlay
            } catch (error: SecurityException) {
                overlayError = "Android denied the display overlay. Re-enable its permission in settings."
                publishStatus(force = true)
                return
            } catch (error: WindowManager.BadTokenException) {
                overlayError = "Android could not display the privacy cover."
                publishStatus(force = true)
                return
            }
        }
        renderOverlay(view)
    }

    private fun createOverlay(): LinearLayout {
        return LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setPadding(dp(32), dp(32), dp(32), dp(32))
            setBackgroundColor(Color.rgb(5, 8, 15))
        }
    }

    private fun renderOverlay(view: LinearLayout) {
        val stateKey = listOf(
            mode.storedValue,
            cameraUnavailable.toString(),
            cameraError,
            snapshot.pendingViewerIds.size.toString(),
            snapshot.unapprovedViewerIds.size.toString(),
        ).joinToString("|")
        if (overlayStateKey == stateKey) return
        overlayStateKey = stateKey
        view.removeAllViews()
        val title = TextView(this).apply {
            text = when {
                mode == PrivacyMode.ALWAYS_COVER -> "Privacy cover is on"
                cameraUnavailable -> "Camera unavailable"
                else -> "Additional viewer detected"
            }
            setTextColor(Color.WHITE)
            textSize = 26f
            gravity = Gravity.CENTER
        }
        view.addView(title, matchWidth())

        val detail = TextView(this).apply {
            text = when {
                cameraUnavailable -> cameraError
                mode == PrivacyMode.ALWAYS_COVER -> "Your other apps are covered until monitoring stops."
                else -> "${snapshot.unapprovedViewerIds.size} unapproved viewer(s). Your screen is covered."
            }
            setTextColor(Color.rgb(186, 198, 216))
            textSize = 16f
            gravity = Gravity.CENTER
            setPadding(0, dp(14), 0, dp(24))
        }
        view.addView(detail, matchWidth())

        if (snapshot.pendingViewerIds.isNotEmpty()) {
            view.addView(overlayButton("Authorize next viewer") {
                resolveNextViewer(approved = true)
            })
            view.addView(overlayButton("Keep next viewer blocked") {
                resolveNextViewer(approved = false)
            })
        }
        view.addView(overlayButton("Stop monitoring") { stopMonitoring() })
    }

    private fun overlayButton(label: String, action: () -> Unit): Button =
        Button(this).apply {
            text = label
            setOnClickListener { action() }
        }

    private fun matchWidth(): LinearLayout.LayoutParams =
        LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT,
            LinearLayout.LayoutParams.WRAP_CONTENT,
        )

    private fun removeOverlay() {
        val view = overlayView ?: return
        overlayView = null
        overlayStateKey = null
        try {
            windowManager.removeView(view)
        } catch (error: IllegalArgumentException) {
            overlayError = "The privacy cover was already removed by Android."
        }
    }

    private fun publishStatus(force: Boolean = false) {
        val now = SystemClock.elapsedRealtime()
        if (!force && now - lastStatusBroadcastMs < STATUS_BROADCAST_INTERVAL_MS) return
        lastStatusBroadcastMs = now
        sendBroadcast(
            Intent(ACTION_STATUS)
                .setPackage(packageName)
                .putExtra(EXTRA_RUNNING, isRunning)
                .putExtra(EXTRA_VIEWER_COUNT, snapshot.viewers.size)
                .putExtra(EXTRA_PENDING_COUNT, snapshot.pendingViewerIds.size)
                .putExtra(EXTRA_UNAPPROVED_COUNT, snapshot.unapprovedViewerIds.size)
                .putExtra(EXTRA_FACING_COUNT, snapshot.facingUnapprovedCount)
                .putExtra(EXTRA_RISK, snapshot.riskScore)
                .putExtra(EXTRA_ERROR, cameraError.ifEmpty { overlayError }),
        )
    }

    private fun updateForegroundNotification(force: Boolean = false) {
        if (!isRunning) return
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) !=
            PackageManager.PERMISSION_GRANTED
        ) {
            return
        }
        val now = SystemClock.elapsedRealtime()
        if (!force && now - lastNotificationUpdateMs < NOTIFICATION_UPDATE_INTERVAL_MS) return
        lastNotificationUpdateMs = now
        val notification = buildNotification()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(
                NOTIFICATION_ID,
                notification,
                ServiceInfo.FOREGROUND_SERVICE_TYPE_CAMERA,
            )
        } else {
            startForeground(NOTIFICATION_ID, notification)
        }
    }

    private fun buildNotification(): Notification {
        val openApp = PendingIntent.getActivity(
            this,
            0,
            Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val stop = PendingIntent.getService(
            this,
            1,
            Intent(this, MonitoringService::class.java).setAction(ACTION_STOP),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val detail = when {
            cameraUnavailable -> "Camera issue: $cameraError"
            overlayError.isNotEmpty() -> "Cover issue: $overlayError"
            snapshot.unapprovedViewerIds.isNotEmpty() ->
                "${snapshot.unapprovedViewerIds.size} unapproved viewer(s); cover active"
            else -> "Watching for additional viewers"
        }
        return NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.ic_menu_view)
            .setContentTitle("Shoulder Surfing Guard")
            .setContentText(detail.take(120))
            .setContentIntent(openApp)
            .setOngoing(true)
            .setCategory(NotificationCompat.CATEGORY_SERVICE)
            .addAction(0, "Stop", stop)
            .build()
    }

    private fun createNotificationChannel() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val channel = NotificationChannel(
            CHANNEL_ID,
            "Privacy monitoring",
            NotificationManager.IMPORTANCE_LOW,
        )
        getSystemService(NotificationManager::class.java).createNotificationChannel(channel)
    }

    private fun persistMode() {
        getSharedPreferences(PREFERENCES, MODE_PRIVATE)
            .edit()
            .putString(KEY_MODE, mode.storedValue)
            .apply()
    }

    private fun dp(value: Int): Int = (value * resources.displayMetrics.density).roundToInt()

    companion object {
        const val ACTION_START = "com.shouldersurfing.privacy.START"
        const val ACTION_STOP = "com.shouldersurfing.privacy.STOP"
        const val ACTION_UI_VISIBILITY = "com.shouldersurfing.privacy.UI_VISIBILITY"
        const val ACTION_MODE_CHANGED = "com.shouldersurfing.privacy.MODE_CHANGED"
        const val ACTION_APPROVE_NEXT = "com.shouldersurfing.privacy.APPROVE_NEXT"
        const val ACTION_DENY_NEXT = "com.shouldersurfing.privacy.DENY_NEXT"
        const val ACTION_STATUS = "com.shouldersurfing.privacy.STATUS"

        const val EXTRA_VISIBLE = "visible"
        const val EXTRA_MODE = "mode"
        const val EXTRA_RUNNING = "running"
        const val EXTRA_VIEWER_COUNT = "viewer_count"
        const val EXTRA_PENDING_COUNT = "pending_count"
        const val EXTRA_UNAPPROVED_COUNT = "unapproved_count"
        const val EXTRA_FACING_COUNT = "facing_count"
        const val EXTRA_RISK = "risk"
        const val EXTRA_ERROR = "error"

        const val PREFERENCES = "privacy_settings"
        const val KEY_MODE = "privacy_mode"
        const val KEY_RUNNING = "monitoring_running"
        private const val CHANNEL_ID = "privacy_monitor"
        private const val NOTIFICATION_ID = 8201
        private const val STATUS_BROADCAST_INTERVAL_MS = 300L
        private const val NOTIFICATION_UPDATE_INTERVAL_MS = 1_000L
    }
}
