import unittest

import numpy as np

from window_shield import WindowShield


class WindowShieldTests(unittest.TestCase):
    def test_strong_blur_reduces_detail_without_changing_image_shape(self):
        pixels = np.zeros((256, 256, 4), dtype=np.uint8)
        y, x = np.indices((256, 256))
        checkerboard = ((x // 8 + y // 8) % 2) * 255
        pixels[:, :, :3] = checkerboard[:, :, None]
        pixels[:, :, 3] = 255

        blurred = WindowShield._apply_strong_blur(pixels)

        self.assertEqual(blurred.shape, pixels.shape)
        self.assertLess(
            float(np.var(blurred[:, :, :3])),
            float(np.var(pixels[:, :, :3])) * 0.1,
        )

    def test_blur_rejects_non_rgba_input(self):
        with self.assertRaises(ValueError):
            WindowShield._apply_strong_blur(np.zeros((16, 16, 3), dtype=np.uint8))


if __name__ == "__main__":
    unittest.main()
