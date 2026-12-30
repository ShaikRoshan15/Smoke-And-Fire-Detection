"""Ties prediction, video sampling and SHAP together and saves the visual assets."""
import shutil
import cv2
import numpy as np
from PIL import Image, ImageOps

from config import Config
from services.prediction_service import FIRE_LEVELS, SMOKE_LEVELS, RISK_LEVELS
from services.video_service import aggregate, sample_frames


def open_image(path):
    """Validates by actually decoding the file (extension alone is not trusted)."""
    with Image.open(path) as im:
        im.verify()
    img = ImageOps.exif_transpose(Image.open(path))
    if getattr(img, "n_frames", 1) > 1:
        img.seek(0)
    return img.convert("RGB")


def _summary(kind, f, s, r, conf, n=None):
    what = "image" if kind == "Image" else f"video ({n} frames analysed)"
    if f == 0 and s == 0:
        return f"No fire or smoke was detected in this {what}. Overall wildfire risk: {RISK_LEVELS[r]}."
    parts = []
    parts.append(f"fire severity {FIRE_LEVELS[f]}" if f else "no fire")
    parts.append(f"smoke intensity {SMOKE_LEVELS[s]}" if s else "no smoke")
    return (f"This {what} shows {' and '.join(parts)}. Overall wildfire risk is {RISK_LEVELS[r]} "
            f"with {conf:.1f}% model confidence.")


def analyze_image(predictor, shap_svc, path):
    pil = open_image(path)
    rgb = np.asarray(pil)
    a = predictor.analyse(pil)
    ex = shap_svc.explain(pil, rgb, a)
    f, s, r = a["fire_idx"], a["smoke_idx"], a["risk_idx"]
    conf = a["confidence"] * 100
    item = {"caption": "Uploaded image", "fire": FIRE_LEVELS[f], "smoke": SMOKE_LEVELS[s],
            "images": {"original": ex["base"], "detection": ex["detection"],
                       "heatmap": ex["heatmap"], "overlay": ex["overlay"]}, "explanation": ex["text"]}
    return {"fire": FIRE_LEVELS[f], "smoke": SMOKE_LEVELS[s], "risk": RISK_LEVELS[r], "confidence": conf,
            "summary": _summary("Image", f, s, r, conf), "explanation": ex["text"], "frames": None,
            "items": [item], "stats": {"p_fire": a["p_fire"], "p_smoke": a["p_smoke"], "probs": a["probs"]}}


def analyze_video(predictor, shap_svc, path):
    frames = sample_frames(path, Config.VIDEO_FRAMES)
    results = []
    for idx, sec, rgb in frames:
        a = predictor.analyse(Image.fromarray(rgb))
        a.update(frame=idx, sec=sec, rgb=rgb)
        results.append(a)
    f, s = aggregate(results)
    from services.prediction_service import overall_risk_index
    r = overall_risk_index(f, s)
    conf = float(np.mean([a["confidence"] for a in results])) * 100
    n = len(results)
    n_fire = sum(a["fire_idx"] > 0 for a in results)
    n_smoke = sum(a["smoke_idx"] > 0 for a in results)

    ranked = sorted(results, key=lambda a: (a["risk_idx"], a["p_fire"] + a["p_smoke"]), reverse=True)
    selected = ranked[:Config.VIDEO_SHAP_FRAMES]
    # Keep the strongest smoke-positive frame visible when clip-level smoke is
    # reported, even if its fire/risk score would otherwise rank it out.
    if s and not any(a["smoke_idx"] > 0 for a in selected):
        smoke_frame = max(results, key=lambda a: (a["smoke_idx"], a["p_smoke"]))
        selected[-1] = smoke_frame
    chosen = sorted({a["frame"]: a for a in selected}.values(), key=lambda a: a["frame"])
    items, texts = [], []
    for a in chosen:
        pil = Image.fromarray(a["rgb"])
        ex = shap_svc.explain(pil, a["rgb"], a)
        items.append({"caption": f"Frame at {a['sec']:.1f}s", "fire": FIRE_LEVELS[a["fire_idx"]],
                      "smoke": SMOKE_LEVELS[a["smoke_idx"]], "explanation": ex["text"],
                      "images": {"original": ex["base"], "detection": ex["detection"],
                                 "heatmap": ex["heatmap"], "overlay": ex["overlay"]}})
        texts.append(f"{items[-1]['caption']}: {ex['text']}")
    summary = _summary("Video", f, s, r, conf, n)
    if f or s:
        summary += f" Fire was detected in {n_fire} of {n} frames and smoke in {n_smoke} of {n}."
    return {"fire": FIRE_LEVELS[f], "smoke": SMOKE_LEVELS[s], "risk": RISK_LEVELS[r], "confidence": conf,
            "summary": summary, "explanation": "\n\n".join(texts), "frames": n, "items": items,
            "stats": {"frames_with_fire": n_fire, "frames_with_smoke": n_smoke,
                      "timeline": [{"t": round(a["sec"], 1), "fire": a["fire_idx"], "smoke": a["smoke_idx"]}
                                   for a in results]}}


def save_assets(pid, items):
    """Writes only the visualisation images that the results page / PDF need."""
    folder = Config.RESULT_DIR / str(pid)
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    for i, it in enumerate(items):
        paths = {}
        for name, arr in it["images"].items():
            fn = f"{i}_{name}.jpg"
            cv2.imwrite(str(folder / fn), cv2.cvtColor(arr, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 88])
            paths[name] = f"results/{pid}/{fn}"
        out.append({"caption": it["caption"], "fire": it["fire"], "smoke": it["smoke"],
                    "explanation": it["explanation"], **paths})
    return out


def remove_assets(pid):
    shutil.rmtree(Config.RESULT_DIR / str(pid), ignore_errors=True)
