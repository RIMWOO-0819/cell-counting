"""Candidate proposals and source evidence; detections never become counts automatically."""

import math
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy.ndimage import gaussian_filter, maximum_filter
from scipy.signal import find_peaks

from .model import COUNTED, counts, image_path, oriented


def propose_roi(image):
    # shortcut: camera preset only; other image sizes require explicit reviewed corners.
    if image.size != (2252, 4000):
        return None
    g = np.asarray(image.convert("L"))
    crop = g[1400:2900, 450:1900]
    contrast = cv2.subtract(crop, cv2.GaussianBlur(crop, (0, 0), 15))
    mask = (contrast > 15).astype("uint8") * 255
    vertical = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((65, 1), np.uint8))
    horizontal = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((1, 65), np.uint8))

    def groups(values, offset):
        smooth = gaussian_filter(values.astype(float), 2)
        peaks, _ = find_peaks(smooth, distance=7, prominence=max(smooth) * .10)
        runs = []
        for p in peaks:
            if runs and p - runs[-1][-1] < 35:
                runs[-1].append(int(p))
            else:
                runs.append([int(p)])
        return [dict(center=float(np.mean(run)) + offset, lines=run) for run in runs]

    def infer(items, center):
        if len(items) < 3:
            raise ValueError("Not enough grid lines")
        gaps = np.diff([r["center"] for r in items]); usable = gaps[(gaps > 75) & (gaps < 150)]
        if not len(usable):
            raise ValueError("Grid pitch unresolved")
        pitch = float(np.median(usable))
        base = max(items, key=lambda r: (r["lines"][-1] - r["lines"][0], len(r["lines"])))["center"]
        start = min((base + k * 4 * pitch for k in range(-5, 6)), key=lambda v: abs(v + 2 * pitch - center))
        return start, start + 4 * pitch, pitch

    def fit(value, low, high, vertical_axis, separation):
        samples = []
        for along in np.linspace(low + 20, high - 20, 15):
            scored = []
            for pos in range(round(value) - 18, round(value) + 19):
                vals = []
                for offset in [-separation, 0, separation]:
                    a, b = round(pos + offset) - 1, round(pos + offset) + 2
                    part = g[max(0, int(along)-10):int(along)+11, max(0, a):b] if vertical_axis else g[max(0, a):b, max(0, int(along)-10):int(along)+11]
                    if part.size:
                        vals.append(float(part.mean()))
                if len(vals) == 3:
                    scored.append((float(np.mean(vals)), pos))
            if not scored:
                raise ValueError("Grid outside source")
            samples.append((along, max(scored)[1]))
        tt, pp = np.asarray(samples).T; coef = np.polyfit(tt, pp, 1)
        err = abs(pp - np.polyval(coef, tt)); good = err < max(3, np.median(err) * 2.5)
        return np.polyfit(tt[good], pp[good], 1) if sum(good) >= 5 else coef

    def cross(v, h):
        x = (v[0] * h[1] + v[1]) / (1-v[0]*h[0]); y = h[0] * x + h[1]
        return [round(float(x), 1), round(float(y), 1)]

    try:
        xs = groups(vertical[400:950].sum(axis=0), 450)
        ys = groups(horizontal[:, 350:1050].sum(axis=1), 1400)
        _, labels, stats, _ = cv2.connectedComponentsWithStats((g > 80).astype("uint8"), 8)
        label = int(labels[2200, 1200])
        if not label:
            label = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        center_y = stats[label, cv2.CC_STAT_TOP] + stats[label, cv2.CC_STAT_HEIGHT] / 2
        x0, x1, px = infer(xs, 1126); y0, y1, py = infer(ys, center_y)
        left, right = fit(x0, y0, y1, True, px*.10), fit(x1, y0, y1, True, px*.10)
        top, bottom = fit(y0, x0, x1, False, py*.10), fit(y1, x0, x1, False, py*.10)
        roi = [cross(left, top), cross(right, top), cross(right, bottom), cross(left, bottom)]
        from .model import check_roi
        check_roi(roi, *image.size)
        return roi
    except (ValueError, IndexError, FloatingPointError):
        return None


def propose_objects(image, roi):
    box = [max(0, int(min(v[0] for v in roi))-30), max(0, int(min(v[1] for v in roi))-30),
           min(image.width, int(max(v[0] for v in roi))+31), min(image.height, int(max(v[1] for v in roi))+31)]
    g = np.asarray(image.crop(box).convert("L"), dtype=float)
    polygon = np.asarray([[x-box[0], y-box[1]] for x, y in roi], np.float32)
    yy, xx = np.mgrid[-13:14, -13:14]; radius = np.hypot(xx, yy)
    core, ring, outer = radius < 2.5, (radius >= 4) & (radius < 7), (radius >= 9) & (radius < 12)
    points = []
    for mode, sigma, threshold in [("bright", 1.5, 13), ("dark", 2.5, 6)]:
        smooth, surround = gaussian_filter(g, sigma), gaussian_filter(g, 5)
        score = smooth-surround if mode == "bright" else surround-smooth
        a = gaussian_filter(g, sigma, order=(2, 0)); b = gaussian_filter(g, sigma, order=(0, 2)); c = gaussian_filter(g, sigma, order=(1, 1))
        trace, determinant = a+b, a*b-c*c
        maxima = (score == maximum_filter(score, 7)) & (score > threshold) & (determinant/(trace*trace+.001) > .075) & ((trace < 0) if mode == "bright" else (trace > 0))
        for y, x in zip(*np.where(maxima)):
            if x < 14 or y < 14 or x >= g.shape[1]-14 or y >= g.shape[0]-14:
                continue
            if cv2.pointPolygonTest(polygon, (float(x), float(y)), True) < -9:
                continue
            patch = g[y-13:y+14, x-13:x+14]
            center, middle, background = (float(patch[m].mean()) for m in [core, ring, outer])
            if mode == "bright":
                sectors = [g[round(y+6*math.sin(a)), round(x+6*math.cos(a))] for a in np.arange(8)*math.pi/4]
                keep = center > middle+20 and sum(v < center-16 for v in sectors) >= 7
            else:
                sectors = [np.mean([g[round(y+9*math.sin(a+d)), round(x+9*math.cos(a+d))] for d in [-.12, 0, .12]]) for a in np.arange(8)*math.pi/4]
                keep = background > center+12 and center < np.percentile(patch[outer], 20)-8 and sum(v > center+8 for v in sectors) >= 6
            if keep:
                points.append(dict(x=int(x+box[0]), y=int(y+box[1]), mode=mode, score=round(float(score[y, x]), 2)))
    points.sort(key=lambda p: (p["mode"] != "bright", -p["score"]))
    selected = []
    for point in points:
        if not any(math.hypot(point["x"]-q["x"], point["y"]-q["y"]) < 7 for q in selected):
            selected.append(point)
    selected.sort(key=lambda p: (p["y"], p["x"]))
    for i, point in enumerate(selected, 1):
        point.update(id=f"C{i:04}", status="candidate", reason="", visually_reviewed=False)
    return selected


def render(project, project_path, output):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    font = ImageFont.load_default(size=16)
    colors = {"candidate":"#008cff", "clear":"#00ff40", "boundary":"orange", "uncertain":"red", "excluded":"#aaaaaa"}
    for i, record in enumerate(project["images"], 1):
        image = oriented(image_path(project_path, record))
        full = image.copy(); full.thumbnail((900, 1200))
        if record["roi"]:
            ratio = full.width/image.width; polygon = [(x*ratio,y*ratio) for x,y in record["roi"]]
            ImageDraw.Draw(full).line(polygon+[polygon[0]], fill="cyan", width=2)
        full.save(output/f"{i:03}_full.png")
        if not record["roi"]:
            continue
        roi = record["roi"]
        box = [max(0,int(min(x for x,y in roi))-25),max(0,int(min(y for x,y in roi))-25),min(image.width,int(max(x for x,y in roi))+26),min(image.height,int(max(y for x,y in roi))+26)]
        raw = image.crop(box).resize(((box[2]-box[0])*2,(box[3]-box[1])*2), Image.Resampling.NEAREST)
        draw = ImageDraw.Draw(raw); polygon = [((x-box[0])*2,(y-box[1])*2) for x,y in roi]
        draw.line(polygon+[polygon[0]],fill="cyan",width=2)
        raw.save(output/f"{i:03}_unmarked.png")
        canvas = Image.new("RGB", (raw.width,raw.height+62), "white"); canvas.paste(raw,(0,62)); draw = ImageDraw.Draw(canvas)
        identified, uncertain = counts(record)
        draw.text((5,3),f"{record['filename']} | counted {identified}, uncertain {uncertain} | source origin {box[:2]}",fill="black",font=font)
        draw.text((5,25),"blue=candidate; green/orange=counted; red=uncertain. Source display: 2x, no contrast change.",fill="black",font=font)
        for obj in record["objects"]:
            if obj["status"] == "excluded":
                continue
            x,y = (obj["x"]-box[0])*2,(obj["y"]-box[1])*2+62
            color = colors[obj["status"]]
            draw.ellipse((x-2,y-2,x+2,y+2),fill=color)
            draw.text((x+4,y-17),obj["id"],fill=color,font=font,stroke_width=1,stroke_fill="black")
        canvas.save(output/f"{i:03}_counted.png")
        for offset in range(0,len(record["objects"]),24):
            objects = record["objects"][offset:offset+24]
            board = Image.new("RGB",(1080,math.ceil(len(objects)/6)*190+32),"white"); draw=ImageDraw.Draw(board)
            draw.text((5,3),f"{record['filename']} | source-pixel targets at crop centers",fill="black",font=font)
            for j,obj in enumerate(objects):
                x,y=round(obj["x"]),round(obj["y"]); left=j%6*180; top=32+j//6*190
                patch=image.crop((x-23,y-23,x+24,y+24)).resize((141,141),Image.Resampling.NEAREST)
                board.paste(patch,(left+19,top+35)); draw.text((left+3,top+3),f"{obj['id']} ({x},{y})",fill="black",font=font)
                draw.line((left+14,top+105,left+18,top+105),fill="red",width=2)
            board.save(output/f"{i:03}_objects_{offset//24+1:03}.png")
