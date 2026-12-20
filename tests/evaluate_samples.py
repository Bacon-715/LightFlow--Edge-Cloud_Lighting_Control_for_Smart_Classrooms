"""Run the local V1.1 detector on the five reference images, without sending TCP data."""
import argparse
import csv
import hashlib
import json
import os
import sys
import time
from pathlib import Path
from html import escape

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pc'))
os.environ.setdefault("YOLO_OFFLINE", "true")
import detect

NAMES = ("front", "middle", "back")
COLORS = ("#35e0c4", "#ffcd48", "#6caaff")


def review_card(sample, img):
    width, height = sample["shape_wh"]
    overlay = []
    for n, box in enumerate(sample["boxes"], 1):
        x1, y1, x2, y2 = box["xyxy"]
        color = COLORS[box["zone"]]
        overlay.append(f'<g stroke="{color}" stroke-width="3"><title>{n} · {NAMES[box["zone"]]} · '
                       f'{box["conf"]:.2f}</title><rect fill="none" x="{x1}" y="{y1}" width="{x2-x1}" '
                       f'height="{y2-y1}"/><circle fill="{color}" cx="{(x1+x2)/2}" cy="{(y1+y2)/2}" r="5"/></g>')
    for boundary in (detect.BACK_BOUNDARY, detect.MIDDLE_BOUNDARY):
        y = boundary * height / detect.BASE_HEIGHT
        overlay.append(f'<path d="M0 {y} H{width}" stroke="white" stroke-dasharray="12 8" stroke-width="3"/>')
    return f"""<article id="s{sample['id']}"><h2>样图 {sample['id']} · {sample['status']}</h2>
    <p>目视 {sample['reference']}　模型 {sample['prediction']}　总人数偏差 {sample['total_error']:+d}</p>
    <div><img alt="样图 {sample['id']}" src="{escape(img)}">
    <svg viewBox="0 0 {width} {height}">{''.join(overlay)}</svg></div></article>"""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "runs" / "vision")
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    with Path(__file__).with_name("sample_labels.csv").open(encoding="utf-8-sig") as fh:
        labels = list(csv.DictReader(fh))
    records, cards, rows = [], [], []
    for label in labels:
        path = ROOT / "data" / label["path"]
        payload = path.read_bytes()
        ref = [int(label[k]) for k in NAMES]
        start = time.perf_counter()
        result = detect.predict_image_bytes(payload)
        predicted = list(detect.count_by_zone(result))
        elapsed = round((time.perf_counter() - start) * 1000, 2)
        height, width = result.orig_shape
        boxes = []
        if result.boxes is not None:
            for bounds, conf in zip(result.boxes.xyxy.tolist(), result.boxes.conf.tolist()):
                boxes.append({"xyxy": [round(x, 2) for x in bounds],
                              "zone": detect.zone_index((bounds[1]+bounds[3])/2, height),
                              "conf": round(conf, 4)})
        sample = {"id": label["id"], "path": label["path"], "status": label["status"],
                  "shape_wh": [width, height], "sha256": hashlib.sha256(payload).hexdigest(),
                  "reference": ref, "prediction": predicted, "total_error": sum(predicted)-sum(ref),
                  "decode_predict_count_ms": elapsed, "boxes": boxes}
        records.append(sample)
        cards.append(review_card(sample, Path(os.path.relpath(path, out)).as_posix()))
        rows.append([label["id"], label["status"], *ref, *predicted, sum(ref), sum(predicted),
                     sample["total_error"], elapsed, label["path"]])
        print(*rows[-1])

    main_set = [r for r in records if r["status"] == "目视参考"]
    comparisons = [(a, b) for r in main_set for a, b in zip(r["reference"], r["prediction"])]
    summary = {"device": str(detect._model.predictor.device),
               "weights_sha256": hashlib.sha256(detect.MODEL_PATH.read_bytes()).hexdigest(),
               "included_ids": [r['id'] for r in main_set],
               "total_count_mae": sum(abs(r['total_error']) for r in main_set)/len(main_set),
               "zone_count_mae": sum(abs(a-b) for a, b in comparisons)/len(comparisons),
               "occupancy_matches": sum((a > 0) == (b > 0) for a, b in comparisons),
               "zone_comparisons": len(comparisons)}
    print(json.dumps(summary, ensure_ascii=False))
    (out / "predictions.json").write_text(json.dumps({"summary": summary, "samples": records},
                                                     indent=2, ensure_ascii=False), encoding="utf-8")
    with (out / "comparison.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["样图","标注状态","目视前","目视中","目视后","预测前","预测中","预测后",
                         "目视合计","预测合计","预测减目视","解码至计数毫秒（首张含加载）","文件"])
        writer.writerows(rows)
    report = """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
    <title>智光随行 · 分区核对</title><style>
    body{background:#f2f6f8;color:#123140;font:16px/1.65 system-ui;max-width:940px;margin:30px auto;padding:0 16px}
    nav{position:sticky;top:0;background:white;padding:10px 16px;z-index:1;border-bottom:3px solid #147680}
    a{color:#146573;margin-right:1em}article{background:#fff;padding:16px;margin:24px 0;scroll-margin-top:84px}
    img{width:100%;display:block}div{position:relative}svg{position:absolute;inset:0;width:100%;height:100%}
    body:has(#hide:checked) svg{display:none}h2{margin:0}label{cursor:pointer}</style>
    <h1>智光随行 · 三区人数核对</h1>
    <p>顺序为前、中、后。绿框为前区，黄框为中区，蓝框为后区。虚线表示模型分界，圆点表示检测框中心。
    样图 04 按最近座位暂记，待复核，未纳入四图汇总。手工参考按座位排数划分，两种分区方法可能产生差异。</p>
    <nav>""" + "".join(f'<a href="#s{r["id"]}">{r["id"]}</a>' for r in records) + """
    <label><input id="hide" type="checkbox">隐藏检测框，查看原图</label></nav>"""
    (out / "review.html").write_text(report + "".join(cards) + "</html>", encoding="utf-8")


if __name__ == "__main__":
    main()
