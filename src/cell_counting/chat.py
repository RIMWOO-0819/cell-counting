"""Photo-only intake and AI-reviewed image counts; independent of culture statistics."""

import argparse
from copy import deepcopy
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import shutil
import uuid

import xlsxwriter

from .export import csv_file
from .imaging import propose_objects, propose_roi, render
from .model import CRITERIA, STAGES, STATUSES, check_roi, counts, digest, image_path, load, now, oriented, save, signed_distance


def review_hash(record):
    content = {k: record[k] for k in ("filename", "source_sha256", "roi", "objects")}
    return sha256(json.dumps(content, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def prepare_photos(sources, output):
    output = Path(output)
    if output.exists():
        raise ValueError("Use a new session folder; existing work is never overwritten")
    sources = [Path(p).resolve() for p in sources]
    if not sources or any(not p.is_file() for p in sources):
        raise ValueError("Provide existing source image files")
    for path in sources:
        oriented(path)  # Check all inputs before creating a session.
    output.mkdir(parents=True)
    (output/"sources").mkdir()
    session = dict(chat_schema_version=1, criteria_version=CRITERIA["version"], reviewer_type="ai",
                   human_confirmed=False, created_at=now(), images=[], history=[])
    for index, source in enumerate(sources, 1):
        target = output/"sources"/f"I{index:04}{source.suffix.lower()}"
        shutil.copy2(source, target)
        image = oriented(target)
        roi = propose_roi(image)
        session["images"].append(dict(filename=source.name, image_id=f"I{index:04}", image_path=str(target.relative_to(output)),
            source_sha256=digest(target), width=image.width, height=image.height, roi=roi,
            objects=propose_objects(image, roi) if roi else [], review=dict.fromkeys(STAGES, False), reviewed_state_sha256=None))
    path = output/"session.json"
    save(path, session)
    render(session, path, output/"evidence")
    return path


def validate_chat(session, path, final=False, require_seal=True):
    if session.get("chat_schema_version") != 1 or session.get("criteria_version") != CRITERIA["version"]:
        raise ValueError("Unknown chat schema or counting criteria")
    if session.get("reviewer_type") != "ai" or session.get("human_confirmed") is not False:
        raise ValueError("This workflow exports AI review, never human confirmation")
    if not isinstance(session.get("images"), list) or not session["images"]:
        raise ValueError("No images in session")
    names = set()
    for record in session["images"]:
        name = record["image_id"]
        if name in names:
            raise ValueError("Repeated image ID")
        names.add(name)
        source = image_path(path, record)
        if not source.is_file() or digest(source) != record["source_sha256"]:
            raise ValueError(f"{name}: source image missing or changed")
        if oriented(source).size != (record["width"], record["height"]):
            raise ValueError(f"{name}: source orientation/dimensions changed")
        if record["roi"] is not None:
            check_roi(record["roi"], record["width"], record["height"])
        elif final:
            raise ValueError(f"{name}: define the reviewed counting region")
        identifiers = set()
        for obj in record["objects"]:
            if not isinstance(obj.get("id"), str) or not obj["id"] or obj["id"] in identifiers:
                raise ValueError(f"{name}: missing or repeated object ID")
            identifiers.add(obj["id"])
            if obj["status"] not in STATUSES:
                raise ValueError(f"{name}: unknown classification")
            for key, maximum in (("x", record["width"]), ("y", record["height"])):
                value = obj[key]
                if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value < maximum:
                    raise ValueError(f"{name}/{obj['id']}: coordinate outside source")
            if final:
                if obj["status"] == "candidate" or obj.get("visually_reviewed") is not True or not isinstance(obj.get("reason"), str) or not obj["reason"].strip():
                    raise ValueError(f"{name}/{obj['id']}: AI visual review and reason required")
                if obj["status"] == "boundary" and obj.get("edge_contact_confirmed") is not True:
                    raise ValueError(f"{name}/{obj['id']}: actual body-edge contact must be reviewed")
                if obj["status"] == "clear" and signed_distance(record, obj) < 0:
                    raise ValueError(f"{name}/{obj['id']}: center outside ROI; review body-edge contact")
        if final:
            if any(record["review"].get(stage) is not True for stage in STAGES):
                raise ValueError(f"{name}: incomplete visual review stages")
            if require_seal and record.get("reviewed_state_sha256") != review_hash(record):
                raise ValueError(f"{name}: review seal missing or state changed")


def propose_chat(path):
    session = load(path)
    validate_chat(session, path)
    for record in session["images"]:
        if not record["roi"]:
            continue
        ids = {o["id"] for o in record["objects"]}
        for obj in propose_objects(oriented(image_path(path, record)), record["roi"]):
            if any(math.hypot(obj["x"]-old["x"], obj["y"]-old["y"]) < 7 for old in record["objects"]):
                continue
            index = 1
            while f"C{index:04}" in ids:
                index += 1
            obj["id"] = f"C{index:04}"
            ids.add(obj["id"])
            record["objects"].append(obj)
            record["review"] = dict.fromkeys(STAGES, False)
            record["reviewed_state_sha256"] = None
    save(path, session)
    render(session, path, Path(path).parent/"evidence")


def seal(path):
    session = load(path)
    validate_chat(session, path, final=True, require_seal=False)
    # Each successful AI review keeps a complete classification snapshot for later comparison.
    session["history"].append(dict(at=now(), action="ai-review", images=deepcopy(session["images"])))
    for record in session["images"]:
        record["reviewed_state_sha256"] = review_hash(record)
    save(path, session)


def export_chat(path, output):
    session = load(path)
    validate_chat(session, path, final=True)
    output = Path(output)
    if output.exists():
        raise ValueError("Use a new output directory")
    output.parent.mkdir(parents=True, exist_ok=True)
    partial = output.parent/f".partial-{uuid.uuid4().hex}"
    partial.mkdir()
    image_rows = [[r["image_id"], r["filename"], *counts(r), "AI-reviewed; not human-confirmed"] for r in session["images"]]
    object_rows = [[r["image_id"], r["filename"], o["id"], o["x"], o["y"], o["status"], o["reason"]] for r in session["images"] for o in r["objects"]]
    count_headers = ["Image ID", "Filename", "Identified cells", "Uncertain objects", "Review type"]
    cell_headers = ["Image ID", "Filename", "Object ID", "X", "Y", "Status", "Reason"]
    csv_file(partial/"counts.csv", [count_headers]+image_rows)
    csv_file(partial/"cells.csv", [cell_headers]+object_rows)
    with xlsxwriter.Workbook(partial/"cell_counting_ai.xlsx", {"strings_to_formulas": False, "strings_to_urls": False}) as book:
        header = book.add_format({"bold": True, "bg_color": "#DCEBF7"})
        raw, cells, rules = [book.add_worksheet(name) for name in ("Counts", "Cells", "Rules")]
        for sheet, columns, rows in ((raw, count_headers, image_rows), (cells, cell_headers, object_rows)):
            sheet.write_row(0, 0, columns, header)
            sheet.freeze_panes(1, 0)
            sheet.set_column(0, len(columns)-1, 22)
            for index, row in enumerate(rows, 1):
                sheet.write_row(index, 0, row)
        cells.set_column(6, 6, 90)
        end = max(2, len(object_rows)+1)
        for index, row in enumerate(image_rows, 1):
            key = f'A{index+1}'
            raw.write_formula(index, 2, f'=COUNTIFS(Cells!A$2:A${end},{key},Cells!F$2:F${end},"clear")+COUNTIFS(Cells!A$2:A${end},{key},Cells!F$2:F${end},"boundary")', None, row[2])
            raw.write_formula(index, 3, f'=COUNTIFS(Cells!A$2:A${end},{key},Cells!F$2:F${end},"uncertain")', None, row[3])
        rules.write_column(0, 0, ["AI-reviewed image counts; not human-confirmed.", "No inferred timepoint, strain, culture, dilution, cells/mL or significance.", "No culture statistics are calculated for unlabelled image uploads.", f"Criteria: {CRITERIA['version']}"])
        rules.set_column(0, 0, 110)
    render(session, path, partial/"evidence")
    archived = deepcopy(session)
    (partial/"sources").mkdir()
    for index, record in enumerate(archived["images"], 1):
        source = image_path(path, record)
        target = partial/"sources"/f"I{index:04}{source.suffix}"
        shutil.copy2(source, target)
        record["image_path"] = target.relative_to(partial).as_posix()
    validate_chat(archived, partial/"audit.json", final=True)
    save(partial/"audit.json", archived)
    save(partial/"criteria.json", CRITERIA)
    save(partial/"manifest.json", dict(review_type="ai", human_confirmed=False, totals=dict(images=len(image_rows), identified=sum(r[2] for r in image_rows), uncertain=sum(r[3] for r in image_rows)), files={p.relative_to(partial).as_posix():digest(p) for p in partial.rglob("*") if p.is_file()}))
    os.rename(partial, output)
    return image_rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prep = commands.add_parser("prepare")
    prep.add_argument("images", nargs="+", type=Path)
    prep.add_argument("--output", required=True, type=Path)
    for name in ("propose", "render", "seal", "export"):
        child = commands.add_parser(name)
        child.add_argument("session", type=Path)
        if name == "export":
            child.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    if args.command == "prepare":
        print(prepare_photos(args.images, args.output))
    elif args.command == "propose":
        propose_chat(args.session)
    elif args.command == "render":
        session = load(args.session)
        validate_chat(session, args.session)
        render(session, args.session, args.session.parent/"evidence")
    elif args.command == "seal":
        seal(args.session)
    else:
        print(json.dumps(export_chat(args.session, args.output), ensure_ascii=False))


if __name__ == "__main__":
    main()
