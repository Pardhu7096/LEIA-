# Reel MVP: local generation

Generates a 1080×1920 property reel (20–35 s, H.264/AAC MP4) on a local
machine from an approved listing's marketing job. Nothing is published
automatically: a person reviews the reel and posts it through Metricool.

Code: `backend/studio_render/`. Tests: `backend/tests/test_studio_render.py`.

## Pipeline

| Step | Module | What it does |
|---|---|---|
| Script | `script.py` | Fixed Capture–Convince–Convert templates in Telugu-English, filled only from the job snapshot. Lines whose facts are missing or unverified are left out. A validator rejects any number not traceable to the snapshot and banned superlatives. LEIA is always లేయా in Telugu. |
| Voice | `voice.py` | One WAV per line. `silent` (tests), `recorded` (human recording per line), `sarvam` (paid; blocked unless `--allow-paid`, `SARVAM_API_KEY` and `SARVAM_SPEAKER` are set). |
| Captions | `captions.py` | Telugu (Noto Sans Telugu) + English (Noto Sans) burned in as ASS, timed to each line; SRT written beside the reel. Caption text *is* the script text. |
| Compose | `compose.py` | One segment per line (cover photo, walkthrough footage, panning photos), crossfades aligned to the narration, end card with the large logo and the CTA, logo top-left and translucent watermark. Narration normalised to −14 LUFS. |
| QC | `qc.py` | Resolution, codec, 30 fps, AAC 48 kHz, 20–35 s, audio/video length match, fast start, size, loudness, true peak, frozen picture, black frames, caption coverage, లేయా spelling, CTA. |

### Script rules

| Line | Section | Included when |
|---|---|---|
| `capture_hook` | Capture | always (locality/city, BHK or plot area, type) |
| `capture_specs` | Capture | facing and/or area present |
| `convince_price` | Convince | always (exact price; never rounded) |
| `convince_highlights` | Convince | up to 3 of: ready to move, gated community, lift, amenities, security (only if `project_source` is observed/document_checked); car parking (only if `parking_source` is verified) |
| `convince_trust` | Convince | builder name, and RERA number only when `rera_verified` |
| `convert_cta` | Convert | always: "Book a consultation with LEIA" |
| `convert_call` | Convert | agent phone with `phone_verified_at` |

If the reel would exceed 35 s, `convince_trust` and then `convince_highlights`
are dropped. The CTA is never dropped. Short scripts get longer pauses (up to
1.1 s) to reach 20 s.

Nearby places are **not** in the snapshot yet, so the reel never mentions them.

## Setup (Windows, no system changes)

FFmpeg and the fonts are **not** in Git (binaries and font files are ignored).
They live in `D:\LEIA-studio-tools`, outside the repository, and are found
through two environment variables. Nothing is added to PATH or installed
system-wide.

### Pinned tools

| Item | Version and source | Archive SHA-256 | Licence |
|---|---|---|---|
| FFmpeg + ffprobe | 9.1 "essentials" build by gyan.dev: `https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-essentials_build.zip` (119,467,219 bytes) | `b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd`; matches both gyan.dev's published `.sha256` and the GitHub release asset digest | GPL v3 (built with `--enable-gpl --enable-version3`, includes libx264). We only run the executables; nothing is linked or redistributed. |
| Noto Sans Telugu | v2.005: `https://github.com/notofonts/telugu/releases/download/NotoSansTelugu-v2.005/NotoSansTelugu-v2.005.zip` | `3553e00ca341dc06f4a143c604dd93a1342553169b5a06dc8b0ff50ab6eba0a2` (no upstream digest is published; this is the hash we pinned on 2026-11-28) | SIL Open Font License 1.1 |
| Noto Sans (Latin) | v2.015: `https://github.com/notofonts/latin-greek-cyrillic/releases/download/NotoSans-v2.015/NotoSans-v2.015.zip` | `0c34df072a3fa7efbb7cbf34950e1f971a4447cffe365d3a359e2d4089b958f5` (pinned 2026-11-28) | SIL Open Font License 1.1 |

The FFmpeg build includes the libraries Telugu captions need: `libass`,
`libharfbuzz`, `libfreetype` and `libfribidi`.

Extracted files used by the pipeline:

| File | SHA-256 |
|---|---|
| `ffmpeg-9.1-essentials_build/bin/ffmpeg.exe` | `ed8f66cb877087a96f5bbb40a2944f0e764f2ad8870d5cb647360d912e62bc07` |
| `ffmpeg-9.1-essentials_build/bin/ffprobe.exe` | `df0199f606faa88e9ad192732a7c3987acfb647663534c297772e17730611a08` |
| `fonts/NotoSansTelugu-Bold.ttf` (hinted) | `ec98c4f82abfe52ebe00be298d39c469deb86cf027929987759ba1eab361fbb4` |
| `fonts/NotoSansTelugu-SemiBold.ttf` (hinted) | `3046d6a938690ad7daeb1e4e1f87901d61c61b60abef6ed3fd9f5f7911890704` |
| `fonts/NotoSans-Bold.ttf` (hinted) | `1df075a380fc7cb898acf64c1f7b3b4dd780de3caa860178bf929de35817a913` |
| `fonts/NotoSans-SemiBold.ttf` (hinted) | `a4e91fd530ac2b4ef5367240144ff37d7d65d66cf76f2e9a2187b93c676f92d0` |
| `fonts/NotoSans-ExtraBold.ttf` (hinted) | `9f8776ead0801ab77a3d8b372df8a57a4405ea2caf945f9a66007d6b71448a60` |

Keep each font's `OFL.txt` beside it (`fonts/OFL-NotoSansTelugu.txt`; the
Noto Sans zip has its own `OFL.txt`).

### Reproduce the setup (Git Bash)

```bash
T=/d/LEIA-studio-tools; mkdir -p $T/download $T/fonts-dl $T/fonts
cd $T/download
curl -fsSL --proto '=https' -o ffmpeg-9.1-essentials_build.zip \
  https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-essentials_build.zip
echo "b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd  ffmpeg-9.1-essentials_build.zip" | sha256sum -c -
unzip -q ffmpeg-9.1-essentials_build.zip -d $T

cd $T/fonts-dl
curl -fsSL --proto '=https' -O https://github.com/notofonts/telugu/releases/download/NotoSansTelugu-v2.005/NotoSansTelugu-v2.005.zip
curl -fsSL --proto '=https' -O https://github.com/notofonts/latin-greek-cyrillic/releases/download/NotoSans-v2.015/NotoSans-v2.015.zip
printf '%s\n' \
  "3553e00ca341dc06f4a143c604dd93a1342553169b5a06dc8b0ff50ab6eba0a2  NotoSansTelugu-v2.005.zip" \
  "0c34df072a3fa7efbb7cbf34950e1f971a4447cffe365d3a359e2d4089b958f5  NotoSans-v2.015.zip" | sha256sum -c -
unzip -q -o -j NotoSansTelugu-v2.005.zip NotoSansTelugu/hinted/ttf/NotoSansTelugu-Bold.ttf \
  NotoSansTelugu/hinted/ttf/NotoSansTelugu-SemiBold.ttf -d $T/fonts
unzip -p NotoSansTelugu-v2.005.zip OFL.txt > $T/fonts/OFL-NotoSansTelugu.txt
unzip -q -o -j NotoSans-v2.015.zip NotoSans/hinted/ttf/NotoSans-Bold.ttf \
  NotoSans/hinted/ttf/NotoSans-SemiBold.ttf NotoSans/hinted/ttf/NotoSans-ExtraBold.ttf -d $T/fonts
unzip -p NotoSans-v2.015.zip OFL.txt > $T/fonts/OFL-NotoSans.txt
```

Then, in PowerShell, for each session:

```powershell
cd D:\LEIA-studio\backend
$env:LEIA_FFMPEG_DIR = "D:\LEIA-studio-tools\ffmpeg-9.1-essentials_build\bin"
$env:LEIA_STUDIO_FONTS = "D:\LEIA-studio-tools\fonts"
```

The pipeline's Python dependencies are already in the backend environment:
Pillow, httpx (Sarvam only) and the standard library. No new packages.

## Usage

```powershell
# 1. Review the script for a job (job detail JSON from GET /staff/marketing/jobs/{id})
..\..\LEIA\backend\.venv\Scripts\python.exe -m studio_render script --snapshot job.json

# 2. Render
..\..\LEIA\backend\.venv\Scripts\python.exe -m studio_render render `
  --snapshot job.json --media-dir D:\studio-media\<property> --logo D:\studio-media\leia-logo.png `
  --voice recorded --recorded-dir D:\studio-media\<property>\voice --out D:\studio-renders --internal-test
```

- `--internal-test` is required. Command-line reels always carry the NOT FOR PUBLICATION
  banner, because the command cannot check that the listing was verified. Use the worker for a
  publishable reel (see [WORKFLOW.md](WORKFLOW.md#publication-safeguard-migration-022)).
- `--media-dir`: files named `<media id>.<ext>` for the media ids in the
  snapshot (cover, photos, walkthrough). Other files are ignored.
- `--voice recorded`: `<line id>.wav|.mp3|.m4a` per script line (ids from step 1).
- `--voice sarvam --allow-paid`: only after paid use is approved. Prints the
  character count and cost first (about 225 characters ≈ ₹0.68 per reel on
  `bulbul:v3`, pay-as-you-go ₹3 per 1,000 characters; ₹100 signup credit).
- Each run writes `reel.mp4`, `reel.srt`, `script.json`, `post-caption.txt`
  (draft text for Metricool, built from the same verified lines), `qc.json`
  and a `work/` folder with intermediate files.

### Test assets

`python -m studio_render test-assets --out <dir>` creates a fictional listing,
placeholder photos/footage and a placeholder logo, marked with a
`TEST_PLACEHOLDER` file. Rendering from such a folder requires
`--internal-test`, burns a red "NOT FOR PUBLICATION" banner into every frame and
makes QC report `publishable: false`.

## Before the first publishable reel

1. Official LEIA emerald logo (transparent PNG, at least 800 px wide).
2. A real approved job's JSON, its cover/photos and an authorised walkthrough.
3. Andhra Telugu-English female narration: either recorded per line or Sarvam
   (choose the speaker by ear; the docs do not label genders).
4. A native speaker reviews the Telugu templates in `script.py` (spacing of
   postpositions such as "లేయా తో", word choice) and the rendered captions.
5. An admin confirms the listing in `/studio/` (**Publication check**), then the worker
   renders it.
6. Human review of the reel, then manual posting in Metricool.

## Tests

```powershell
..\..\LEIA\backend\.venv\Scripts\python.exe -m pytest tests/test_studio_render.py -q
```

Unit tests need nothing. The end-to-end render test runs when
`LEIA_FFMPEG_DIR` and `LEIA_STUDIO_FONTS` are set.

## Verification record (2026-11-28, Windows 11, Python 3.14, branch `feature/studio-reel-mvp` from `d7f531b`)

| Run | Result |
|---|---|
| `tests/test_studio_render.py` with FFmpeg and fonts configured | **32 passed** (includes one end-to-end placeholder render) |
| Full backend suite `pytest tests` (no `TEST_DATABASE_URL`, FFmpeg unset) | **364 passed, 90 skipped**. The skips are database-dependent integration tests (they need an empty local test database) plus the end-to-end render test. 0 failed. |
| Internal test reel (fictional listing, placeholder footage and logo, Windows offline English test voice via `--voice recorded`) | **16 of 16 QC checks passed**: 1080×1920; H.264 High yuv420p; 30 fps; AAC 48 kHz stereo; 24.63 s; video 24.63 s vs audio 24.61 s; fast start; 9.3 MB; −14.3 LUFS; −1.9 dBTP; no frozen picture; no black frames; all 6 lines captioned in Telugu and English; లేయా spelling; CTA present. QC verdict: **internal test only, not publishable**. |
| Telugu shaping | Conjuncts (క్ష, ద్వా, స్వా, శ్రీ, ఫ్లా) and లేయా checked visually in a libass render |

The internal test reel and its assets are kept outside Git in
`D:\LEIA-studio-tools\test-run\` and must never be published.

Not yet verified: Telugu narration (no Telugu voice has been produced yet), a
real listing's media, the official logo, and a native-speaker review of the
captions.
