const downloads = [
  {
    selector: "[data-windows-download]",
    path: "downloads/shoulder-surfing-windows.zip",
    filename: "shoulder-surfing-windows.zip",
    labelSelector: "[data-windows-label]",
    label: "Download Windows ZIP",
    statusSelector: "[data-windows-status]",
    unavailable: "The Windows ZIP is not available yet. It will appear after the desktop build succeeds.",
    ready: "Download the ZIP, extract it, then run ShoulderSurfingGuard.exe.",
  },
  {
    selector: "[data-apk-download]",
    path: "downloads/shoulder-surfing-android.apk",
    filename: "shoulder-surfing-android.apk",
    labelSelector: "[data-android-label]",
    label: "Download Android APK",
    statusSelector: "[data-android-status]",
    unavailable: "The Android APK is not available yet. It will appear after the mobile build succeeds.",
    ready: "The Android installer is ready. Review permissions and limitations before installing.",
  },
];

document.querySelector("[data-year]").textContent = new Date().getFullYear();

for (const download of downloads) {
  const status = document.querySelector(download.statusSelector);
  fetch(download.path, { method: "HEAD", cache: "no-store" })
    .then((response) => {
      if (!response.ok) {
        status.textContent = download.unavailable;
        return;
      }
      for (const link of document.querySelectorAll(download.selector)) {
        link.href = download.path;
        link.download = download.filename;
        link.classList.remove("is-disabled");
        link.setAttribute("aria-disabled", "false");
      }
      for (const label of document.querySelectorAll(download.labelSelector)) {
        label.textContent = download.label;
      }
      status.textContent = download.ready;
    })
    .catch(() => {
      status.textContent = download.unavailable;
    });
}
