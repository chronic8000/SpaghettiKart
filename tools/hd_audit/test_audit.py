import io
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path

from PIL import Image

import audit


def native(version=0):
    header = bytearray(64)
    header[4:8] = b"XETO"
    header[8] = version
    extra = struct.pack("<Iff", 0, 1, 1) if version else b""
    return header + struct.pack("<III", 2, 2, 1) + extra + struct.pack("<I", 4) + bytes(4)


def png():
    out = io.BytesIO()
    Image.new("RGB", (8, 4)).save(out, "PNG")
    return out.getvalue()


def command(op, value):
    return struct.pack("<IIII", op << 24, 0, value >> 32, value & 0xFFFFFFFF)


def display(*cmds):
    header = bytearray(72)
    header[4:8] = b"TLDO"
    header[64] = 2
    return header + b"".join(cmds) + struct.pack("<II", 0xB8000000, 0)


class AuditTests(unittest.TestCase):
    def test_native_versions_and_truncation(self):
        for v in (0, 1):
            parsed = audit.texture(native(v))
            self.assertEqual(parsed["version"], v)
            self.assertEqual(parsed["packed_bytes"], parsed["payload"])
            with self.assertRaises(ValueError):
                audit.texture(native(v)[:-1])
        with self.assertRaises(ValueError):
            audit.texture(native(2))

    def test_image_and_scale(self):
        hd = audit.image(png())
        base = audit.texture(native())
        self.assertEqual(hd["rgba_bytes"], 128)
        self.assertEqual(audit.compare(base, hd)["scale_x"], 4)
        self.assertFalse(audit.compare(base, dict(width=7, height=4))["aspect_match"])
        self.assertFalse(audit.compare(base, dict(width=7, height=4))["integer_scale"])
        with self.assertRaises((OSError, SyntaxError, ValueError)):
            audit.image(png()[:-20])
        with self.assertRaises(ValueError):
            audit.image(png()[:-1])

    def test_hash_and_expanded_commands(self):
        self.assertEqual(audit.path_hash("123456789"), 0x9D13A61C0E5B0FF5)
        dl = display(command(0x33, 0x2000000000000000), command(0x20, 0xA123456789ABCDEF))
        self.assertEqual(list(audit.display_list(dl)), [(88, 0x20, 0xA123456789ABCDEF)])
        with self.assertRaises(ValueError):
            list(audit.display_list(dl[:-9]))

    def test_alt_lookup_and_case(self):
        report = {"textures": {"a": audit.texture(native()), "b": audit.texture(native()),
                               "alt/b": audit.texture(native())}, "conflicts": [],
                  "images": [dict(name=n, **audit.image(png())) for n in
                             ("a.png", "alt/a.png", "alt/b.PNG", "B.jpg", "a.Png")]}
        self.assertEqual(set(audit.match_images(report)), {"a", "alt/b"})
        self.assertEqual([i["status"] for i in report["images"]],
                         ["sidecar", "alt_without_binary", "sidecar", "case_mismatch", "unsupported_extension"])
        self.assertTrue(report["alternate_binaries"]["alt/b"]["comparison"]["aspect_match"])

    def test_course_source_and_actor_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tracks = root / "src/engine/tracks"
            tracks.mkdir(parents=True)
            headers = root / "include/assets/textures"
            headers.mkdir(parents=True)
            (headers / "keys.h").write_text(
                'char local[] = "__OTR__textures/tracks/rainbow_road/local";\n'
                'char target[] = "__OTR__textures/other_textures/target";\n'
                'char ignored[] = "__OTR__textures/other_textures/ignored";')
            (tracks / "Example.cpp").write_text(
                'ResourceName = "mk:rainbow_road";\ncopy_framebuffer(target); // ignored\n')
            (root / "src/actor.c").write_text('/* ignored */\nrender(local);')
            report = {"courses": {}, "textures": {"textures/tracks/rainbow_road/local": {},
                                                 "textures/other_textures/target": {}}}
            audit.courses(report, {}, {}, root)
            row = report["courses"]["rainbow_road"]
            self.assertEqual(row["referenced"], 2)
            self.assertEqual(row["source_missing"], [])
            self.assertEqual(row["other_missing"], ["textures/tracks/rainbow_road/local"])
            self.assertEqual(row["framebuffer_targets"], ["textures/other_textures/target"])

    def test_duplicate_entries_and_directory_mod(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("mk64.o2r", "spaghetti.o2r"):
                with zipfile.ZipFile(root / name, "w") as z:
                    if name == "mk64.o2r":
                        z.writestr("key", native())
                        with self.assertWarns(UserWarning):
                            z.writestr("key", native())
            folder = root / "mods/pack"
            folder.mkdir(parents=True)
            (folder / "key.png").write_bytes(png())
            (folder / "key.JPG").write_bytes(png())
            report = audit.audit(root, root)
            self.assertEqual(report["summary"]["conflicts"], 1)
            self.assertTrue(report["archives"]["mk64.o2r"]["duplicates"]["key"]["identical"])
            self.assertEqual(report["textures"]["key"]["sidecar"], "key.png")
            self.assertFalse(next(i for i in report["images"] if i["name"] == "key.JPG")["format_matches_suffix"])

    def test_nested_bundle_shared_references_and_bad_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "mods").mkdir()
            name = "textures/other_textures/example"
            dl = "models/shared"
            with zipfile.ZipFile(root / "mk64.o2r", "w") as z:
                z.writestr(name, native())
                z.writestr(dl, display(command(0x20, audit.path_hash(name)), command(0x31, audit.path_hash(dl))))
                for track in ("luigi_raceway", "double_deck"):
                    z.writestr(f"models/tracks/{track}/start", display(command(0x31, audit.path_hash(dl))))
            with zipfile.ZipFile(root / "spaghetti.o2r", "w") as z:
                z.writestr("mods.toml", '[mod]\nname="extended-assets"')
            with zipfile.ZipFile(root / "mods/test.zip", "w") as z:
                z.writestr(name + ".png", png())
                z.writestr("broken.png", b"invalid")
            with zipfile.ZipFile(root / "MK64.zip", "w") as z:
                z.write(root / "mods/test.zip", "mods/test.zip")
                z.writestr("not-an-archive.z64", b"ignored")
            report = audit.audit(root, root)
            self.assertEqual(report["summary"]["errors"], 1)
            self.assertEqual(report["summary"]["matched"], 1)
            self.assertEqual(report["shared_references"][name], ["luigi_raceway", "double_deck"])
            self.assertEqual(report["courses"]["double_deck"]["rgba_bytes"], 128)
            self.assertTrue(report["bundle"]["mods/test.zip"]["identical"])
            self.assertNotIn("not-an-archive.z64", report["bundle"])


if __name__ == "__main__":
    unittest.main()
