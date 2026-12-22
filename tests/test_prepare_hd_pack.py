import io
from pathlib import Path
import struct
import tempfile
import unittest
from zipfile import ZIP_STORED, ZipFile

from PIL import Image

from tools.prepare_hd_pack import prepare


class PackTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base, self.mod, self.output = (Path(temp.name) / name for name in ("base", "mod", "fast"))
        with ZipFile(self.base, "w") as z:
            z.writestr("textures/test", struct.pack("<4x4s56xIIII4x", b"XETO", 2, 2, 1, 4))

    def make_mod(self, size):
        pixels = Image.new("RGBA", size, (12, 34, 56, 78))
        pixels.putpixel((0, 0), (255, 42, 0, 0))
        encoded = io.BytesIO()
        pixels.save(encoded, format="PNG")
        with ZipFile(self.mod, "w") as z:
            z.writestr("mods.toml", "test")
            z.writestr("textures/test.png", encoded.getvalue())
        return pixels.tobytes()

    def test_round_trip(self):
        rgba = self.make_mod((8, 4))
        self.assertEqual(prepare(self.base, self.mod, self.output), 1)
        with ZipFile(self.output) as z:
            self.assertEqual(z.read("mods.toml"), b"test")
            self.assertEqual(z.getinfo("textures/test").compress_type, ZIP_STORED)
            data = z.read("textures/test")
            self.assertEqual(data[:12], b"\0\0\0\0XETO\1\0\0\0")
            self.assertEqual(struct.unpack_from("<IIIIffI", data, 64), (1, 8, 4, 2, 1, 1, len(rgba)))
            self.assertEqual(data[92:], rgba)

    def test_bad_scale_leaves_no_output(self):
        self.make_mod((8, 5))
        with self.assertRaises(ValueError):
            prepare(self.base, self.mod, self.output)
        self.assertFalse(self.output.exists())

    def test_existing_output_is_preserved(self):
        self.make_mod((8, 4))
        self.output.write_bytes(b"previous")
        with self.assertRaises(FileExistsError):
            prepare(self.base, self.mod, self.output)
        self.assertEqual(self.output.read_bytes(), b"previous")
