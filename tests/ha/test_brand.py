"""HA can resolve the packaged icon in normal, dark and HiDPI requests."""

import struct
import unittest
from pathlib import Path

from homeassistant.components.brands import _read_brand_file

from custom_components import energy_insights


class IntegrationBrandTests(unittest.TestCase):
    def test_local_icons_and_dark_fallback(self):
        brand = Path(energy_insights.__file__).parent / "brand"
        for name, pixels in (("icon.png", 256), ("icon@2x.png", 512)):
            data = _read_brand_file(brand, name)
            self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(struct.unpack_from(">II", data, 16), (pixels, pixels))
            self.assertEqual(_read_brand_file(brand, "dark_" + name), data)
