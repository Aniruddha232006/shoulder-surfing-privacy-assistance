import ctypes
import os
from ctypes import wintypes

import cv2
import numpy as np
from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget


class _BitmapInfoHeader(ctypes.Structure):
    _fields_ = (
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    )


class _RgbQuad(ctypes.Structure):
    _fields_ = (
        ("rgbBlue", wintypes.BYTE),
        ("rgbGreen", wintypes.BYTE),
        ("rgbRed", wintypes.BYTE),
        ("rgbReserved", wintypes.BYTE),
    )


class _BitmapInfo(ctypes.Structure):
    _fields_ = (
        ("bmiHeader", _BitmapInfoHeader),
        ("bmiColors", _RgbQuad * 1),
    )


def _user32_api():
    user32 = ctypes.windll.user32
    user32.IsWindowVisible.argtypes = (wintypes.HWND,)
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.IsIconic.argtypes = (wintypes.HWND,)
    user32.IsIconic.restype = wintypes.BOOL
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = (
        wintypes.HWND,
        ctypes.POINTER(wintypes.DWORD),
    )
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
    user32.GetWindowRect.restype = wintypes.BOOL
    user32.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    user32.GetClassNameW.restype = ctypes.c_int
    return user32


class WindowShield(QWidget):
    capture_error = Signal(str)
    capture_recovered = Signal()

    _shell_window_classes = {
        "Progman",
        "WorkerW",
        "Shell_TrayWnd",
        "Shell_SecondaryTrayWnd",
    }

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._active = False
        self._message = "Privacy shield active"
        self._last_capture_error: str | None = None
        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setStyleSheet("background: #08090b;")

        self._label = QLabel()
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._label.setStyleSheet(
            "background: #08090b; color: white; font-size: 20px;"
            " font-weight: bold; padding: 14px;"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._label)

        self._timer = QTimer(self)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._sync_to_foreground)
        self._timer.start()
        self.hide()

    @staticmethod
    def _apply_strong_blur(pixels: np.ndarray) -> np.ndarray:
        if pixels.ndim != 3 or pixels.shape[2] != 4:
            raise ValueError("The privacy blur requires an RGBA image.")
        height, width = pixels.shape[:2]
        if width <= 0 or height <= 0:
            raise ValueError("The privacy blur requires a non-empty image.")
        scale = min(1.0, 640 / width, 360 / height)
        if scale < 1:
            reduced = cv2.resize(
                pixels,
                (max(1, int(width * scale)), max(1, int(height * scale))),
                interpolation=cv2.INTER_AREA,
            )
            blurred = cv2.GaussianBlur(
                reduced,
                (0, 0),
                sigmaX=38 * scale,
                sigmaY=38 * scale,
            )
            return cv2.resize(
                blurred,
                (width, height),
                interpolation=cv2.INTER_LINEAR,
            )
        return cv2.GaussianBlur(pixels, (0, 0), sigmaX=38, sigmaY=38)

    def set_shield_active(self, active: bool, message: str | None = None) -> None:
        changed = active != self._active
        self._active = active
        if message and message != self._message:
            self._message = message
            changed = True
        if not active:
            self._last_capture_error = None
            self.hide()
        elif changed:
            self._sync_to_foreground()

    def _sync_to_foreground(self) -> None:
        if os.name != "nt" or not self._active:
            self.hide()
            return

        user32 = _user32_api()
        hwnd = user32.GetForegroundWindow()
        if not hwnd or not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            self.hide()
            return

        process_id = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(process_id))
        if process_id.value == os.getpid():
            self.hide()
            return

        class_name = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, class_name, len(class_name))
        if class_name.value in self._shell_window_classes:
            self.hide()
            return

        rectangle = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rectangle)):
            self.hide()
            return
        width = rectangle.right - rectangle.left
        height = rectangle.bottom - rectangle.top
        if width <= 0 or height <= 0:
            self.hide()
            return

        self.setGeometry(rectangle.left, rectangle.top, width, height)
        if not self.isVisible():
            self.show()
        self.raise_()
        self._capture_and_blur(int(hwnd), width, height)

    def _capture_and_blur(self, hwnd: int, width: int, height: int) -> None:
        try:
            pixels = self._capture_window_rgba(hwnd, width, height)
            if pixels is None:
                self._show_capture_fallback(
                    "Window capture is unavailable; an opaque privacy cover is active."
                )
                return

            blurred = self._apply_strong_blur(pixels)
            blurred_image = QImage(
                blurred.data,
                width,
                height,
                blurred.strides[0],
                QImage.Format.Format_RGBA8888,
            ).copy()
            self._label.setText("")
            self._label.setStyleSheet("background: #08090b;")
            self._label.setPixmap(
                QPixmap.fromImage(blurred_image).scaled(
                    width,
                    height,
                    Qt.AspectRatioMode.IgnoreAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
            had_capture_error = self._last_capture_error is not None
            self._last_capture_error = None
            if had_capture_error:
                self.capture_recovered.emit()
        except (
            ctypes.ArgumentError,
            cv2.error,
            OSError,
            RuntimeError,
            ValueError,
        ) as error:
            self._show_capture_fallback(
                f"Window capture failed ({error}); an opaque privacy cover is active."
            )

    @staticmethod
    def _capture_window_rgba(
        hwnd: int,
        width: int,
        height: int,
    ) -> np.ndarray | None:
        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        user32.GetDC.argtypes = (wintypes.HWND,)
        user32.GetDC.restype = wintypes.HDC
        user32.ReleaseDC.argtypes = (wintypes.HWND, wintypes.HDC)
        user32.ReleaseDC.restype = ctypes.c_int
        user32.PrintWindow.argtypes = (
            wintypes.HWND,
            wintypes.HDC,
            wintypes.UINT,
        )
        user32.PrintWindow.restype = wintypes.BOOL
        gdi32.CreateCompatibleDC.argtypes = (wintypes.HDC,)
        gdi32.CreateCompatibleDC.restype = wintypes.HDC
        gdi32.CreateCompatibleBitmap.argtypes = (
            wintypes.HDC,
            ctypes.c_int,
            ctypes.c_int,
        )
        gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
        gdi32.SelectObject.argtypes = (wintypes.HDC, wintypes.HGDIOBJ)
        gdi32.SelectObject.restype = wintypes.HGDIOBJ
        gdi32.DeleteObject.argtypes = (wintypes.HGDIOBJ,)
        gdi32.DeleteObject.restype = wintypes.BOOL
        gdi32.DeleteDC.argtypes = (wintypes.HDC,)
        gdi32.DeleteDC.restype = wintypes.BOOL
        gdi32.GetDIBits.argtypes = (
            wintypes.HDC,
            wintypes.HBITMAP,
            wintypes.UINT,
            wintypes.UINT,
            ctypes.c_void_p,
            ctypes.POINTER(_BitmapInfo),
            wintypes.UINT,
        )
        gdi32.GetDIBits.restype = ctypes.c_int

        window_dc = user32.GetDC(hwnd)
        if not window_dc:
            raise RuntimeError("Could not open the target window for capture.")
        memory_dc = None
        bitmap = None
        previous_bitmap = None
        try:
            memory_dc = gdi32.CreateCompatibleDC(window_dc)
            bitmap = gdi32.CreateCompatibleBitmap(window_dc, width, height)
            if not memory_dc or not bitmap:
                raise RuntimeError("Could not allocate a window-capture buffer.")
            previous_bitmap = gdi32.SelectObject(memory_dc, bitmap)
            if not previous_bitmap or previous_bitmap in (
                -1,
                ctypes.c_void_p(-1).value,
            ):
                previous_bitmap = None
                raise RuntimeError("Could not prepare the window-capture buffer.")

            rendered = user32.PrintWindow(hwnd, memory_dc, 2)
            if not rendered:
                rendered = user32.PrintWindow(hwnd, memory_dc, 0)
            if not rendered:
                return None

            restored_bitmap = gdi32.SelectObject(memory_dc, previous_bitmap)
            if not restored_bitmap or restored_bitmap != bitmap:
                raise RuntimeError("Could not finish the window-capture buffer.")
            previous_bitmap = None
            info = _BitmapInfo(
                _BitmapInfoHeader(
                    ctypes.sizeof(_BitmapInfoHeader),
                    width,
                    -height,
                    1,
                    32,
                    0,
                    width * height * 4,
                    0,
                    0,
                    0,
                    0,
                ),
                (_RgbQuad * 1)(),
            )
            buffer = (ctypes.c_ubyte * (width * height * 4))()
            copied_rows = gdi32.GetDIBits(
                memory_dc,
                bitmap,
                0,
                height,
                ctypes.cast(buffer, ctypes.c_void_p),
                ctypes.byref(info),
                0,
            )
            if copied_rows != height:
                return None
            bgra = np.frombuffer(buffer, dtype=np.uint8).reshape(
                (height, width, 4)
            )
            pixels = cv2.cvtColor(bgra, cv2.COLOR_BGRA2RGBA)
            pixels[:, :, 3] = 255
            return pixels
        finally:
            if memory_dc and previous_bitmap:
                gdi32.SelectObject(memory_dc, previous_bitmap)
            if bitmap:
                gdi32.DeleteObject(bitmap)
            if memory_dc:
                gdi32.DeleteDC(memory_dc)
            user32.ReleaseDC(hwnd, window_dc)

    def _show_capture_fallback(self, message: str) -> None:
        self._label.setPixmap(QPixmap())
        self._label.setText(message)
        self._label.setStyleSheet(
            "background: #08090b; color: white; font-size: 18px;"
            " font-weight: bold; padding: 20px;"
        )
        if message != self._last_capture_error:
            self._last_capture_error = message
            self.capture_error.emit(message)
