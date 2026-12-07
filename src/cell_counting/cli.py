"""The single supported command-line entry point."""

import argparse
import json
from pathlib import Path
import sys

from . import __version__
from .export import export_project
from .imaging import render
from .model import load, require_valid, save, validate
from .project import apply_review, import_legacy, prepare, propose, review_template


def main(argv=None):
    parser=argparse.ArgumentParser(description="Morphology-reviewed cell counting; candidates never count automatically.")
    parser.add_argument("--version",action="version",version=__version__)
    commands=parser.add_subparsers(dest="command",required=True)
    create=commands.add_parser("prepare",help="Create candidates and a review template from an image folder")
    create.add_argument("images",type=Path);create.add_argument("project",type=Path)
    create.add_argument("--dilution",type=float,required=True,help="Sampling dilution factor; recorded separately from raw counts")
    create.add_argument("--roi-json",type=Path,help="Filename -> four EXIF-oriented ROI corners; otherwise use camera proposal when available")
    candidates=commands.add_parser("propose",help="Append new candidates within each ROI, preserving existing IDs and decisions")
    candidates.add_argument("project",type=Path)
    template=commands.add_parser("review-template",help="Create a fresh, state-bound JSON review template")
    template.add_argument("project",type=Path);template.add_argument("output",type=Path)
    review=commands.add_parser("apply-review",help="Apply explicit decisions, manual additions and review confirmations atomically")
    review.add_argument("project",type=Path);review.add_argument("review",type=Path)
    previews=commands.add_parser("render",help="Generate source context, unmarked ROI, numbered ROI and object source crops")
    previews.add_argument("project",type=Path);previews.add_argument("--output",type=Path,required=True)
    check=commands.add_parser("validate",help="Verify sources, schema and optionally all final review requirements")
    check.add_argument("project",type=Path);check.add_argument("--final",action="store_true")
    export=commands.add_parser("export",help="Export a fully reviewed project to a new result directory")
    export.add_argument("project",type=Path);export.add_argument("--output",type=Path,required=True)
    legacy=commands.add_parser("import-legacy",help="Import prior per-image annotations, preserving IDs and source hashes")
    legacy.add_argument("annotations",type=Path);legacy.add_argument("project",type=Path);legacy.add_argument("--images",type=Path,required=True)
    legacy.add_argument("--dilution",type=float,help="Required when the prior file does not record dilution")
    legacy.add_argument("--accept-reviewed",action="store_true",help="Explicitly preserve prior completed visual review; requires prior completion records")
    args=parser.parse_args(argv)
    try:
        if args.command=="prepare":
            project=prepare(args.images,args.project,args.dilution,args.roi_json)
            template_path=args.project.with_name(args.project.stem+".review.json")
            if not template_path.exists():save(template_path,review_template(project))
            print(json.dumps({"project":str(args.project),"review_template":str(template_path),"images":len(project["images"]),"state":"draft; visual review required"},ensure_ascii=False))
        elif args.command=="import-legacy":
            project=import_legacy(args.annotations,args.images,args.project,args.accept_reviewed,args.dilution)
            print(json.dumps({"project":str(args.project),"images":len(project["images"]),"prior_review_preserved":args.accept_reviewed},ensure_ascii=False))
        else:
            project=load(args.project)
            if args.command=="validate":
                result=validate(project,args.project,args.final);print(json.dumps(result,ensure_ascii=False,indent=2));return 0 if result["valid"] else 2
            if args.command=="propose":
                propose(project,args.project)
            elif args.command=="review-template":
                require_valid(project,args.project)
                if args.output.exists():raise ValueError("Review file already exists; choose a new filename")
                save(args.output,review_template(project))
            elif args.command=="apply-review":
                apply_review(project,args.project,load(args.review))
            elif args.command=="render":
                require_valid(project,args.project)
                from .model import image_path
                if any(args.output.resolve()==image_path(args.project,r).parent for r in project["images"]):
                    raise ValueError("Use a separate review directory; never write previews into the original image folder")
                render(project,args.project,args.output)
            elif args.command=="export":
                result=export_project(project,args.project,args.output)
                print(json.dumps({"output":str(args.output),"images":result["images"],"identified":result["identified"],"uncertain":result["uncertain"]},ensure_ascii=False))
        return 0
    except (ValueError,KeyError,TypeError,OSError) as error:
        print(f"cell-counting: {error}",file=sys.stderr)
        return 2
