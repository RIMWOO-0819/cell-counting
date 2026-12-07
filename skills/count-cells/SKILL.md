---
name: count-cells
description: Count cells in uploaded microscopy images using the bundled candidate detector, Codex visual review, numbered evidence images, and Excel/CSV output. Use when the user uploads microscopy photos and asks for cell counting. Excludes colony counting and patient diagnostic interpretation.
---

# 사진으로 세포 계수

Accept photos and a short request such as “세포 계수해줘”. Do the processing yourself; users should not need commands, prescribed filenames, JSON editing, or replicate metadata. This is a local Codex plugin containing a skill and Python engine, not an autonomous model endpoint or a ChatGPT web plugin.

## Runtime

The plugin root is two directories above this SKILL.md. Use `scripts/run.py` below this skill as the entry point. It loads the bundled `src/cell_counting` package; it does not fetch GitHub code at runtime.

Choose a Python 3.11 or 3.12 interpreter (inspect available interpreters if needed). Run:

```
<python> <skill>/scripts/run.py prepare <original-photo> [more-photos] --output <new-session-folder>
```

The runner reuses available dependencies or creates an isolated runtime under the user's cache. Initial dependency setup needs internet; it never uploads microscopy data. A local photo must be accessible before the program can process it. If an attachment is visible but no original file path is available, use the host's attachment access tools; if the original cannot be retrieved, ask the user to attach the original file or provide its local path. Do not substitute a screenshot or fabricate a path.

Keep sessions/results in the current user-authorized workspace or destination, using a fresh folder per run. Do not modify original files or prior experiment results. Do not upload source photos or results to GitHub.

## Count with evidence

1. Open the original and generated `evidence/*_full.png` to establish the counting region. For this user's hemocytometer photographs, use the central complete 4×4 group of small squares; the boundary is the middle of the outer triple lines. Confirm automatic ROI proposals visually. If another photograph has no clear intended region, ask only the region question needed to count. Do not assume the entire image or guess a chamber dimension.
2. Work on `session.json`. Each image has a stable `image_id`, original filename/hash, EXIF-oriented source dimensions, ROI, candidate objects and review stages. Coordinates are pixels of the EXIF-oriented original, starting at top left. Set/correct four ROI corners in clockwise order (TL, TR, BR, BL). Then run `run.py propose <session.json>` to append candidates without deleting existing IDs. This is a proposal, not a count.
3. Inspect every candidate in the original-pixel object boards, and inspect ambiguous targets as separate original crops with coordinates. In `objects`, set `clear`, `boundary`, `uncertain` or `excluded`, an object-specific morphology reason, and `visually_reviewed: true` only after actually viewing it. A body touching any of the four outer edges is included as `boundary`, with `edge_contact_confirmed: true`. A completely outside body is excluded. Internal lines never cause duplicate counting.
4. Include recognizable independent bodies regardless of brightness, halo, sharpness or apparent focus. Soft edges are allowed. Several bright/dark peaks or vacuoles within one body do not create several cells. Only independently distinguishable budding bodies count separately. Never classify an entire strain differently based on brightness. Diffuse spots or unresolved independent bodies/contact remain `uncertain`, excluded from identified counts.
5. Review the entire unmarked ROI systematically, including grid lines, in overlapping original-resolution tiles. A candidate detector can miss dark or faint bodies: no detection is not evidence of absence. Add missed independent bodies to `objects` with unique `M0001`-style IDs, original x/y, classification, a specific reason and explicit visual-review flag. Avoid duplicate additions in overlapping tiles. Preserve existing IDs; exclude duplicates with reasons rather than silently deleting them. Keep tile coverage/review notes in the session for resumability. Do not set an inspection flag for a region not viewed.
6. Set each image's `review` flags `roi`, `full_roi`, `unmarked`, `duplicates`, `boundary` only after those reviews. Run `run.py render <session.json>`, open the final numbered ROI and reconcile every included ID with its body. Fix and re-render as needed. Uncertain bodies remain numbered in evidence but do not enter identified counts.
7. Run `run.py seal <session.json>` then `run.py export <session.json> --output <new-result-folder>`. The exporter rejects candidates, missing reasons, incomplete review, source changes, unconfirmed body contact and changes after sealing. Sealing records an AI-review snapshot. It does not certify biological accuracy or imply human confirmation.

If a dense image cannot be fully reviewed in the available turn, save a draft with explicit remaining tiles/objects and continue; never present an unreviewed detector total as a completed count. Do not bulk mark all candidates clear or all stages complete to bypass checks. Existing snapshots preserve completed reviews when a later correction is made; record the correction and reason before sealing again.

## Return to the user

Reply in Korean with a small per-photo table of identified count and uncertain count. Show or link numbered evidence and link `cell_counting_ai.xlsx`, `counts.csv` and `cells.csv`. State once that these are **AI 검토 계수**, and uncertain objects are excluded. Report material ambiguity about ROI or touching bodies.

Arbitrary filenames and a single photo are supported. Do not invent strain, time, dilution or biological replicate identity; do not compute culture statistics, cells/mL, significance or viability. The original `cell_counting` CLI remains available for separately labelled experiments and its original final-review checks. Never translate this AI result into a human-reviewed final experiment without actual user review.
