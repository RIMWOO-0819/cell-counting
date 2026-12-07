"""Portable CSV/JSON/XLSX export, using reviewed bodies as the source of truth."""

import csv
import json
from pathlib import Path
import uuid

import xlsxwriter

from .imaging import render
from .model import CRITERIA, counts, digest, now, require_valid, save, summaries


def csv_file(path, rows):
    with Path(path).open("w",encoding="utf-8-sig",newline="") as stream:
        writer=csv.writer(stream)
        # Spreadsheet applications must not execute literal source labels as formulas.
        for row in rows:
            writer.writerow(["'"+v if isinstance(v,str) and v.startswith(("=","+","-","@","\t","\r")) else v for v in row])


def workbook(project, path, summary):
    records=project["images"]
    objects=[(r,o) for r in records for o in r["objects"]]
    with xlsxwriter.Workbook(path,{"strings_to_formulas":False,"strings_to_urls":False,"use_future_functions":True}) as book:
        book.set_properties({"title":"Morphology-reviewed cell counting","comments":f"Criteria {CRITERIA['version']}; raw image counts, dilution recorded separately."})
        normal=book.add_format({"font_name":"Arial","font_size":10,"valign":"vcenter"})
        title=book.add_format({"font_name":"Arial","font_size":14,"bold":True,"bottom":1,"font_color":"#233B50"})
        header=book.add_format({"font_name":"Arial","font_size":10,"bold":True,"bg_color":"#F2F2F2","valign":"vcenter"})
        decimal=book.add_format({"font_name":"Arial","font_size":10,"num_format":"0.0","valign":"vcenter"})
        status=book.add_format({"font_name":"Arial","font_size":10,"bg_color":"#FFF2CC","valign":"vcenter"})
        wrapped=book.add_format({"font_name":"Arial","font_size":10,"text_wrap":True,"valign":"vcenter"})
        sheets={name:book.add_worksheet(name) for name in ["Summary","Counts","Cells","Rules"]}
        for name,sheet in sheets.items():
            sheet.hide_gridlines(2);sheet.set_default_row(14);sheet.set_column("A:A",2);sheet.set_column("B:K",16,normal)
            sheet.set_landscape();sheet.fit_to_pages(1,0);sheet.set_margins(.25,.25,.25,.25)
            sheet.merge_range("B2:I2",f"{name} — morphology-reviewed cell counting",title);sheet.set_row(1,24)
        top,raw,cells,rules=(sheets[n] for n in sheets)
        top.set_column("I:I",22,normal)
        top.write("B5",f"{records[0]['time_h']} h | Criteria {CRITERIA['version']} | raw cells / central 4×4 block")
        top.write("B6","Three separate cultures; two panels per culture. Dilution factors are recorded, not multiplied.")
        top.write_row("B8",["Strain","Culture 1","Culture 2","Culture 3","Mean","Sample SD","Cultures (n)","Unresolved objects"],header)
        raw.write_row("B7",["Strain","Culture","Panel","Identified cells","Unresolved objects","Original filename","Evidence","Dilution factor","Source SHA-256"],header)
        cells.write_row("B7",["Original filename","Strain","Culture","Panel","Object ID","X (px)","Y (px)","Status","Reason"],header)
        raw.set_column("G:G",34,normal);raw.set_column("H:H",25,normal);raw.set_column("J:J",68,normal)
        cells.set_column("B:B",34,normal);cells.set_column("I:I",17,status);cells.set_column("J:J",105,wrapped)
        point_last=max(8,7+len(objects))
        for i,(record,obj) in enumerate(objects,7):
            cells.write_row(i,1,[record["filename"],record["strain"],record["culture"],record["panel"],obj["id"],obj["x"],obj["y"],obj["status"],obj["reason"]])
            if len(obj["reason"])>130:
                cells.set_row(i,28)
        if objects:
            cells.data_validation(7,8,point_last-1,8,{"validate":"list","source":["clear","boundary","uncertain","excluded"]})
            cells.autofilter(6,1,point_last-1,9)
        rows={}
        for i,record in enumerate(records,7):
            row=i+1;identified,uncertain=counts(record)
            raw.write_row(i,1,[record["strain"],record["culture"],record["panel"]])
            formula=f'=COUNTIFS(Cells!$B$8:$B${point_last},G{row},Cells!$I$8:$I${point_last},"clear")+COUNTIFS(Cells!$B$8:$B${point_last},G{row},Cells!$I$8:$I${point_last},"boundary")'
            raw.write_formula(i,4,formula,normal,identified)
            raw.write_formula(i,5,f'=COUNTIFS(Cells!$B$8:$B${point_last},G{row},Cells!$I$8:$I${point_last},"uncertain")',normal,uncertain)
            raw.write_string(i,6,record["filename"])
            raw.write_url(i,7,f"external:evidence/{i-6:03}_counted.png",string="Numbered source crop")
            raw.write_number(i,8,record["dilution_factor"]);raw.write_string(i,9,record["source_sha256"])
            rows.setdefault((record["strain"],record["culture"]),[]).append(row)
        for i,result in enumerate(summary,8):
            row=i+1;top.write_string(i,1,result["strain"])
            for j,culture in enumerate(result["culture_ids"]):
                indices=rows[(result["strain"],culture)]
                top.write_formula(i,j+2,"=AVERAGE("+",".join(f"Counts!E{k}" for k in indices)+")",decimal,result["culture_means"][j])
            top.write_formula(i,5,f"=AVERAGE(C{row}:E{row})",decimal,result["mean"])
            top.write_formula(i,6,f"=STDEV.S(C{row}:E{row})",decimal,result["sd"])
            top.write_formula(i,7,f"=COUNT(C{row}:E{row})",normal,3)
            selected=[r+8 for r,record in enumerate(records) if record["strain"]==result["strain"]]
            top.write_formula(i,8,"=SUM("+",".join(f"Counts!F{k}" for k in selected)+")",normal,sum(counts(r)[1] for r in records if r["strain"]==result["strain"]))
        note_row=10+len(summary)
        top.write(note_row,1,"Independent bodies count once regardless of brightness; unresolved additional bodies are excluded.")
        top.write(note_row+1,1,"Any of four outer sides: actual body overlap included; fully outside excluded. No cells/mL conversion.")
        chart=book.add_chart({"type":"column"})
        for j,color in enumerate(["#233B50","#336B87","#92AFBF"]):
            chart.add_series({"name":["Summary",7,j+2],"categories":["Summary",8,1,7+len(summary),1],"values":["Summary",8,j+2,7+len(summary),j+2],"fill":{"color":color},"border":{"none":True}})
        chart.set_title({"name":"Raw counts by separate culture"});chart.set_y_axis({"name":"Cells / 4×4 block (two-panel mean)","min":0});chart.set_legend({"position":"top"});chart.set_style(10)
        top.insert_chart(note_row+4,1,chart,{"x_scale":1.35,"y_scale":1.1})
        rules.set_column("B:B",27,normal);rules.set_column("C:I",17,normal)
        for i,(key,value) in enumerate(CRITERIA.items(),6):
            rules.write_string(i,1,key)
            rules.merge_range(i,2,i,8,json.dumps(value,ensure_ascii=False) if not isinstance(value,str) else value,wrapped)
            rules.set_row(i,30)
        raw.freeze_panes(7,2);cells.freeze_panes(7,2);raw.repeat_rows(0,6);cells.repeat_rows(0,6)


def export_project(project, project_path, output):
    validation=require_valid(project,project_path,final=True)
    output=Path(output).resolve()
    if output.exists():
        raise ValueError("Export directory already exists; choose a new directory to preserve prior results")
    output.parent.mkdir(parents=True,exist_ok=True)
    partial=output.parent/f".{output.name}.partial-{uuid.uuid4().hex}"
    partial.mkdir()
    # Failed exports remain explicitly partial; never replace an earlier successful result.
    project=dict(project,images=sorted(project["images"],key=lambda r:(r["strain"],r["culture"],r["panel"])))
    summary=summaries(project)
    count_rows=[["filename","time_h","strain","culture","panel","count","uncertain","dilution_factor"]]
    object_rows=[["filename","object_id","x","y","status","reason","edge_contact_confirmed"]]
    for record in project["images"]:
        count_rows.append([record["filename"],record["time_h"],record["strain"],record["culture"],record["panel"],*counts(record),record["dilution_factor"]])
        object_rows.extend([[record["filename"],o["id"],o["x"],o["y"],o["status"],o["reason"],o.get("edge_contact_confirmed",False)] for o in record["objects"]])
    csv_file(partial/"counts.csv",count_rows);csv_file(partial/"cells.csv",object_rows)
    csv_file(partial/"summary.csv",[["strain","culture_1","culture_2","culture_3","mean","sample_sd","n"]]+[[s["strain"],*s["culture_means"],s["mean"],s["sd"],s["n"]] for s in summary])
    save(partial/"audit.json",project);save(partial/"criteria.json",CRITERIA)
    render(project,project_path,partial/"evidence")
    workbook(project,partial/"cell_counting.xlsx",summary)
    report=dict(created_at=now(),criteria_version=CRITERIA["version"],images=len(project["images"]),identified=sum(counts(r)[0] for r in project["images"]),uncertain=sum(counts(r)[1] for r in project["images"]),summary=summary,validation=validation,files={p.name:digest(p) for p in partial.iterdir() if p.is_file()})
    save(partial/"manifest.json",report)
    partial.rename(output)
    return report
