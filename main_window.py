from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from camera_worker import CameraWorker
from event_store import EventStore
from face_observation import FaceObservation
from privacy_mode import PrivacyMode, should_cover
from risk_detector import PrivacyRiskDetector, PrivacyState
from viewer_authorization import ViewerAuthorizations
from window_shield import WindowShield


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Shoulder Surfing Privacy Assistant")
        self.resize(1180, 850)
        self.settings = QSettings("Shoulder Surfing", "Privacy Assistant")
        stored_mode = self.settings.value(
            "privacy_mode",
            PrivacyMode.SECURE.value,
            type=str,
        )
        try:
            self.privacy_mode = PrivacyMode(stored_mode)
            self._invalid_saved_mode = False
        except (TypeError, ValueError):
            self.privacy_mode = PrivacyMode.SECURE
            self.settings.setValue("privacy_mode", self.privacy_mode.value)
            self._invalid_saved_mode = True

        self.camera = self._create_camera()
        self.detector = PrivacyRiskDetector()
        self.authorizations = ViewerAuthorizations()
        self.store = EventStore()
        self.shield = WindowShield()
        self.shield.capture_error.connect(self.on_shield_capture_error)
        self.shield.capture_recovered.connect(self.on_shield_capture_recovered)
        self._shield_capture_error: str | None = None
        self.last_status: str | None = None
        self.last_state: PrivacyState | None = None
        self._monitoring_requested = False
        self._camera_unavailable = False
        self._last_faces: list[FaceObservation] = []
        self._prompt_queue: list[int] = []
        self._authorization_dialog: QMessageBox | None = None
        self._authorization_track_id: int | None = None
        self._authorization_button: QPushButton | None = None

        self.video = QLabel("Camera is stopped")
        self.video.setMinimumSize(640, 480)
        self.video.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.video.setStyleSheet(
            "background: #111827; border-radius: 8px; color: #9ca3af;"
        )

        self.status_label = QLabel("SAFE")
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._set_status_style(False)

        self.camera_status = QLabel("Camera: OFF")
        if self._invalid_saved_mode:
            self.camera_status.setText(
                "Camera: OFF — invalid saved mode reset to Secure"
            )
        self.faces_label = QLabel("Detected viewers: 0")
        self.observer_label = QLabel("Additional viewers: 0")
        self.unapproved_label = QLabel("Unapproved viewers: 0")
        self.risk_label = QLabel("Risk score: 0")
        self.facing_label = QLabel("Unapproved viewers facing display: 0")
        self.mode_selector = QComboBox()
        self.mode_selector.addItem("Monitor only", PrivacyMode.MONITOR.value)
        self.mode_selector.addItem("Secure", PrivacyMode.SECURE.value)
        self.mode_selector.addItem("Always cover", PrivacyMode.ALWAYS_COVER.value)
        self.mode_selector.setCurrentIndex(
            self.mode_selector.findData(self.privacy_mode.value)
        )
        self.mode_selector.currentIndexChanged.connect(
            self._on_privacy_mode_changed
        )
        self.shield_status_label = QLabel(
            "The foreground window of any external app is protected when an "
            "extra viewer is unapproved."
        )
        self.policy_label = QLabel(
            "The first tracked viewer is primary. A missing face stops counting "
            f"after {CameraWorker.active_track_grace_seconds:g} seconds, but its "
            "track and approval are remembered for up to "
            f"{CameraWorker.track_reidentification_seconds:g} seconds. After one "
            "minute absent, it is treated as a new viewer."
        )
        self.policy_label.setWordWrap(True)

        self.start_button = QPushButton("Start Monitoring")
        self.stop_button = QPushButton("Stop Monitoring")
        self.stop_button.setEnabled(False)
        self.start_button.clicked.connect(self.start_camera)
        self.stop_button.clicked.connect(self.stop_camera)

        control_panel = QVBoxLayout()
        for widget in (
            self.status_label,
            self.camera_status,
            self.faces_label,
            self.observer_label,
            self.unapproved_label,
            self.risk_label,
            self.facing_label,
            QLabel("Protection mode"),
            self.mode_selector,
            QLabel("Protection target: all external apps"),
            self.shield_status_label,
            self.policy_label,
            self.start_button,
            self.stop_button,
        ):
            control_panel.addWidget(widget)
        control_panel.addStretch()

        control_card = QFrame()
        control_card.setFrameShape(QFrame.Shape.StyledPanel)
        control_card.setLayout(control_panel)
        control_card.setMinimumWidth(320)

        top_layout = QHBoxLayout()
        top_layout.addWidget(self.video, 3)
        top_layout.addWidget(control_card, 1)

        self.events_table = QTableWidget()
        self.events_table.setColumnCount(6)
        self.events_table.setHorizontalHeaderLabels(
            ["Time", "Faces", "Observers", "Risk", "Status", "Action"]
        )
        self.events_table.horizontalHeader().setStretchLastSection(True)
        self.events_table.setMaximumHeight(180)

        root = QVBoxLayout()
        root.addLayout(top_layout)
        root.addWidget(QLabel("Recent privacy events"))
        root.addWidget(self.events_table)

        container = QWidget()
        container.setLayout(root)
        self.setCentralWidget(container)
        self.refresh_events()

    def _create_camera(self) -> CameraWorker:
        camera = CameraWorker()
        camera.frame_ready.connect(self.on_frame)
        camera.error.connect(self.on_camera_error)
        return camera

    def start_camera(self) -> None:
        if self.camera.isRunning():
            return
        self._close_authorization_dialog()
        self.detector = PrivacyRiskDetector()
        self.authorizations = ViewerAuthorizations()
        self._monitoring_requested = True
        self._camera_unavailable = False
        self._last_faces = []
        self._prompt_queue.clear()
        self.last_status = None
        self.last_state = None
        self.camera = self._create_camera()
        self.camera.start()
        self.start_button.setEnabled(False)
        self.stop_button.setEnabled(True)
        self.camera_status.setText("Camera: ON")
        self._update_shield()

    def stop_camera(self) -> None:
        if self.camera.isRunning():
            self.camera.stop()
            self.camera.wait()
        self._close_authorization_dialog()
        self.authorizations = ViewerAuthorizations()
        self._monitoring_requested = False
        self._camera_unavailable = False
        self._prompt_queue.clear()
        self._last_faces = []
        self.last_state = None
        self.camera_status.setText("Camera: OFF")
        self.video.setText("Camera is stopped")
        self.video.clear()
        self.faces_label.setText("Detected viewers: 0")
        self.observer_label.setText("Additional viewers: 0")
        self.unapproved_label.setText("Unapproved viewers: 0")
        self.risk_label.setText("Risk score: 0")
        self.status_label.setText("SAFE")
        self._set_status_style(False)
        self.start_button.setEnabled(True)
        self.stop_button.setEnabled(False)
        self._update_shield()

    def on_frame(self, image, faces) -> None:
        if image is None:
            if self.camera.isRunning():
                self.camera.stop()
                self.camera.wait()
            self.camera_status.setText("Camera: UNAVAILABLE")
            self._camera_unavailable = True
            self.video.setText("Could not open the webcam")
            self.start_button.setEnabled(True)
            self.stop_button.setEnabled(True)
            self._update_shield()
            return

        self._camera_unavailable = False
        pixmap = QPixmap.fromImage(image)
        self.video.setPixmap(
            pixmap.scaled(
                self.video.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )

        self._last_faces = list(faces)
        state = self.detector.update(
            self._last_faces,
            self.authorizations.authorized_track_ids,
        )
        self.last_state = state
        self._render_state(state)
        self._synchronize_viewer_prompts(self._last_faces, state.primary_track_id)

    def _synchronize_viewer_prompts(
        self,
        faces: list[FaceObservation],
        primary_track_id: int | None,
    ) -> None:
        active_ids = [face.track_id for face in faces]
        new_viewers = self.authorizations.update(active_ids, primary_track_id)
        pending_ids = self.authorizations.pending_track_ids
        self._prompt_queue = [
            track_id
            for track_id in self._prompt_queue
            if track_id in pending_ids
        ]
        self._prompt_queue.extend(
            track_id for track_id in new_viewers if track_id in pending_ids
        )

        if (
            self._authorization_track_id is not None
            and self._authorization_track_id not in pending_ids
        ):
            self._close_authorization_dialog()
        self._show_next_authorization_prompt()

    def _show_next_authorization_prompt(self) -> None:
        if self._authorization_dialog is not None:
            return
        while self._prompt_queue:
            track_id = self._prompt_queue.pop(0)
            if track_id not in self.authorizations.pending_track_ids:
                continue
            dialog = QMessageBox(self)
            dialog.setWindowTitle("Additional viewer detected")
            dialog.setIcon(QMessageBox.Icon.Warning)
            dialog.setText(
                f"Viewer {track_id} is in the camera view. Authorize this viewer "
                "for this visit, or keep the protected apps blurred? The decision "
                "is remembered for up to "
                f"{CameraWorker.track_reidentification_seconds:g} seconds after "
                "the face is no longer detected."
            )
            allow_button = dialog.addButton(
                "Authorize this viewer",
                QMessageBox.ButtonRole.AcceptRole,
            )
            deny_button = dialog.addButton(
                "Keep blocked",
                QMessageBox.ButtonRole.RejectRole,
            )
            dialog.setDefaultButton(deny_button)
            dialog.setEscapeButton(deny_button)
            dialog.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
            dialog.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
            dialog.finished.connect(self._on_authorization_prompt_finished)
            self._authorization_dialog = dialog
            self._authorization_track_id = track_id
            self._authorization_button = allow_button
            dialog.open()
            return

    def _on_authorization_prompt_finished(self, result: int) -> None:
        dialog = self._authorization_dialog
        track_id = self._authorization_track_id
        allow_button = self._authorization_button
        if dialog is None or track_id is None:
            return

        approved = result >= 0 and dialog.clickedButton() is allow_button
        self.authorizations.decide(track_id, approved)
        self._authorization_dialog = None
        self._authorization_track_id = None
        self._authorization_button = None
        self._refresh_current_state()
        self._show_next_authorization_prompt()

    def _close_authorization_dialog(self) -> None:
        dialog = self._authorization_dialog
        self._authorization_dialog = None
        self._authorization_track_id = None
        self._authorization_button = None
        if dialog is not None:
            dialog.close()

    def _refresh_current_state(self) -> None:
        if not self._last_faces:
            self.last_state = None
            self._update_shield()
            return
        self.last_state = self.detector.update(
            self._last_faces,
            self.authorizations.authorized_track_ids,
        )
        self._render_state(self.last_state)

    def _render_state(self, state: PrivacyState) -> None:
        self.faces_label.setText(f"Detected viewers: {state.face_count}")
        self.observer_label.setText(
            f"Additional viewers: {max(0, state.face_count - 1)}"
        )
        self.unapproved_label.setText(
            f"Unapproved viewers: {state.additional_observers}"
        )
        self.risk_label.setText(f"Risk score: {state.risk_score}")
        self.facing_label.setText(
            "Unapproved viewers facing display: "
            f"{state.facing_observer_count}"
        )

        status = "WARNING" if state.additional_observers else "SAFE"
        self.status_label.setText(status)
        self._set_status_style(status == "WARNING")
        if status == "WARNING" and self.privacy_mode is PrivacyMode.MONITOR:
            action = "Unapproved viewer detected; Monitor Only mode"
        elif status == "WARNING":
            action = "External apps covered; viewer approval pending or blocked"
        else:
            action = "No unapproved additional viewers"
        self._update_shield(state)

        if status != self.last_status:
            self.store.add_event(
                state.face_count,
                state.additional_observers,
                state.risk_score,
                status,
                action,
            )
            self.last_status = status
            self.refresh_events()

    def _set_status_style(self, warning: bool) -> None:
        if warning:
            self.status_label.setStyleSheet(
                "font-size: 26px; font-weight: bold; color: #c2410c;"
                " background: #ffedd5; border-radius: 8px; padding: 10px;"
            )
        else:
            self.status_label.setStyleSheet(
                "font-size: 26px; font-weight: bold; color: #15803d;"
                " background: #dcfce7; border-radius: 8px; padding: 10px;"
            )

    def _update_shield(self, state: PrivacyState | None = None) -> None:
        if state is None:
            state = self.last_state
        has_unapproved_viewer = bool(state and state.additional_observers)
        active = should_cover(
            self.privacy_mode,
            self._monitoring_requested,
            has_unapproved_viewer,
            self._camera_unavailable,
        )
        if not active:
            self._shield_capture_error = None
        if self._camera_unavailable and active:
            message = "Camera unavailable — external apps are covered fail-closed"
        elif self.privacy_mode is PrivacyMode.ALWAYS_COVER and active:
            message = "Always Cover mode — protected apps remain covered"
        elif active:
            message = "Unapproved viewer detected — protected apps are covered"
        else:
            message = "Privacy shield inactive"
        self.shield.set_shield_active(
            active,
            message,
        )
        if self._shield_capture_error is not None:
            self.shield_status_label.setText(self._shield_capture_error)
        elif active:
            self.shield_status_label.setText(message)
        elif self._monitoring_requested and self.privacy_mode is PrivacyMode.MONITOR:
            self.shield_status_label.setText(
                "Monitor Only: alerts and events are active; apps are not covered."
            )
        else:
            self.shield_status_label.setText(
                "Ready: all external apps are covered when the selected mode "
                "requires it."
            )

    def _on_privacy_mode_changed(self, index: int) -> None:
        selected_mode = self.mode_selector.itemData(index)
        try:
            self.privacy_mode = PrivacyMode(selected_mode)
        except (TypeError, ValueError):
            self.camera_status.setText("Camera: invalid privacy mode selection")
            return
        self.settings.setValue("privacy_mode", self.privacy_mode.value)
        self._update_shield()

    def on_shield_capture_error(self, message: str) -> None:
        self._shield_capture_error = message
        self.shield_status_label.setText(message)

    def on_shield_capture_recovered(self) -> None:
        self._shield_capture_error = None
        self._update_shield()

    def on_camera_error(self, message: str) -> None:
        self._camera_unavailable = True
        self.camera_status.setText(f"Camera: {message}")
        self._update_shield()

    def refresh_events(self) -> None:
        rows = self.store.recent_events()
        self.events_table.setRowCount(len(rows))
        for row_index, row in enumerate(rows):
            for column_index, value in enumerate(row):
                self.events_table.setItem(
                    row_index,
                    column_index,
                    QTableWidgetItem(str(value)),
                )

    def closeEvent(self, event) -> None:
        if self.camera.isRunning():
            self.camera.stop()
            self.camera.wait()
        self._close_authorization_dialog()
        self.store.close()
        self.shield.close()
        event.accept()
