"""Validation and review state; no automatic morphology decisions."""

from collections import defaultdict
from datetime import datetime, timezone
from hashlib import sha256
from importlib.resources import files
import json
import math
import os
from pathlib import Path
import re
from statistics import mean, stdev
import tempfile

import cv2
import numpy as np
from PIL import Image, ImageOps

SCHEMA_VERSION = 1
CRITERIA = json.loads(files("cell_counting").joinpath("criteria.json").read_text(encoding="utf-8"))
STAGES = CRITERIA["review_stages"]
STATUSES = {"candidate", "clear", "boundary", "uncertain", "excluded"}
COUNTED = {"clear", "boundary"}
PATTERN = re.compile(r"^(\d+)h (.+)-(\d+)-(\d+)\.(?:jpg|jpeg|png|tif|tiff)(?:\.jpg)?$", re.I)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def digest(path):
    with Path(path).open("rb") as stream:
        return sha256(stream.read()).hexdigest()


def load(path):
    with Path(path).open(encoding="utf-8-sig") as stream:
        return json.load(stream)


def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False, suffix=".tmp") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        temporary = Path(stream.name)
    os.replace(temporary, path)


def oriented(path):
    with Image.open(path) as image:
        return ImageOps.exif_transpose(image).convert("RGB")


def image_path(project_path, record):
    return (Path(project_path).resolve().parent / record["image_path"]).resolve()


def metadata(filename):
    match = PATTERN.fullmatch(filename)
    if not match:
        raise ValueError(f"Filename must be TIMEh STRAIN-CULTURE-PANEL.jpg: {filename}")
    time, strain, culture, panel = match.groups()
    if int(culture) < 1 or int(panel) < 1:
        raise ValueError("Culture and panel numbers must be positive")
    return dict(time_h=int(time), strain=strain, culture=int(culture), panel=int(panel))


def state_hash(record):
    state = {key: record[key] for key in ("filename", "time_h", "strain", "culture", "panel", "dilution_factor", "source_sha256", "roi", "objects")}
    return sha256(json.dumps(state, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def signed_distance(record, obj):
    return cv2.pointPolygonTest(np.asarray(record["roi"], dtype=np.float32), (float(obj["x"]), float(obj["y"])), True)


def check_roi(roi, width, height):
    if not isinstance(roi, list) or len(roi) != 4:
        raise ValueError("ROI must have four corners in clockwise order: top-left, top-right, bottom-right, bottom-left")
    if any(not isinstance(v, list) or len(v) != 2 or any(type(n) not in (int, float) or not math.isfinite(n) for n in v) for v in roi):
        raise ValueError("ROI coordinates must be finite numbers")
    polygon = np.asarray(roi, dtype=np.float32)
    if not cv2.isContourConvex(polygon) or abs(cv2.contourArea(polygon)) < 1:
        raise ValueError("ROI must be a nonempty convex quadrilateral")
    if any(not (0 <= x < width and 0 <= y < height) for x, y in roi):
        raise ValueError("ROI lies outside the oriented source image")


def validate(project, path, final=False):
    errors, warnings = [], []
    if project.get("schema_version") != SCHEMA_VERSION or project.get("criteria_version") != CRITERIA["version"]:
        raise ValueError("Unsupported schema or counting criteria version")
    records = project.get("images")
    if not isinstance(records, list) or not records:
        raise ValueError("Project must contain at least one image")
    identities, names, timepoints = set(), set(), set()
    groups = defaultdict(list)
    for record in records:
        name = record.get("filename", "?")
        try:
            if Path(name).name != name or not name:
                raise ValueError("Filename must be a basename")
            if any(type(record[k]) is not int or record[k] < (0 if k == "time_h" else 1) for k in ("time_h", "culture", "panel")) or not isinstance(record["strain"], str) or not record["strain"].strip():
                raise ValueError("Time must be a nonnegative integer; culture/panel positive integers; strain nonempty text")
            identity = (record["time_h"], record["strain"], record["culture"], record["panel"])
            if identity in identities or name in names:
                raise ValueError("Duplicate filename or strain/culture/panel identity")
            identities.add(identity); names.add(name); timepoints.add(record["time_h"])
            if type(record["dilution_factor"]) not in (int, float) or not math.isfinite(record["dilution_factor"]) or record["dilution_factor"] <= 0:
                raise ValueError("Dilution factor must be a positive finite number")
            source = image_path(path, record)
            if not source.is_file() or digest(source) != record["source_sha256"]:
                raise ValueError("Source image missing or SHA-256 changed")
            size = oriented(source).size
            if list(size) != [record["width"], record["height"]]:
                raise ValueError("Source orientation or dimensions changed")
            if record["roi"] is not None:
                check_roi(record["roi"], *size)
            elif final:
                raise ValueError("ROI has not been defined")
            ids = set()
            for obj in record["objects"]:
                if not isinstance(obj["id"], str) or not obj["id"] or obj["id"] in ids:
                    raise ValueError("Object IDs must be unique nonempty strings within each image")
                ids.add(obj["id"])
                if obj["status"] not in STATUSES:
                    raise ValueError(f"Unknown status for {obj['id']}")
                if any(type(obj[k]) not in (int, float) or not math.isfinite(obj[k]) for k in ("x", "y")):
                    raise ValueError(f"Nonfinite coordinate for {obj['id']}")
                if not (0 <= obj["x"] < size[0] and 0 <= obj["y"] < size[1]):
                    raise ValueError(f"Object {obj['id']} outside source image")
                if final:
                    if obj["status"] == "candidate" or obj.get("visually_reviewed") is not True or not obj.get("reason", "").strip():
                        raise ValueError(f"Unreviewed object {obj['id']}")
                    if obj["status"] == "boundary" and obj.get("edge_contact_confirmed") is not True:
                        raise ValueError(f"Actual body-edge contact not confirmed for {obj['id']}")
                    if obj["status"] == "clear" and signed_distance(record, obj) < 0:
                        raise ValueError(f"Counted center outside ROI: review actual body contact and use boundary or exclude ({obj['id']})")
            counted = [o for o in record["objects"] if o["status"] in COUNTED]
            for i, obj in enumerate(counted):
                for other in counted[i + 1:]:
                    if math.hypot(obj["x"] - other["x"], obj["y"] - other["y"]) < 7:
                        warnings.append(f"{name}: close bodies {obj['id']}/{other['id']}; proximity never automatically merges buds")
            if final and (any(record.get("review", {}).get(stage) is not True for stage in STAGES) or record.get("reviewed_state_sha256") != state_hash(record)):
                raise ValueError("Review incomplete or ROI/objects edited after review")
            groups[record["strain"]].append(record)
        except (KeyError, TypeError, ValueError, OSError) as error:
            errors.append(f"{name}: {error}")
    if len(timepoints) != 1:
        errors.append("Use one timepoint per project/workbook")
    if final:
        if len({r.get("dilution_factor") for r in records}) != 1:
            errors.append("Use matching dilution factors throughout one raw-count project")
        for strain, rows in groups.items():
            cultures = defaultdict(list)
            for row in rows:
                cultures[row["culture"]].append(row)
            if set(cultures) != {1,2,3}:
                errors.append(f"{strain}: separate cultures 1, 2 and 3 are required")
            for culture, panels in cultures.items():
                if len(panels) != 2 or {p["panel"] for p in panels} != {1,2}:
                    errors.append(f"{strain}/{culture}: distinct panels 1 and 2 are required")
                if len({p["dilution_factor"] for p in panels}) != 1:
                    errors.append(f"{strain}/{culture}: panel dilution factors differ")
            if len({r["dilution_factor"] for r in rows}) != 1:
                errors.append(f"{strain}: raw culture means require matching dilution factors")
    return {"valid": not errors, "errors": errors, "warnings": warnings}


def require_valid(project, path, final=False):
    result = validate(project, path, final)
    if not result["valid"]:
        raise ValueError("\n".join(result["errors"]))
    return result


def counts(record):
    return sum(o["status"] in COUNTED for o in record["objects"]), sum(o["status"] == "uncertain" for o in record["objects"])


def summaries(project):
    grouped = defaultdict(lambda: defaultdict(list))
    for record in project["images"]:
        grouped[record["strain"]][record["culture"]].append(counts(record)[0])
    return [dict(strain=strain, culture_ids=sorted(cultures), culture_means=[mean(cultures[c]) for c in sorted(cultures)],
                 mean=mean([mean(v) for v in cultures.values()]), sd=stdev([mean(v) for v in cultures.values()]), n=len(cultures))
            for strain, cultures in sorted(grouped.items())]
