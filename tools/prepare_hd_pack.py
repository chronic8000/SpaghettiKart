"""Predecode a PNG texture-only mod to a separate, uncompressed V1 O2R (requires Pillow)."""

import argparse
from io import BytesIO
from pathlib import Path
import struct
from zipfile import ZipFile

from PIL import Image


# ResourceLoader's 64-byte little-endian OTEX header, followed by Fast::Texture V1.
HEADER = struct.pack("<4x4sIQ44x", b"XETO", 1, 0xDEADBEEFDEADBEEF)
TEXTURE = struct.Struct("<IIIIffI")
RGBA32 = 1
LOAD_AS_IMG = 2


def prepare(base_path, mod_path, output):
    with ZipFile(base_path) as base, ZipFile(mod_path) as mod:
        names = [entry.filename for entry in mod.infolist() if not entry.is_dir()]
        if len(set(names)) != len(names) or "mods.toml" not in names:
            raise ValueError("Expected a mod with unique paths and mods.toml")
        count = 0
        # Never modify an installed mod or replace an existing file.
        with output.open("xb") as stream:
            try:
                with ZipFile(stream, "w") as dest:
                    for name in names:
                        if name == "mods.toml" or ("/" not in name and name.endswith(".txt")):
                            dest.writestr(name, mod.read(name))
                            continue
                        if not name.startswith("textures/") or not name.endswith(".png"):
                            raise ValueError(f"Not a PNG texture-only pack: {name}")
                        key = name[:-4]
                        with base.open(key) as original:
                            info = original.read(76)
                        if len(info) != 76 or info[:12] != b"\0\0\0\0XETO\0\0\0\0":
                            raise ValueError(f"Expected a V0 base texture: {key}")
                        w, h = struct.unpack_from("<II", info, 68)
                        with Image.open(BytesIO(mod.read(name))) as image:
                            width, height = image.size
                            if (image.format != "PNG" or not w or not h or width * h != height * w
                                    or width % w or max(width, height) > 16384):
                                raise ValueError(f"Unexpected image or scaling: {name}")
                            pixels = image.convert("RGBA").tobytes()
                        # Match the PNG loader: the display list retains its native UVs.
                        meta = TEXTURE.pack(RGBA32, width, height, LOAD_AS_IMG, 1.0, 1.0, len(pixels))
                        dest.writestr(key, HEADER + meta + pixels)
                        count += 1
                    if not count:
                        raise ValueError("No PNG textures found")
            except BaseException:
                stream.close()
                output.unlink(missing_ok=True)
                raise
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path, help="mk64.o2r (read only)")
    parser.add_argument("mod", type=Path, help="PNG mod archive (read only)")
    parser.add_argument("output", type=Path, help="New O2R; install instead of, not alongside, the PNG mod")
    args = parser.parse_args()
    print(f"Prepared {prepare(args.base, args.mod, args.output)} textures: {args.output.stat().st_size:,} bytes")
