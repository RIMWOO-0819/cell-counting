from copy import deepcopy
import json
from pathlib import Path
from statistics import stdev
import xml.etree.ElementTree as E
import zipfile

import numpy as np
import pytest
from PIL import Image,ImageDraw

from cell_counting.cli import main
from cell_counting.export import export_project
from cell_counting.imaging import propose_objects
from cell_counting.model import CRITERIA, STAGES, counts, digest, load, metadata, oriented, require_valid, save, state_hash, summaries, validate
from cell_counting.project import apply_review, import_legacy, prepare, propose, review_template


def reseal(record):
    record["reviewed_state_sha256"]=state_hash(record)


def test_raw_counts_and_independent_culture_sample_sd(reviewed):
    project,path=reviewed
    require_valid(project,path,final=True)
    result=summaries(project)[0]
    assert result["culture_means"]==[2.5,3.5,4.5]
    assert result["mean"]==3.5 and result["sd"]==stdev([2.5,3.5,4.5]) and result["n"]==3
    assert sum(counts(r)[0] for r in project["images"])==21
    assert project["images"][0]["dilution_factor"]==100


def test_close_buds_are_not_merged_and_uncertain_never_counts(reviewed):
    project,path=reviewed;record=project["images"][0]
    record["objects"][1]["x"]=record["objects"][0]["x"]+3
    record["objects"].append(dict(id="U1",x=60,y=60,status="uncertain",reason="Diffuse spot, no independent body resolved.",visually_reviewed=True))
    reseal(record);result=validate(project,path,final=True)
    assert result["valid"] and result["warnings"]
    assert counts(record)==(2,1)


def test_boundary_depends_on_body_contact_not_centroid(reviewed):
    project,path=reviewed;record=project["images"][0];obj=record["objects"][0]
    obj.update(x=8,status="boundary",edge_contact_confirmed=True,reason="Body overlaps left edge in source crop.")
    reseal(record);assert validate(project,path,final=True)["valid"]
    obj["edge_contact_confirmed"]=False;reseal(record)
    assert not validate(project,path,final=True)["valid"]
    obj["status"]="clear";reseal(record)
    assert not validate(project,path,final=True)["valid"]


@pytest.mark.parametrize("mutation",["candidate","duplicate_id","point_change","metadata_change","missing_stage","bad_coordinate","bad_roi","missing_panel","wrong_dilution","wrong_culture_id","wrong_panel_id"])
def test_final_export_rejects_unreviewed_or_inconsistent_data(reviewed,mutation,tmp_path):
    project,path=reviewed;record=project["images"][0]
    if mutation=="candidate":record["objects"][0]["status"]="candidate";reseal(record)
    elif mutation=="duplicate_id":record["objects"][1]["id"]=record["objects"][0]["id"];reseal(record)
    elif mutation=="point_change":record["objects"][0]["x"]+=1
    elif mutation=="metadata_change":record["strain"]="Different"
    elif mutation=="missing_stage":record["review"]["unmarked"]=False
    elif mutation=="bad_coordinate":record["objects"][0]["x"]=float("nan")
    elif mutation=="bad_roi":record["roi"]=[[10,10],[90,90],[90,10],[10,90]]
    elif mutation=="missing_panel":project["images"].pop()
    elif mutation=="wrong_dilution":record["dilution_factor"]=10;reseal(record)
    elif mutation=="wrong_culture_id":record["culture"]=4;reseal(record)
    elif mutation=="wrong_panel_id":record["panel"]=9;reseal(record)
    with pytest.raises(ValueError):export_project(project,path,tmp_path/"out")
    assert not (tmp_path/"out").exists()


def test_source_image_change_invalidates_review(reviewed):
    project,path=reviewed
    Image.new("RGB",(100,100),"white").save(path.parent/project["images"][0]["image_path"])
    assert not validate(project,path,final=True)["valid"]


def test_manual_addition_and_audit_are_atomic_and_state_bound(reviewed):
    project,path=reviewed;save(path,project)
    patch=review_template(project);patch["images"]=patch["images"][:1];entry=patch["images"][0]
    entry["decisions"]=[];entry["review"]={s:True for s in STAGES}
    entry["manual_additions"]=[dict(id="M99",x=65,y=65,status="clear",reason="Unmarked independent body confirmed on grid line.",visually_reviewed=True)]
    changed=apply_review(project,path,patch)
    assert counts(changed["images"][0])[0]==3 and validate(changed,path,final=True)["valid"]
    assert changed["history"][-1]["changes"][0]["before"] is None
    saved=path.read_bytes()
    with pytest.raises(ValueError,match="Stale review"):apply_review(changed,path,patch)
    assert path.read_bytes()==saved


def test_prepare_never_confirms_review_and_does_not_overwrite(tmp_path):
    images=tmp_path/"images";images.mkdir();Image.new("RGB",(100,100),"gray").save(images/"0h Test-1-1.png")
    path=tmp_path/"project.json";project=prepare(images,path,dilution=1)
    assert project["images"][0]["roi"] is None
    assert not any(project["images"][0]["review"].values())
    saved=path.read_bytes()
    with pytest.raises(ValueError,match="already exists"):prepare(images,path)
    assert path.read_bytes()==saved


def test_exif_orientation_is_the_coordinate_system(tmp_path):
    source=tmp_path/"photo.jpg";exif=Image.Exif();exif[274]=6
    Image.new("RGB",(60,100),"gray").save(source,exif=exif)
    assert oriented(source).size==(100,60)


def test_new_candidates_preserve_existing_ids_and_require_review(reviewed):
    project,path=reviewed;record=project["images"][0]
    source=path.parent/record["image_path"];image=Image.open(source).convert("RGB")
    ImageDraw.Draw(image).ellipse((66,66,74,74),fill="white");image.save(source)
    record["source_sha256"]=digest(source);record["objects"][0]["id"]="C0001";reseal(record)
    existing=deepcopy(record["objects"]);changed=propose(project,path)
    assert changed["images"][0]["objects"][:len(existing)]==existing
    added=changed["images"][0]["objects"][len(existing):]
    assert added and added[0]["id"]=="C0002" and all(o["status"]=="candidate" for o in added)
    assert not validate(changed,path,final=True)["valid"]
    rerun=propose(changed,path)
    assert rerun["images"][0]["objects"]==changed["images"][0]["objects"]


def test_detector_proposes_bright_and_dark_bodies_without_counting():
    image=Image.new("RGB",(150,100),(130,130,130));draw=ImageDraw.Draw(image)
    draw.ellipse((36,36,44,44),fill=(250,250,250));draw.ellipse((96,36,104,44),fill=(15,15,15))
    points=propose_objects(image,[[10,10],[140,10],[140,90],[10,90]])
    assert any(abs(p["x"]-40)<4 and abs(p["y"]-40)<4 for p in points)
    assert any(abs(p["x"]-100)<4 and abs(p["y"]-40)<4 for p in points)
    assert all(p["status"]=="candidate" and not p["visually_reviewed"] for p in points)


def test_legacy_import_preserves_ids_counts_and_requires_explicit_review(reviewed,tmp_path):
    project,path=reviewed;legacy=[]
    for r in project["images"]:
        legacy.append(dict(filename=r["filename"],time_h=24,strain=r["strain"],culture=r["culture"],panel=r["panel"],dilution_factor=100,roi_polygon_display=r["roi"],points=r["objects"],count=counts(r)[0],uncertain_count=0,source_sha256=r["source_sha256"],roi_reviewed=True,final_numbered_roi_reviewed=True))
    source=tmp_path/"legacy.json";save(source,legacy)
    legacy[0]["points"][0]["reason"]="";save(source,legacy)
    imported=import_legacy(source,tmp_path/"images",tmp_path/"import.json",accept_reviewed=True)
    assert [counts(r) for r in imported["images"]]==[counts(r) for r in project["images"]]
    assert imported["images"][0]["objects"][0]["id"]=="M0"
    assert imported["images"][0]["objects"][0]["reason"]=="Imported unchanged classification from completed prior review."
    legacy[0]["count"]+=1;save(source,legacy)
    with pytest.raises(ValueError,match="do not reconcile"):import_legacy(source,tmp_path/"images",tmp_path/"bad.json",accept_reviewed=True)
    assert not (tmp_path/"bad.json").exists()


def test_excel_formulas_cached_values_and_native_chart_match_reviewed_counts(reviewed,tmp_path):
    project,path=reviewed;out=tmp_path/"out";result=export_project(project,path,out)
    assert result["identified"]==21 and result["summary"][0]["sd"]==1
    assert all((out/name).exists() for name in ["counts.csv","cells.csv","summary.csv","audit.json","criteria.json","manifest.json","cell_counting.xlsx","evidence/001_unmarked.png"])
    ns={"s":"http://schemas.openxmlformats.org/spreadsheetml/2006/main","c":"http://schemas.openxmlformats.org/drawingml/2006/chart"}
    with zipfile.ZipFile(out/"cell_counting.xlsx") as z:
        sheet=E.fromstring(z.read("xl/worksheets/sheet1.xml"))
        assert float(sheet.find('.//s:c[@r="F9"]/s:v',ns).text)==3.5
        assert float(sheet.find('.//s:c[@r="G9"]/s:v',ns).text)==1
        assert "STDEV.S" in sheet.find('.//s:c[@r="G9"]/s:f',ns).text
        chart=E.fromstring(z.read("xl/charts/chart1.xml"));assert len(chart.findall('.//c:ser',ns))==3
        for name in z.namelist():
            if name.startswith("xl/worksheets/") and name.endswith(".xml"):
                assert not E.fromstring(z.read(name)).findall('.//s:c[@t="e"]',ns)
    saved=(out/"cell_counting.xlsx").read_bytes()
    with pytest.raises(ValueError,match="already exists"):export_project(project,path,out)
    assert (out/"cell_counting.xlsx").read_bytes()==saved


def test_zero_cell_dataset_exports_valid_ranges(reviewed,tmp_path):
    project,path=reviewed
    for record in project["images"]:record["objects"]=[];reseal(record)
    report=export_project(project,path,tmp_path/"zero")
    assert report["identified"]==0 and report["summary"][0]["sd"]==0
    with zipfile.ZipFile(tmp_path/"zero/cell_counting.xlsx") as z:
        xml=z.read("xl/worksheets/sheet2.xml").decode()
        assert "$B$8:$B$8" in xml and "$B$8:$B$7" not in xml


def test_cli_reports_validation_failure_without_traceback(reviewed,capsys):
    project,path=reviewed;project["images"][0]["review"]["unmarked"]=False;save(path,project)
    assert main(["validate",str(path),"--final"])==2
    assert '"valid": false' in capsys.readouterr().out


def test_legacy_double_extension_and_strain_hyphens_parse():
    assert metadata("0h Example-strain-1-2.jpg.jpg")==dict(time_h=0,strain="Example-strain",culture=1,panel=2)
