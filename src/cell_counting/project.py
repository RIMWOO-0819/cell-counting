"""Project preparation, explicit review application, and archival imports."""

from copy import deepcopy
import os
from pathlib import Path

from .imaging import propose_objects, propose_roi
from .model import CRITERIA, SCHEMA_VERSION, STAGES, STATUSES, counts, digest, image_path, load, metadata, now, oriented, require_valid, save, state_hash


def new_project():
    return {"schema_version":SCHEMA_VERSION, "criteria_version":CRITERIA["version"], "created_at":now(), "images":[], "history":[]}


def image_record(source, project_path, meta, dilution):
    image = oriented(source)
    return dict(filename=source.name, image_path=os.path.relpath(source, Path(project_path).resolve().parent), source_sha256=digest(source),
                width=image.width, height=image.height, dilution_factor=dilution, roi=None, objects=[],
                review={s:False for s in STAGES}, reviewed_state_sha256=None, **meta)


def prepare(images, path, dilution=1, roi_file=None):
    path = Path(path)
    if path.exists():
        raise ValueError("Project already exists; choose a new path")
    sources = sorted(p for p in Path(images).resolve().iterdir() if p.is_file() and p.suffix.lower() in {".jpg",".jpeg",".png",".tif",".tiff"})
    if not sources:
        raise ValueError("No source images found")
    roi_map = load(roi_file) if roi_file else {}
    if not isinstance(roi_map,dict) or set(roi_map)-{s.name for s in sources}:
        raise ValueError("ROI JSON must map source basenames to corners; unknown filenames are not accepted")
    project = new_project()
    for source in sources:
        record = image_record(source, path, metadata(source.name), dilution)
        image = oriented(source)
        record["roi"] = roi_map[source.name] if source.name in roi_map else propose_roi(image)
        if record["roi"]:
            from .model import check_roi
            check_roi(record["roi"], image.width, image.height)
            record["objects"] = propose_objects(image, record["roi"])
        project["images"].append(record)
    project["history"].append(dict(at=now(),action="prepare",note="ROI and detections are proposals; no review is confirmed."))
    require_valid(project,path)
    save(path,project)
    return project


def propose(project, path):
    project = deepcopy(project)
    require_valid(project,path)
    changed = 0
    for record in project["images"]:
        if not record["roi"]:
            continue
        import math
        additions=[p for p in propose_objects(oriented(image_path(path,record)),record["roi"])
                   if not any(math.hypot(p["x"]-o["x"],p["y"]-o["y"])<7 for o in record["objects"])]
        ids={o["id"] for o in record["objects"]};next_id=1
        for point in additions:
            while f"C{next_id:04}" in ids:next_id+=1
            point["id"]=f"C{next_id:04}";ids.add(point["id"])
        if additions:
            record["objects"].extend(additions)
            record["review"] = {s:False for s in STAGES};record["reviewed_state_sha256"] = None
            changed += 1
    project["history"].append(dict(at=now(),action="propose",images_changed=changed))
    require_valid(project,path)
    save(path,project)
    return project


def review_template(project):
    return dict(schema_version=SCHEMA_VERSION, criteria_version=CRITERIA["version"], images=[
        dict(filename=r["filename"], source_sha256=r["source_sha256"], base_state_sha256=state_hash(r),
             roi=r["roi"], decisions=[dict(id=o["id"],status=o["status"],reason=o["reason"],visually_reviewed=False) for o in r["objects"]],
             manual_additions=[],review={s:False for s in STAGES}) for r in project["images"]])


def apply_review(project, path, review):
    require_valid(project,path)
    if review.get("schema_version") != SCHEMA_VERSION or review.get("criteria_version") != CRITERIA["version"]:
        raise ValueError("Review schema or criteria mismatch")
    project = deepcopy(project); by_name={r["filename"]:r for r in project["images"]};seen=set();events=[]
    patches = review.get("images")
    if not isinstance(patches,list) or not patches:
        raise ValueError("Review must contain image patches")
    for patch in patches:
        name=patch["filename"]
        if name not in by_name or name in seen:
            raise ValueError(f"Unknown or repeated review image: {name}")
        seen.add(name);record=by_name[name]
        if patch.get("source_sha256") != record["source_sha256"] or patch.get("base_state_sha256") != state_hash(record):
            raise ValueError(f"Stale review or different source image: {name}; create a fresh review-template")
        if "roi" in patch:
            record["roi"]=patch["roi"]
        by_id={o["id"]:o for o in record["objects"]};touched=set()
        for decision in patch.get("decisions",[]):
            identifier=decision["id"]
            if identifier not in by_id or identifier in touched:
                raise ValueError(f"Unknown or repeated decision ID: {name}/{identifier}")
            touched.add(identifier);before=deepcopy(by_id[identifier])
            by_id[identifier].update({k:decision[k] for k in ("x","y","status","reason","visually_reviewed","edge_contact_confirmed") if k in decision})
            events.append(dict(filename=name,id=identifier,before=before,after=deepcopy(by_id[identifier])))
        for addition in patch.get("manual_additions",[]):
            if not isinstance(addition.get("id"),str) or addition["id"] in by_id:
                raise ValueError(f"Manual ID is missing or already exists: {name}")
            obj={k:addition[k] for k in ("id","x","y","status","reason","visually_reviewed")}
            obj["edge_contact_confirmed"]=addition.get("edge_contact_confirmed",False)
            record["objects"].append(obj);by_id[obj["id"]]=obj
            events.append(dict(filename=name,id=obj["id"],before=None,after=deepcopy(obj)))
        record["review"]={s:patch.get("review",{}).get(s) is True for s in STAGES}
        record["reviewed_state_sha256"]=state_hash(record) if all(record["review"].values()) else None
    project["history"].append(dict(at=now(),action="apply-review",changes=events))
    require_valid(project,path)
    save(path,project)
    return project


def import_legacy(source_json, images, path, accept_reviewed=False, dilution=None):
    if Path(path).exists():
        raise ValueError("Project already exists; archival source is never overwritten")
    rows=load(source_json)
    if not isinstance(rows,list) or not rows:
        raise ValueError("Expected a nonempty list of prior image records")
    project=new_project()
    for old in rows:
        if Path(old["filename"]).name!=old["filename"] or "/" in old["filename"] or "\\" in old["filename"]:
            raise ValueError("Legacy filename must be a basename inside the selected image folder")
        source=Path(images).resolve()/old["filename"]
        factor=old.get("dilution_factor",dilution)
        if factor is None:
            raise ValueError("Legacy dilution is missing; specify --dilution explicitly")
        record=image_record(source, path, {k:old[k] for k in ("time_h","strain","culture","panel")},factor)
        if old.get("source_sha256") and old["source_sha256"]!=record["source_sha256"]:
            raise ValueError(f"Legacy source hash differs: {old['filename']}")
        record["roi"]=old["roi_polygon_display"]
        for point in old["points"]:
            obj=dict(id=str(point["id"]),x=point["x"],y=point["y"],status=point["status"],reason=point.get("reason") or "Imported unchanged classification from completed prior review.",
                     visually_reviewed=bool(accept_reviewed and point.get("visually_reviewed")),edge_contact_confirmed=bool(accept_reviewed and point["status"]=="boundary"),previous_status=point.get("previous_status",""))
            record["objects"].append(obj)
        identified,uncertain=counts(record)
        if identified!=old["count"] or uncertain!=old["uncertain_count"]:
            raise ValueError(f"Legacy totals do not reconcile with objects: {old['filename']}")
        if accept_reviewed:
            if not (old.get("roi_reviewed") and old.get("final_numbered_roi_reviewed")):
                raise ValueError(f"Legacy review completion missing: {old['filename']}")
            record["review"]={s:True for s in STAGES};record["reviewed_state_sha256"]=state_hash(record)
        record["previous_count"]=old.get("old_count")
        project["images"].append(record)
    project["history"].append(dict(at=now(),action="import-reviewed" if accept_reviewed else "import-legacy",source_json_sha256=digest(source_json)))
    require_valid(project,path,final=accept_reviewed)
    save(path,project)
    return project
