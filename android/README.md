# Android app

This is a native Kotlin app, separate from the Windows/Python desktop program.
It uses CameraX for front-camera frames and the bundled ML Kit face detector;
camera frames and temporary viewer approvals stay on the device.

## Build and run

Install Android Studio with Android SDK Platform 35 and Gradle 8.9, open the
`android` directory, and run the `app` configuration on an Android 8.0+ device.
This project does not include a Gradle wrapper. CI installs Gradle and builds
the project with:

```sh
gradle testDebugUnitTest assembleDebug
```

The debug APK is written to
`app/build/outputs/apk/debug/app-debug.apk`. It is not signed for Play Store
distribution.

## Permissions and behavior

- Camera permission is required for face detection.
- The camera runs in a foreground service with an ongoing system notification.
  Android 13+ may ask for notification permission; declining it does not prevent
  monitoring, but notification visibility is controlled by Android.
- Secure and Always Cover modes require Android's “Display over other apps”
  permission. Monitor Only does not need that permission.
- One detected face is treated as the primary viewer. Additional viewers remain
  unapproved until allowed; approvals and geometric track history are held only
  in memory and expire when monitoring stops.
- Secure mode places an opaque cover over other apps when an unapproved viewer
  is active, and also covers on camera failure. The app cannot promise coverage
  over Android system surfaces, protected content, or every fullscreen app.
- Face detection and head direction are estimates, not identity verification
  or eye-gaze tracking. The first viewer is not authenticated as the owner.

Use this as a privacy aid, not as an access-control or safety boundary.
