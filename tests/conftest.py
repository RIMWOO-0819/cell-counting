from pathlib import Path
import os

import pytest
from PIL import Image

from cell_counting.model import CRITERIA, STAGES, digest, state_hash


@pytest.fixture
def reviewed(tmp_path):
    images=tmp_path/"images";images.mkdir();path=tmp_path/"project.json"
    records=[]
    for culture in (1,2,3):
        for panel in (1,2):
            name=f"24h Test-{culture}-{panel}.png";source=images/name
            Image.new("RGB",(100,100),(120,120,120)).save(source)
            objects=[dict(id=f"M{i}",x=20+i*10,y=30,status="clear",reason="Independent synthetic body.",visually_reviewed=True) for i in range(culture+panel)]
            record=dict(filename=name,image_path=os.path.relpath(source,tmp_path),source_sha256=digest(source),width=100,height=100,time_h=24,strain="Test",culture=culture,panel=panel,dilution_factor=100,roi=[[10,10],[90,10],[90,90],[10,90]],objects=objects,review={s:True for s in STAGES})
            record["reviewed_state_sha256"]=state_hash(record);records.append(record)
    return dict(schema_version=1,criteria_version=CRITERIA["version"],images=records,history=[]),path
