from copy import deepcopy
import json
import zipfile
import xml.etree.ElementTree as ET

from PIL import Image
import pytest

from cell_counting.chat import export_chat, prepare_photos, seal, validate_chat
from cell_counting.model import STAGES, load, save


def draft(tmp_path):
    source = tmp_path/"any name 한글.png"
    Image.new("RGB", (100, 100), "gray").save(source)
    return prepare_photos([source], tmp_path/"session")


def reviewed_photo(path):
    session = load(path)
    record = session["images"][0]
    record["roi"] = [[10,10],[90,10],[90,90],[10,90]]
    record["objects"] = [dict(id="M0001", x=30, y=40, status="clear", reason="Independent dark body.", visually_reviewed=True),
                         dict(id="M0002", x=60, y=40, status="uncertain", reason="Additional body unresolved.", visually_reviewed=True)]
    record["review"] = dict.fromkeys(STAGES, True)
    save(path, session)
    return session


def test_single_arbitrary_filename_is_draft_without_invented_metadata(tmp_path):
    path = draft(tmp_path)
    session = load(path)
    assert session["images"][0]["filename"] == "any name 한글.png"
    assert not {"time_h", "strain", "culture", "panel", "dilution_factor"} & session["images"][0].keys()
    assert session["human_confirmed"] is False
    with pytest.raises(ValueError, match="region"):
        seal(path)
    with pytest.raises(ValueError):
        export_chat(path, tmp_path/"out")
    assert not (tmp_path/"out").exists()


def test_ai_reviewed_export_has_one_count_and_one_uncertain_and_formula_caches(tmp_path):
    path = draft(tmp_path)
    reviewed_photo(path)
    seal(path)
    result = export_chat(path, tmp_path/"out")
    assert result[0][2:4] == [1,1]
    manifest = load(tmp_path/"out"/"manifest.json")
    assert manifest["human_confirmed"] is False
    assert manifest["totals"] == dict(images=1, identified=1, uncertain=1)
    with zipfile.ZipFile(tmp_path/"out"/"cell_counting_ai.xlsx") as archive:
        sheet = ET.fromstring(archive.read("xl/worksheets/sheet1.xml"))
        ns = {"s":"http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        formulas = sheet.findall(".//s:c[s:f]", ns)
        assert len(formulas) == 2
        assert [int(cell.find("s:v",ns).text) for cell in formulas] == [1,1]
    assert (tmp_path/"out"/"evidence"/"001_counted.png").is_file()
    audit = tmp_path/"out"/"audit.json"
    validate_chat(load(audit), audit, final=True)
    assert "summary.csv" not in manifest["files"]
    with pytest.raises(ValueError, match="new output"):
        export_chat(path, tmp_path/"out")


@pytest.mark.parametrize("mutation", ["candidate", "blank_reason", "false_stage", "boundary", "outside", "duplicate", "not_viewed", "human"])
def test_ai_seal_rejects_unreviewed_and_invalid_objects(tmp_path, mutation):
    path = draft(tmp_path)
    session = reviewed_photo(path)
    record = session["images"][0]
    obj = record["objects"][0]
    if mutation == "candidate": obj["status"] = "candidate"
    elif mutation == "blank_reason": obj["reason"] = " "
    elif mutation == "false_stage": record["review"]["unmarked"] = False
    elif mutation == "boundary": obj["status"] = "boundary"
    elif mutation == "outside": obj["x"] = 2
    elif mutation == "duplicate": record["objects"].append(deepcopy(obj))
    elif mutation == "not_viewed": obj["visually_reviewed"] = False
    elif mutation == "human": session["human_confirmed"] = True
    save(path, session)
    with pytest.raises(ValueError): seal(path)


def test_source_and_post_seal_edits_invalidate_output_and_history_preserves_old_review(tmp_path):
    path = draft(tmp_path)
    reviewed_photo(path)
    seal(path)
    session = load(path)
    session["images"][0]["objects"][0]["x"] += 1
    save(path, session)
    with pytest.raises(ValueError, match="state changed"):
        export_chat(path, tmp_path/"changed")
    seal(path)
    session = load(path)
    assert len(session["history"]) == 2
    assert session["history"][0]["images"][0]["objects"][0]["x"] == 30
    source = path.parent/session["images"][0]["image_path"]
    Image.new("RGB", (100,100), "white").save(source)
    with pytest.raises(ValueError, match="source image"):
        validate_chat(session, path, final=True)


def test_duplicate_original_basenames_get_separate_stable_source_copies(tmp_path):
    originals = []
    for name in ("left", "right"):
        folder = tmp_path/name
        folder.mkdir()
        source = folder/"photo.png"
        Image.new("RGB", (100,100), "gray").save(source)
        originals.append(source)
    path = prepare_photos(originals, tmp_path/"session")
    session = load(path)
    assert [r["filename"] for r in session["images"]] == ["photo.png", "photo.png"]
    assert len({r["image_path"] for r in session["images"]}) == 2
    before = path.read_bytes()
    with pytest.raises(ValueError, match="never overwritten"):
        prepare_photos(originals, path.parent)
    assert path.read_bytes() == before
