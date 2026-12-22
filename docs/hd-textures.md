# Auditing HD texture packs offline

## Optional predecoded Windows pack

The PNG pack works directly. To move decoding out of the render loop without
reducing resolution, run this once with Python and Pillow. The output is a new
texture-only archive, not a replacement for either base archive:

```powershell
python tools/prepare_hd_pack.py "C:\game\mk64.o2r" "C:\game\mods\spaghetti.o2r" "C:\game\MK64-Reloaded-fast.o2r"
```

Move the PNG mod **outside** `mods/` and put the new file in `mods/` instead.
Keep the root `spaghetti.o2r`. For online play use matching mods on both peers,
including filenames. Revert by swapping only the mods back. Do not redistribute
game data with the executables.

This trades disk space and read bandwidth for CPU work: about 3.6 GiB instead
of 424 MiB for the supplied pack. It does not reduce GPU memory or change
the artwork. Each image becomes an uncompressed V1 OTEX RGBA32 resource that
uses the same display-list coordinates as the PNG path. The audit below targets
the original PNG mod, not the derived binary pack.

## Audit

Use Python 3.11+ with Pillow installed. From the repository root, run:

```powershell
python -B tools/hd_audit/audit.py "$HOME\Downloads\SpaghettiKart-Online-Windows-x64"
python -B -m unittest discover -s tools/hd_audit -v
```

The first command prints a new JSON path in the system temporary directory and a summary.
It reads `mk64.o2r`, `spaghetti.o2r`, and ZIP, O2R and extensionless folder mods directly
under `mods/`. If present, `MK64.zip` is treated as a distribution, not a mod: only
corresponding archive members are compared against installed files, without extracting
anything. The game, build and ROM are not needed. Use trusted local inputs; the tool
limits individual entries to 128 MiB and images to 32 megapixels (binary units).

An exit status of 1 means read/decode errors or conflicting candidates. Review the
report even on success: unresolved references, non-matching images, size exceptions
and incomplete replacement coverage are separate findings. For conflicting archives,
resolve the conflict before relying on totals; this is not a mod dependency resolver.

## What counts as a match

`src/engine/mods/ModManager.cpp` discovers archives. The binary texture factories
registered in `src/port/Engine.cpp` look for the exact resource path plus an image
extension in `src/port/resource/importers/BetterTextureFactory.cpp`. For example,
`textures/other_textures/minimap_block_fort.png` accompanies the extensionless
`textures/other_textures/minimap_block_fort`. The audit follows the lookup order
`.png`, `.PNG`, `.jpg`, `.JPG`, `.jpeg`, `.JPEG`, `.bmp`, `.BMP`.

An `alt/` binary is a separate resource lookup in libultraship's `ResourceManager.cpp`.
The report distinguishes `alt/` binaries, matching sidecars, and prefixed images with
only an unprefixed base. Do not prepend `alt/` indiscriminately or assume an alternate
asset toggle controls unprefixed sidecars. These are checkout lookup rules, not proof
of which code is in an installed executable.

- `archives`, `bundle`, `checkout`: archive fingerprints, manifest identities, duplicate
  names, distribution comparisons and exact path differences against generated texture headers.
- `textures`: little-endian OTEX v0/v1 format, dimensions, declared payload, nominal
  packed bytes, trailing bytes and selected sidecar. A truncated declared payload is
  an error; a different nominal packed size merits inspection, especially for palettes.
- `images`: source format/mode, encoded bytes, actual dimensions, scale on each axis,
  aspect comparison by cross multiplication, and `width × height × 4` decoded bytes.
  Pillow verifies the image, fully decodes it and converts it to RGBA; PNGs also require
  a complete final IEND. This is not a test of the game's decoder or rendering.
- `courses`: `display_refs` records resource names and byte offsets for binary lists
  (child indices for XML). The tool scans each course's archived display lists and
  follows hashed nested calls, using `StrHash64.cpp`, `DisplayListFactory.cpp` and
  the `G_SETTIMG_OTR_HASH` instruction layout. It also resolves direct track C++
  symbols and looks for course-local texture symbols in C/C++ sources. The latter
  evidence and menu preview references are under `checkout.local_and_preview_uses`.
- `referenced` counts keys with those static references. `total` also includes
  course-local inventory without a detected reference. Menu previews are separate.
  `stock_courses` deduplicates the 16 race courses and four battle arenas. Shared
  textures count once **per course**, so do not add course memory figures together.
  `other_missing` omits names containing `tlut` or `palette` and identified
  `copy_framebuffer` targets; it is a review list, not a list of defects.

Static scanning can include unused lists and conditional code and miss indirect
references, dynamically constructed names, or assets selected by global gameplay
systems. It does not assign the full kart, HUD or item library to every course.
Decoded bytes assume one full RGBA8 copy per selected image; they are neither a
measured working set nor a GPU memory prediction.

## Supplied MK64-Reloaded-SK 2026.04.03 pack

The three installed archives matched their `MK64.zip` counterparts by SHA-256.
The identically named `spaghetti.o2r` files are **different**: the root archive
is `extended-assets`; `mods/spaghetti.o2r` is the HD pack. Do not overwrite one
with the other. The pack SHA-256 was
`98d852481dbbd1ca378b79ca2146486848118879da9aa4612769eaaee6dba685`.

All **10,567 mod PNGs** decoded and matched exact native paths, all unprefixed.
No conflicting candidates, malformed images, downscales, fractional scales or
aspect mismatches were found. The 8-bit non-interlaced PNGs comprise 10,404 RGBA,
154 RGB and nine grayscale+alpha images. Scales were 4× (9,563), 8× (762),
16× (184) and 32× (58). Of the native targets, 9,812 are CI8 and 600 RGBA16;
the rest are intensity, intensity/alpha or RGBA32. The root extension archive's
13 standalone PNGs are not unmatched mod images.

All 20,323 distinct `mk64.o2r` texture keys matched this checkout's generated
headers in both directions. The archive had 1,182 duplicate names, including
362 texture names, with identical contents. The extension archive added 38 native
textures. None of the 15 nominal size exceptions had a sidecar: 13 were TLUT-named;
the 128- and 1,024-byte sizes of `common_shadow_i4` and `D_0D006AD8` also occur
explicitly in `yamls/us/textures/common_data.yml`. Do not infer broken PNGs from these.

The matched native payloads total 41.21 MiB, encoded PNGs 421.46 MiB and one
decoded copy of all replacements **3,674.62 MiB**. The 9,504 kart images alone
account for 2,376 MiB (64×64 CI8 to 256×256 RGBA). The 9,256 remaining kart keys
are wheel TLUTs or palettes. All 20 stock minimaps and all 20 menu previews matched.

### Course evidence

The 20 stock courses had 5,570 display-list visits and 4,125 resolved texture
instructions, with no unresolved scanned hash targets. There were 53 keys shared
across stock courses. Of 478 distinct keys with static evidence, 415 had replacements.
Including local inventory gives 435 of 520 (356.81 MiB decoded). Of 85 uncovered
keys, 36 are palette-named and six are framebuffer targets, leaving 43 for review.

Matched/total below includes local inventory and referenced non-local assets;
these ratios do not measure the fraction of visible pixels replaced.

- Mushroom: Luigi Raceway 40/48; Moo Moo Farm 49/52; Koopa Troopa Beach 27/31; Kalimari Desert 52/54.
- Flower: Toad's Turnpike 35/54; Frappe Snowland 14/17; Choco Mountain 23/23; Mario Raceway 33/36.
- Star: Wario Stadium 18/25; Sherbet Land 15/15; Royal Raceway 46/48; Bowser's Castle 36/38.
- Special: DK's Jungle Parkway 34/40; Yoshi Valley 21/22; Banshee Boardwalk 26/32; Rainbow Road 30/55.
- Battle: Big Donut 5/5; Block Fort 8/8; Double Deck 3/3; Skyscraper 24/24. None has
  a dedicated `textures/tracks/` inventory in this archive; the references matter.

### Recommended checks and fixes

1. **Inspect the Rainbow Road neon mushroom cycle.** `sNeonMushroomList` in
   `src/update_objects.c` contains five 64×64 CI8 frames. Only 1–4 have 1024×1024
   PNGs. For consistent coverage, supply the corresponding fifth frame at
   `textures/tracks/rainbow_road/rainbow_road_data/d_course_rainbow_road_neon_mushroom5.png`
   or test the entire sequence at native resolution. Of 25 uncovered Rainbow Road
   keys, 22 are palette-named. A visible glitch has not been established.
2. **Review Toad's Turnpike near and distant traffic.** All 19 uncovered keys have
   display-list evidence, including 16 local vehicle textures. Prioritize `truck1_tyre`
   (25 static references), `unk_windshield1` (eight), bus doors and car/tanker LODs.
   Check transitions in motion; static references are not draw frequency.
3. **Preserve the six native screen tiles** shared by Luigi Raceway and Wario Stadium.
   Their track implementations write 64×32 framebuffer data into these targets.
   Avoid adding PNGs for them or replacing TLUTs as ordinary color images.
4. **If investigating memory pressure**, profile actual residency across course
   changes first. An optional 128×128 kart set would reduce the all-karts estimate
   from 2,376 to 594 MiB. Check the 32× `exhaust_0`–`exhaust_5` images too: they
   total 84 MiB and reach 4096 pixels in height. Preserve aspect and test transparency.
5. **Separately check Harbour's extension assets.** XML in `mat_mk64_HM` and
   `mat_mk64__64` requests `grayishtoblue.rgba` and `heart1.rgba` respectively.
   Only the corresponding `.ci8` paths were found. Verify the palette export and
   resource names; do not rename an indexed texture to stand in for its palette.
   This is separate from the stock pack's coverage.
