"""Read-only SpaghettiKart O2R/sidecar audit. Python 3.11+, Pillow."""

import argparse
import hashlib
import io
import json
import re
import struct
import tempfile
import tomllib
import xml.etree.ElementTree as ET
import zipfile
import zlib
from collections import Counter, defaultdict
from pathlib import Path

from PIL import Image


ROOT = Path(__file__).resolve().parents[2]
EXTENSIONS = (".png", ".PNG", ".jpg", ".JPG", ".jpeg", ".JPEG", ".bmp", ".BMP")
TYPES = ("unknown", "RGBA32", "RGBA16", "CI4", "CI8", "I4", "I8", "IA4", "IA8", "IA16")
BITS = (0, 32, 16, 4, 8, 4, 8, 4, 8, 16)
BATTLE = {"big_donut", "block_fort", "double_deck", "skyscraper"}
RACE = """luigi_raceway moo_moo_farm koopa_troopa_beach kalimari_desert
          toads_turnpike frappe_snowland choco_mountain mario_raceway
          wario_stadium sherbet_land royal_raceway bowsers_castle
          dks_jungle_parkway yoshi_valley banshee_boardwalk rainbow_road""".split()
MAX_ENTRY = 128 << 20
MAX_PIXELS = 32 << 20
READ_ERRORS = (ValueError, OSError, RuntimeError, zipfile.BadZipFile, EOFError, zlib.error, struct.error)


def crc_table_entry(n):
    # StrHash64.cpp: non-reflected ECMA polynomial, all-ones seed, no final XOR.
    n <<= 56
    for _ in range(8):
        n = ((n << 1) ^ (0x42F0E1EBA9EA3693 if n >> 63 else 0)) & 0xFFFFFFFFFFFFFFFF
    return n


TABLE = [crc_table_entry(n) for n in range(256)]


def path_hash(path):
    value = 0xFFFFFFFFFFFFFFFF
    for b in path.encode():
        value = TABLE[(value >> 56) ^ b] ^ ((value << 8) & 0xFFFFFFFFFFFFFFFF)
    return value


def texture(data):
    if len(data) < 80 or data[4:8] != b"XETO" or data[0] != 0:
        raise ValueError("expected little-endian OTEX with 64-byte header")
    version = struct.unpack_from("<I", data, 8)[0]
    if version not in (0, 1) or (version == 1 and len(data) < 92):
        raise ValueError(f"unsupported or truncated OTEX v{version}")
    kind, w, h = struct.unpack_from("<III", data, 64)
    offset = 80 if version == 0 else 92
    size = struct.unpack_from("<I", data, offset - 4)[0]
    if not 0 < kind < len(TYPES) or not (0 < w <= 65535 and 0 < h <= 65535):
        raise ValueError(f"invalid format or dimensions: {kind} {w}x{h}")
    if size > len(data) - offset:
        raise ValueError(f"truncated payload: expected {size}, got {len(data) - offset}")
    expected = (w * h * BITS[kind] + 7) // 8
    return dict(version=version, format=TYPES[kind], width=w, height=h, payload=size,
                packed_bytes=expected, trailing=len(data) - offset - size)


def image(data):
    # verify() checks PNG chunk integrity but does not force pixel decompression.
    with Image.open(io.BytesIO(data), formats=("PNG", "JPEG", "BMP")) as src:
        w, h = src.size
        if max(w, h) > 65535 or w * h > MAX_PIXELS:
            raise ValueError(f"dimensions exceed audit limit: {w}x{h}")
        info = dict(format=src.format, mode=src.mode, width=w, height=h, rgba_bytes=w * h * 4)
        if src.format == "PNG":
            # Pillow's verify stops at the IEND tag, before reading its CRC.
            if not data.endswith(b"\0\0\0\0IEND\xaeB`\x82"):
                raise ValueError("missing/corrupt final PNG IEND or trailing data")
            info.update(bit_depth=data[24], color_type=data[25], interlaced=bool(data[28]))
        src.verify()
    with Image.open(io.BytesIO(data)) as src:
        src.load()
        src.convert("RGBA").close()
    return info


def compare(native, hd):
    w, h = native["width"], native["height"]
    x, y = hd["width"], hd["height"]
    return dict(scale_x=x / w, scale_y=y / h, aspect_match=x * h == y * w,
                integer_scale=x % w == y % h == 0, smaller=x < w or y < h)


def display_list(data):
    """Yield (command offset, opcode, resource hash), skipping expanded operands."""
    if len(data) < 80 or data[0] or data[8:12] != bytes(4) or data[64] > 5:
        raise ValueError("unsupported/truncated display list")
    end = 0xB8 if data[64] < 4 else 0xDF
    pos = 72
    while pos + 8 <= len(data):
        op = data[pos + 3]
        if op == end:
            return
        if op in (0x20, 0x31, 0x32, 0x33, 0x35, 0x36, 0x42):
            if pos + 16 > len(data):
                raise ValueError("truncated expanded command")
            hi, lo = struct.unpack_from("<II", data, pos + 8)
            if op in (0x20, 0x31, 0x35):
                yield pos, op, hi << 32 | lo
            pos += 16
        else:
            pos += 8
    raise ValueError("missing display list terminator")


def digest(stream):
    return hashlib.file_digest(stream, "sha256").hexdigest()


def compare_bundle(root, installed):
    """Read ONLY matching archives from the distribution; never extract any members."""
    result = {}
    with zipfile.ZipFile(root / "MK64.zip") as bundle:
        for entry in bundle.infolist():
            name = entry.filename
            if not name.lower().endswith((".o2r", ".zip")):
                continue
            row = result[name] = dict(size=entry.file_size, installed=name in installed)
            if name in installed and entry.file_size == installed[name].get("size"):
                with bundle.open(entry) as stream:
                    row["sha256"] = digest(stream)
                row["identical"] = row["sha256"] == installed[name]["sha256"]
            elif name in installed:
                row["identical"] = False
    return result


def entries(path):
    if path.is_dir():
        for file in sorted(path.rglob("*")):
            if file.is_file() and not file.is_symlink() and file.resolve().is_relative_to(path.resolve()):
                yield file.relative_to(path).as_posix(), file.stat().st_size, file.read_bytes
    else:
        with zipfile.ZipFile(path) as archive:
            for entry in archive.infolist():
                if not entry.is_dir():
                    yield entry.filename, entry.file_size, lambda: archive.read(entry)


def scan(path, label, report, lists):
    meta = report["archives"][label] = {"entries": 0, "duplicates": {}, "types": Counter()}
    if path.is_file():
        with path.open("rb") as stream:
            meta.update(size=path.stat().st_size, sha256=digest(stream))
    seen = {}
    for name, size, read in entries(path):
        meta["entries"] += 1
        try:
            if size > MAX_ENTRY:
                raise ValueError("entry exceeds audit size limit")
            data = read()
            fingerprint = hashlib.sha256(data).digest()
            if name in seen:
                duplicate = meta["duplicates"].setdefault(name, dict(count=1, identical=True))
                duplicate["count"] += 1
                duplicate["identical"] &= seen[name] == fingerprint
                if duplicate["identical"]:
                    continue
                report["conflicts"].append([label, name])
            seen[name] = fingerprint
            if name == "mods.toml":
                meta["manifest"] = tomllib.loads(data.decode("utf-8-sig")).get("mod", {})
            elif name.lower().endswith((".png", ".jpg", ".jpeg", ".bmp")):
                item = dict(archive=label, name=name, size=size)
                report["images"].append(item)
                item.update(image(data))
                meta["types"][item["format"]] += 1
            elif data[4:8] == b"XETO":
                item = texture(data)
                meta["types"]["OTEX"] += 1
                if name in report["textures"]:
                    report["conflicts"].append([label, name])
                report["textures"][name] = dict(archive=label, **item)
            elif data[4:8] == b"TLDO":
                lists[name] = list(display_list(data))
                meta["types"]["ODLT"] += 1
            elif data.startswith(b"<DisplayList"):
                lists[name] = [(i, 0x20, node.attrib["Path"]) for i, node in enumerate(ET.fromstring(data))
                               if node.tag in ("SetTextureImage", "LoadTextureBlock") and "Path" in node.attrib]
                meta["types"]["xml_lists"] += 1
            elif name.startswith(("textures/", "alt/textures/")):
                raise ValueError("unrecognized texture entry")
        except READ_ERRORS + (SyntaxError, IndexError, Image.DecompressionBombError) as exc:
            report["errors"].append([label, name, str(exc)])


def match_images(report):
    textures = report["textures"]
    report["alternate_binaries"] = {}
    for path, native in textures.items():
        if path.startswith("alt/"):
            base = path[4:]
            report["alternate_binaries"][path] = dict(
                base=base, comparison=compare(textures[base], native) if base in textures else None)
    matches = defaultdict(list)
    folded = {name.casefold(): name for name in textures}
    for item in report["images"]:
        key, _, suffix = item["name"].rpartition(".")
        base = key.removeprefix("alt/")
        item.update(key=key, base=base, alternate=base != key)
        if "format" not in item:
            item["status"] = "unreadable"
            continue
        item["format_matches_suffix"] = item["format"] == {"JPG": "JPEG"}.get(suffix.upper(), suffix.upper())
        if base in textures:
            item.update(compare(textures[base], item))
        if "." + suffix not in EXTENSIONS:
            item["status"] = "unsupported_extension"
        elif key in textures:
            item["status"] = "sidecar"
            matches[key].append(item)
        elif base in textures:
            item["status"] = "alt_without_binary"
        elif key.casefold() in folded:
            item["status"] = "case_mismatch"
            item["suggestion"] = folded[key.casefold()]
        else:
            item["status"] = "no_binary"
    selected = {}
    for key, items in matches.items():
        if len(items) > 1:
            report["conflicts"].append([key, [i["name"] for i in items]])
        selected[key] = min(items, key=lambda i: EXTENSIONS.index(i["name"][len(key):]))
        textures[key]["sidecar"] = selected[key]["name"]
    return selected


def source_text(src):
    text = src.read_text(encoding="utf-8", errors="replace")
    return re.sub(r"/\*.*?\*/|//[^\n]*", lambda m: "\n" * m[0].count("\n"), text, flags=re.S)


def checkout_refs(repo, textures):
    symbols = defaultdict(set)
    for header in (repo / "include/assets/textures").rglob("*.h"):
        text = header.read_text(encoding="utf-8", errors="replace")
        for symbol, path in re.findall(r'(\w+)\[\]\s*=\s*"__OTR__([^"]+)"', text):
            symbols[symbol].add(path)
    sources = defaultdict(lambda: defaultdict(list))
    usage = defaultdict(list)
    dynamic = set()
    for src in sorted((repo / "src").rglob("*")):
        if src.suffix not in (".c", ".cpp"):
            continue
        text = source_text(src)
        track = None
        if src.parent == repo / "src/engine/tracks":
            match = re.search(r'ResourceName\s*=\s*"mk:(\w+)"', text)
            if match:
                track = "dks_jungle_parkway" if match[1] == "dk_jungle" else match[1]
        for line, code in enumerate(text.splitlines(), 1):
            if code.lstrip().startswith("#"):
                continue
            for symbol in sorted(set(re.findall(r"\b\w+\b", code)) & symbols.keys()):
                if len(symbols[symbol]) == 1:
                    key = next(iter(symbols[symbol]))
                    evidence = f"{src.relative_to(repo).as_posix()}:{line}:{symbol}"
                    if track:
                        sources[track][key].append(evidence)
                        if "copy_framebuffer(" in code:
                            dynamic.add(key)
                    if key.startswith("textures/tracks/") or symbol.startswith("gTextureCoursePreview"):
                        usage[key].append(evidence)
    paths = {p for group in symbols.values() for p in group}
    return sources, dict(keys=len(paths), missing=sorted(paths - textures.keys()),
                         local_and_preview_uses=usage, framebuffer_targets=sorted(dynamic),
                         archive_only=sorted(p for p in textures.keys() - paths if p.startswith("textures/")))


def courses(report, lists, selected, repo):
    textures = report["textures"]
    sources, report["checkout"] = checkout_refs(repo, textures)
    usage = report["checkout"]["local_and_preview_uses"]
    dynamic = set(report["checkout"]["framebuffer_targets"])
    palettes = {p for p in textures if re.search(r"tlut|palette", p.rsplit("/", 1)[-1], re.I)}
    report["palette_named_count"] = len(palettes)
    names = {path_hash(path): path for path in textures.keys() | lists.keys()}
    users = defaultdict(list)
    stock_local = set()
    stock_referenced = set()
    for course in RACE + sorted(BATTLE) + ["harbour"]:
        prefix = f"textures/tracks/{course}/" if course != "harbour" else "tracks/harbour/"
        local = {p for p in textures if p.startswith(prefix)}
        pending = [p for p in lists if p.startswith((f"models/tracks/{course}/", f"tracks/{course}/"))]
        seen = set()
        refs = defaultdict(list)
        unresolved = []
        while pending:
            dl = pending.pop()
            if dl in seen:
                continue
            seen.add(dl)
            for offset, op, target in lists[dl]:
                key = names.get(target) if isinstance(target, int) else target
                if op == 0x20 and key in textures:
                    refs[key].append([dl, offset])
                elif op != 0x20 and key in lists:
                    pending.append(key)
                else:
                    unresolved.append([dl, offset, op, str(target)])
        source = sources.get(course, {})
        observed = (refs.keys() | source.keys() | (local & usage.keys())) & textures.keys()
        all_keys = observed | local
        if course != "harbour":
            stock_local.update(local)
            stock_referenced.update(observed)
        preview = "textures/player_selection/gTextureCoursePreview" + course.title().replace("_", "")
        missing = all_keys - selected.keys()
        for key in sorted(observed):
            users[key].append(course)
        report["courses"][course] = dict(
            mode="battle" if course in BATTLE else "race" if course in RACE else "extension",
            lists=len(seen), display_refs=refs, source_refs=source, unresolved=unresolved,
            local_keys=sorted(local), local_matched=len(local & selected.keys()),
            local_with_source_uses=sorted(local & usage.keys()),
            menu_preview=preview if preview in usage else None,
            menu_preview_matched=preview in usage and preview in selected,
            source_missing=sorted(source.keys() - textures.keys()),
            outside_local=sorted(observed - local), referenced=len(observed),
            referenced_matched=len(observed & selected.keys()),
            total=len(all_keys), matched=len(all_keys & selected.keys()),
            missing=sorted(missing), palette_named_missing=sorted(missing & palettes),
            framebuffer_targets=sorted(all_keys & dynamic),
            other_missing=sorted(missing - palettes - dynamic),
            rgba_bytes=sum(selected[p]["rgba_bytes"] for p in all_keys & selected.keys()))
    report["shared_references"] = {key: tracks for key, tracks in users.items() if len(tracks) > 1}
    stock = stock_local | stock_referenced
    stock_missing = stock - selected.keys()
    report["stock_courses"] = dict(
        total=len(stock), matched=len(stock & selected.keys()),
        rgba_bytes=sum(selected[p]["rgba_bytes"] for p in stock & selected.keys()),
        referenced=len(stock_referenced), referenced_matched=len(stock_referenced & selected.keys()),
        referenced_rgba_bytes=sum(selected[p]["rgba_bytes"] for p in stock_referenced & selected.keys()),
        shared=sorted(key for key, tracks in users.items() if len(set(tracks) - {"harbour"}) > 1),
        palette_named_missing=sorted(stock_missing & palettes),
        framebuffer_missing=sorted(stock_missing & dynamic),
        other_missing=sorted(stock_missing - palettes - dynamic))


def audit(root, repo=ROOT):
    report = dict(archives={}, textures={}, images=[], courses={}, conflicts=[], errors=[], ignored=[])
    lists = {}
    archives = [root / "mk64.o2r", root / "spaghetti.o2r"]
    if (root / "mods").is_dir():
        for path in sorted((root / "mods").iterdir()):
            if (path.is_dir() and not path.suffix) or (path.is_file() and path.suffix.lower() in (".o2r", ".zip")):
                archives.append(path)
            else:
                report["ignored"].append(path.name)
    for path in archives:
        label = path.relative_to(root).as_posix()
        try:
            scan(path, label, report, lists)
        except READ_ERRORS as exc:
            report["errors"].append([label, str(exc)])
    if (root / "MK64.zip").exists():
        try:
            report["bundle"] = compare_bundle(root, report["archives"])
        except READ_ERRORS as exc:
            report["errors"].append(["MK64.zip", str(exc)])
    selected = match_images(report)
    courses(report, lists, selected, repo)
    groups = defaultdict(Counter)
    for path, item in report["textures"].items():
        group = groups["/".join(path.split("/")[:2])]
        group["native"] += 1
        group["payload"] += item["payload"]
        if path in selected:
            group["matched"] += 1
            group["rgba_bytes"] += selected[path]["rgba_bytes"]
    report["groups"] = groups
    report["native_size_exceptions"] = sorted(
        p for p, t in report["textures"].items() if t["payload"] != t["packed_bytes"] or t["trailing"])
    report["summary"] = dict(
        native=len(report["textures"]), images=len(report["images"]), matched=len(selected),
        alternate_images=sum(i["alternate"] for i in report["images"]),
        alternate_binaries=len(report["alternate_binaries"]),
        statuses=Counter(i["status"] for i in report["images"]),
        formats=Counter(report["textures"][p]["format"] for p in selected),
        modes=Counter(i["mode"] for i in selected.values()),
        format_mismatches=sum(not i["format_matches_suffix"] for i in selected.values()),
        native_size_exceptions=len(report["native_size_exceptions"]),
        scales=Counter(str(i["scale_x"]) for i in selected.values() if "scale_x" in i),
        aspect_mismatches=sum(i.get("aspect_match") is False for i in selected.values()),
        fractional_scales=sum(i.get("integer_scale") is False for i in selected.values()),
        smaller=sum(i.get("smaller", False) for i in selected.values()),
        native_payload=sum(report["textures"][p]["payload"] for p in selected),
        encoded_bytes=sum(i["size"] for i in selected.values()),
        rgba_bytes=sum(i["rgba_bytes"] for i in selected.values()),
        errors=len(report["errors"]), conflicts=len(report["conflicts"]))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("installation", type=Path)
    args = parser.parse_args()
    if not args.installation.is_dir():
        parser.error("installation must be a directory")
    result = audit(args.installation.resolve())
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", prefix="hd-audit-", suffix=".json", delete=False) as out:
        json.dump(result, out, indent=2, default=str)
    print(out.name)
    print(json.dumps(result["summary"], indent=2))
    for course, row in result["courses"].items():
        print(f"{course:23} {row['matched']:3}/{row['total']:<3} {row['rgba_bytes']/2**20:7.2f} MiB"
              f"  unresolved: {len(row['unresolved'])}")
    stock = result["stock_courses"]
    print(f"Stock courses (unique): {stock['matched']}/{stock['total']} including local inventory;"
          f" {stock['referenced_matched']}/{stock['referenced']} with references;"
          f" {len(stock['other_missing'])} gaps after palette-name and framebuffer exclusions")
    return int(bool(result["errors"] or result["conflicts"]))


if __name__ == "__main__":
    raise SystemExit(main())
