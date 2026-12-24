package com.shouldersurfing.privacy

import android.Manifest
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.widget.Button
import android.widget.Spinner
import android.widget.TextView
import android.view.View
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.ComponentActivity
import androidx.core.content.ContextCompat
import androidx.core.view.WindowCompat
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat

class MainActivity : ComponentActivity() {
    private lateinit var statusText: TextView
    private lateinit var cameraErrorText: TextView
    private lateinit var viewerCountText: TextView
    private lateinit var riskText: TextView
    private lateinit var startButton: Button
    private lateinit var stopButton: Button
    private lateinit var authorizeButton: Button
    private lateinit var denyButton: Button
    private lateinit var modeSpinner: Spinner
    private var monitoring = false
    private var startRequested = false
    private var pendingModeChange: PrivacyMode? = null
    private var currentMode = PrivacyMode.SECURE
    private var uiError = ""

    private val cameraPermissionLauncher =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            if (granted) {
                continueStartFlow()
            } else {
                startRequested = false
                showError("Camera permission is required to detect viewers.")
            }
        }

    private val overlayPermissionLauncher =
        registerForActivityResult(ActivityResultContracts.StartActivityForResult()) {
            val changedMode = pendingModeChange
            if (changedMode != null) {
                pendingModeChange = null
                if (Settings.canDrawOverlays(this)) {
                    applyMode(changedMode)
                    modeSpinner.setSelection(changedMode.ordinal)
                } else {
                    showPermissionError("Display-over-other-apps permission is needed for this mode.")
                }
                return@registerForActivityResult
            }
            if (!startRequested) return@registerForActivityResult
            if (Settings.canDrawOverlays(this)) {
                requestNotificationPermissionOrStart()
            } else {
                startRequested = false
                showError("Display-over-other-apps permission is required for screen covering.")
            }
        }

    private val notificationPermissionLauncher =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) {
            startServiceNow()
        }

    private val statusReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            if (intent.action != MonitoringService.ACTION_STATUS) return
            monitoring = intent.getBooleanExtra(MonitoringService.EXTRA_RUNNING, false)
            val viewers = intent.getIntExtra(MonitoringService.EXTRA_VIEWER_COUNT, 0)
            val pending = intent.getIntExtra(MonitoringService.EXTRA_PENDING_COUNT, 0)
            val unapproved = intent.getIntExtra(MonitoringService.EXTRA_UNAPPROVED_COUNT, 0)
            val facing = intent.getIntExtra(MonitoringService.EXTRA_FACING_COUNT, 0)
            val risk = intent.getIntExtra(MonitoringService.EXTRA_RISK, 0)
            val error = intent.getStringExtra(MonitoringService.EXTRA_ERROR).orEmpty()
            updateStatus(viewers, pending, unapproved, facing, risk, error)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        WindowCompat.setDecorFitsSystemWindows(window, true)
        setContentView(R.layout.activity_main)
        val root = findViewById<View>(R.id.rootScroll)
        val initialPadding = intArrayOf(root.paddingLeft, root.paddingTop, root.paddingRight, root.paddingBottom)
        ViewCompat.setOnApplyWindowInsetsListener(root) { view, insets ->
            val systemBars = insets.getInsets(WindowInsetsCompat.Type.systemBars())
            view.setPadding(
                initialPadding[0] + systemBars.left,
                initialPadding[1] + systemBars.top,
                initialPadding[2] + systemBars.right,
                initialPadding[3] + systemBars.bottom,
            )
            insets
        }
        ViewCompat.requestApplyInsets(root)

        statusText = findViewById(R.id.statusText)
        cameraErrorText = findViewById(R.id.cameraErrorText)
        viewerCountText = findViewById(R.id.viewerCountText)
        riskText = findViewById(R.id.riskText)
        startButton = findViewById(R.id.startButton)
        stopButton = findViewById(R.id.stopButton)
        authorizeButton = findViewById(R.id.authorizeButton)
        denyButton = findViewById(R.id.denyButton)
        modeSpinner = findViewById(R.id.modeSpinner)

        val preferences = getSharedPreferences(MonitoringService.PREFERENCES, MODE_PRIVATE)
        monitoring = preferences.getBoolean(MonitoringService.KEY_RUNNING, false)
        currentMode = PrivacyMode.fromStoredValue(
            preferences.getString(MonitoringService.KEY_MODE, null),
        )
        modeSpinner.setSelection(currentMode.ordinal)
        modeSpinner.onItemSelectedListener = ModeSelectionListener { selected ->
            if (selected == currentMode) return@ModeSelectionListener
            if (monitoring && selected != PrivacyMode.MONITOR_ONLY && !Settings.canDrawOverlays(this)) {
                pendingModeChange = selected
                modeSpinner.setSelection(currentMode.ordinal)
                overlayPermissionLauncher.launch(overlaySettingsIntent())
            } else {
                applyMode(selected)
            }
        }

        startButton.setOnClickListener { requestStart() }
        stopButton.setOnClickListener { stopMonitoring() }
        authorizeButton.setOnClickListener {
            sendControl(MonitoringService.ACTION_APPROVE_NEXT)
        }
        denyButton.setOnClickListener {
            sendControl(MonitoringService.ACTION_DENY_NEXT)
        }
        updateButtons()
        statusText.text = if (monitoring) "Monitoring is starting" else "Monitoring is stopped"
    }

    override fun onStart() {
        super.onStart()
        val filter = IntentFilter(MonitoringService.ACTION_STATUS)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            registerReceiver(statusReceiver, filter, Context.RECEIVER_NOT_EXPORTED)
        } else {
            @Suppress("DEPRECATION")
            registerReceiver(statusReceiver, filter)
        }
    }

    override fun onResume() {
        super.onResume()
        monitoring = getSharedPreferences(MonitoringService.PREFERENCES, MODE_PRIVATE)
            .getBoolean(MonitoringService.KEY_RUNNING, false)
        updateButtons()
        sendControl(MonitoringService.ACTION_UI_VISIBILITY) {
            putExtra(MonitoringService.EXTRA_VISIBLE, true)
        }
    }

    override fun onPause() {
        sendControl(MonitoringService.ACTION_UI_VISIBILITY) {
            putExtra(MonitoringService.EXTRA_VISIBLE, false)
        }
        super.onPause()
    }

    override fun onStop() {
        unregisterReceiver(statusReceiver)
        super.onStop()
    }

    private fun requestStart() {
        startRequested = true
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) !=
            PackageManager.PERMISSION_GRANTED
        ) {
            cameraPermissionLauncher.launch(Manifest.permission.CAMERA)
            return
        }
        continueStartFlow()
    }

    private fun continueStartFlow() {
        if (currentMode != PrivacyMode.MONITOR_ONLY && !Settings.canDrawOverlays(this)) {
            overlayPermissionLauncher.launch(overlaySettingsIntent())
            return
        }
        requestNotificationPermissionOrStart()
    }

    private fun overlaySettingsIntent(): Intent = Intent(
        Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
        Uri.parse("package:$packageName"),
    )

    private fun requestNotificationPermissionOrStart() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) !=
            PackageManager.PERMISSION_GRANTED
        ) {
            notificationPermissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
        } else {
            startServiceNow()
        }
    }

    private fun startServiceNow() {
        startRequested = false
        uiError = ""
        getSharedPreferences(MonitoringService.PREFERENCES, MODE_PRIVATE)
            .edit()
            .putString(MonitoringService.KEY_MODE, currentMode.storedValue)
            .putBoolean(MonitoringService.KEY_RUNNING, true)
            .apply()
        val intent = Intent(this, MonitoringService::class.java)
            .setAction(MonitoringService.ACTION_START)
            .putExtra(MonitoringService.EXTRA_VISIBLE, true)
        try {
            ContextCompat.startForegroundService(this, intent)
        } catch (error: SecurityException) {
            getSharedPreferences(MonitoringService.PREFERENCES, MODE_PRIVATE)
                .edit()
                .putBoolean(MonitoringService.KEY_RUNNING, false)
                .apply()
            showError("Android denied permission to start monitoring: ${error.localizedMessage}")
            return
        } catch (error: IllegalStateException) {
            getSharedPreferences(MonitoringService.PREFERENCES, MODE_PRIVATE)
                .edit()
                .putBoolean(MonitoringService.KEY_RUNNING, false)
                .apply()
            showError("Android could not start monitoring: ${error.localizedMessage}")
            return
        }
        monitoring = true
        statusText.text = "Monitoring is starting"
        cameraErrorText.text = ""
        updateButtons()
        sendControl(MonitoringService.ACTION_UI_VISIBILITY) {
            putExtra(MonitoringService.EXTRA_VISIBLE, true)
        }
    }

    private fun applyMode(selected: PrivacyMode) {
        currentMode = selected
        uiError = ""
        getSharedPreferences(MonitoringService.PREFERENCES, MODE_PRIVATE)
            .edit()
            .putString(MonitoringService.KEY_MODE, selected.storedValue)
            .apply()
        if (monitoring) {
            sendControl(MonitoringService.ACTION_MODE_CHANGED) {
                putExtra(MonitoringService.EXTRA_MODE, selected.storedValue)
            }
        }
    }

    private fun stopMonitoring() {
        stopService(Intent(this, MonitoringService::class.java))
        getSharedPreferences(MonitoringService.PREFERENCES, MODE_PRIVATE)
            .edit()
            .putBoolean(MonitoringService.KEY_RUNNING, false)
            .apply()
        monitoring = false
        uiError = ""
        statusText.text = "Monitoring is stopped"
        cameraErrorText.text = ""
        viewerCountText.text = "Viewers detected: 0"
        riskText.text = "Risk score: 0  ·  Facing display: 0"
        authorizeButton.isEnabled = false
        denyButton.isEnabled = false
        updateButtons()
    }

    private fun updateStatus(
        viewers: Int,
        pending: Int,
        unapproved: Int,
        facing: Int,
        risk: Int,
        error: String,
    ) {
        viewerCountText.text = "Viewers detected: $viewers"
        riskText.text = "Risk score: $risk  ·  Facing display: $facing"
        val visibleError = error.ifEmpty { uiError }
        cameraErrorText.text = visibleError
        statusText.text = when {
            !monitoring -> "Monitoring is stopped"
            visibleError.isNotEmpty() -> "Protection needs attention"
            unapproved > 0 -> "$unapproved unapproved viewer(s) detected"
            else -> "Monitoring is active — no unapproved viewers"
        }
        authorizeButton.isEnabled = monitoring && pending > 0
        denyButton.isEnabled = monitoring && pending > 0
        updateButtons()
    }

    private fun showError(message: String) {
        uiError = message
        statusText.text = "Unable to start monitoring"
        cameraErrorText.text = message
    }

    private fun updateButtons() {
        startButton.isEnabled = !monitoring
        stopButton.isEnabled = monitoring
    }

    private fun showPermissionError(message: String) {
        uiError = message
        if (!monitoring) statusText.text = "Permission required"
        cameraErrorText.text = message
    }

    private fun sendControl(action: String, configure: Intent.() -> Unit = {}) {
        sendBroadcast(
            Intent(action)
                .setPackage(packageName)
                .apply(configure),
        )
    }

    private class ModeSelectionListener(
        private val onSelected: (PrivacyMode) -> Unit,
    ) : android.widget.AdapterView.OnItemSelectedListener {
        override fun onItemSelected(
            parent: android.widget.AdapterView<*>?,
            view: android.view.View?,
            position: Int,
            id: Long,
        ) {
            onSelected(PrivacyMode.entries[position.coerceIn(0, PrivacyMode.entries.lastIndex)])
        }

        override fun onNothingSelected(parent: android.widget.AdapterView<*>?) = Unit
    }
}
