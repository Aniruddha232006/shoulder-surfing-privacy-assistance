# Shoulder Surfing Privacy Assistant

A local webcam-based privacy assistant using MediaPipe face detection, OpenCV, and
a PySide6 desktop interface. It counts tracked viewers and asks the primary viewer
to approve additional viewers for the duration of their visit.

## Features

- Real-time webcam preview with duplicate-box filtering and short-term face tracking
- One tracked viewer is the primary viewer; additional viewers are unapproved by
  default and trigger an immediate warning
- A non-blocking prompt can authorize or keep each additional viewer blocked
- MediaPipe face landmarks estimate head yaw and pitch; a face-on unapproved
  viewer increases the risk score but is never automatically authorized
- Monitor Only, Secure, and Always Cover modes; the selected mode is saved locally
- Decisions and geometric track history exist only in memory; no face recognition
  or biometric templates are used
- Strong Gaussian blur follows the foreground window of all external Windows
  applications according to the selected privacy mode
- Screen captures used for the blur remain in memory and are never saved
- Local SQLite event history records viewer counts and warning state

## Viewer approval and protection

Start monitoring to enable the camera and automatic protection. The first stable
face track is treated as the primary viewer. Each additional track immediately
activates protection and opens an approval prompt. A face missing for up to
3 seconds remains counted to smooth brief detector dropouts. After that, it is
no longer counted, but its geometric track and resolved approval decision are
remembered in memory for up to 60 seconds. A matching face returning within that
minute keeps its previous decision; after 60 seconds absent, it is a new viewer.
Pending viewers who leave are prompted again if they return. Pending and denied
viewers remain blocked.

Head pose is an approximate direction cue, not eye-gaze tracking or identity
verification. A face judged to be facing the display (within roughly 25 degrees
of yaw and 20 degrees of pitch) adds 10 points per unapproved viewer to the risk
score, capped at 100. Turning away does not remove the warning, stop the shield,
or bypass approval.

Protection modes:

- **Monitor Only** reports, logs, and prompts about unapproved viewers without
  covering apps.
- **Secure** covers apps while any additional viewer is unapproved. If the camera
  becomes unavailable during monitoring, the app covers them fail-closed.
- **Always Cover** covers apps for the entire monitoring session.

The shield follows the foreground window of **all external applications**;
switching between applications keeps protection active. The assistant's own
window and basic Windows desktop/shell surfaces are excluded. Screen captures
used to create the strong blur remain in memory only. If Windows cannot capture
a window, the app uses an opaque cover and reports the reason. Exclusive-fullscreen,
elevated, protected, or other-desktop windows may not be covered.

## Biometric data

Face registration and biometric recognition have been removed. The previously
saved `authorized_face.yml` model was deleted, and the saved registration name was
cleared. The app does not save webcam images, face crops, screen captures, or
viewer-approval decisions.

## Android

The native Kotlin app is in [android/](android/README.md). It uses CameraX and
ML Kit face detection, a camera foreground service, per-viewer approval, and an
Android permission-gated opaque overlay. It is separate from the desktop
implementation; the Python app and its Windows overlay do not run on Android.

Open the `android` directory in Android Studio with Android SDK Platform 35 and
Gradle 8.9 to build and run on an Android 8.0+ device. Secure and Always Cover
modes need the system “Display over other apps” permission. Android system
surfaces, protected content, and some fullscreen apps may prevent overlays;
coverage is not guaranteed.

## Windows download

The desktop app can be distributed as a Windows ZIP containing the app and its
Python runtime, so users do not need to install Python. Extract the ZIP and run
`ShoulderSurfingGuard.exe`. The package is unsigned, so Windows SmartScreen may
warn before launch.

## Website and downloads

The responsive static site is in [website/](website/). It describes the app,
privacy behavior, permissions, and limitations, with downloads for Windows and
Android. The [GitHub Actions workflow](.github/workflows/deploy-pages.yml) runs
desktop and Android tests, packages the Windows app, builds a debug APK, adds
both downloads to the site, and deploys it to GitHub Pages on pushes to `main`.

To publish it, push this project to a GitHub repository with a `main` branch and
choose **Settings → Pages → GitHub Actions**. The first successful workflow
deployment makes the site and its Android APK available at the repository's
Pages URL, with the Windows ZIP alongside it. The APK is a debug build for
testing, not a Play Store release.

## Setup

Use Python 3.10 or newer.

```powershell
cd "C:\Users\aniru\Desktop\Shoulder surfing"
python -m venv .venv
.venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt
python app.py
```

Close the application before updating packages on Windows so loaded camera
libraries can be replaced cleanly.

## Testing

```powershell
python -m unittest discover -s tests -v
```

## Limitations

- Face tracking is not identity verification. The first visible track is treated
  as the primary viewer, so a different first person may be treated as primary.
- Faces outside the camera view cannot be detected. Track identity is geometric,
  not biometric; a substantial position/size change can create a new track and
  require approval again. Because identity is geometric, a different person
  returning to a recently vacated matching position could inherit that track's
  remembered decision.
- Head pose estimates face orientation from landmarks; it does not establish
  where a person is looking and may be inaccurate for profiles, occlusions, or
  poor lighting. It only adjusts the displayed risk score, never the approval
  or shielding decision.
- Screen capture and blur are performed locally in memory. Some applications may
  prevent capture; those windows receive the reported opaque fallback cover.
- The Windows overlay is not an OS-level access control or a substitute for
  physical privacy measures. Detection and coverage must be checked in the actual
  camera and display environment.
