"""Loads the trained model, classifies images and estimates fire / smoke severity.

What is *learned*: the CNN (trained on your dataset) gives the probability that an image shows
fire and/or smoke. What is *estimated*: severity / intensity levels. The dataset has no severity
labels, so levels are normally measured from the image itself - the share of the picture covered by
flame-coloured (fire) or hazy low-saturation (smoke) pixels - after the CNN confirms fire or smoke.
When fire is present without an independent smoke detection, smoke receives a minimum Low fallback
level. It is never derived from confidence.
"""
import json
import sys
from bisect import bisect_right

import cv2
import numpy as np
import torch
from PIL import Image
from torchvision import transforms as T

from config import Config
from models.model_def import build_model

FIRE_LEVELS = ["No Fire Detected", "Low", "Moderate", "High", "Critical"]
SMOKE_LEVELS = ["No Smoke Detected", "Low", "Moderate", "High", "Dense"]
RISK_LEVELS = ["Safe", "Low Risk", "Medium Risk", "High Risk", "Critical Risk"]

RECOMMENDATIONS = {
    0: ["No fire or smoke was detected in this input. Continue routine monitoring.",
        "Keep emergency contacts and evacuation routes up to date."],
    1: ["Monitor the area closely and re-check with a new image or video.",
        "Report the observation to local forest or fire authorities if it persists.",
        "Avoid open flames and remove dry vegetation near the location."],
    2: ["Notify the local fire service and area wardens as a precaution.",
        "Prepare to evacuate and avoid the area; keep vehicles fuelled and facing outwards.",
        "Close windows and limit outdoor activity if smoke is drifting your way."],
    3: ["Contact emergency services immediately.",
        "Evacuate people and animals from the affected area and nearby downwind zones.",
        "Do not attempt to fight the fire without training and equipment; wear a mask if smoke is present."],
    4: ["Call emergency services now and begin evacuation immediately.",
        "Follow official evacuation orders and use designated safe routes.",
        "Stay clear of the fire front and downwind smoke; do not return until authorities declare it safe."],
}


class ModelNotTrainedError(RuntimeError):
    pass


def level_index(value, bounds):
    """0 = none, then 1..4 from the three upper bounds."""
    return 1 + bisect_right(bounds, value)


def overall_risk_index(f, s):
    if f == 0 and s == 0:
        return 0
    score = max(f, int(round(0.75 * s)))
    if f > 0 and s > 0 and min(f, s) >= 2:
        score += 1
    return int(min(4, max(1, score)))


def colour_analysis(rgb: np.ndarray):
    """Fire-coloured and smoke-like pixel masks on a downscaled copy of the image."""
    h, w = rgb.shape[:2]
    k = 320 / max(h, w)
    small = cv2.resize(rgb, (max(1, int(w * k)), max(1, int(h * k)))) if k < 1 else rgb
    hsv = cv2.cvtColor(small, cv2.COLOR_RGB2HSV)
    H, S, V = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    fire = (((H <= 25) | (H >= 172)) & (S >= 110) & (V >= 170)).astype(np.uint8)
    fire = cv2.morphologyEx(fire, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    gray = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_RGB2GRAY), (7, 7), 0)
    texture = cv2.convertScaleAbs(cv2.Laplacian(gray, cv2.CV_16S, ksize=3))
    smoke = ((S <= 70) & (V >= 80) & (V <= 235) & (texture < 6)).astype(np.uint8)
    smoke = cv2.morphologyEx(smoke, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    smoke[fire > 0] = 0
    fire_ratio, smoke_ratio = float(fire.mean()), float(smoke.mean())
    fire_int = float(V[fire > 0].mean() / 255) if fire.any() else 0.0
    smoke_op = float(np.clip(1 - (V[smoke > 0].mean() - 80) / 155, 0, 1)) if smoke.any() else 0.0
    return {"fire_mask": fire, "smoke_mask": smoke,
            "fire_score": fire_ratio * (0.7 + 0.3 * fire_int),
            "smoke_score": smoke_ratio * (0.6 + 0.4 * smoke_op),
            "fire_ratio": fire_ratio, "smoke_ratio": smoke_ratio}


class Predictor:
    def __init__(self):
        for f in (Config.MODEL_FILE, Config.CLASS_MAP_FILE, Config.PREPROC_FILE):
            if not f.exists():
                raise ModelNotTrainedError(
                    f"Trained model file missing: {f}\n"
                    "Train the model first:  python models/train_model.py")
        self.cmap = json.loads(Config.CLASS_MAP_FILE.read_text())
        pre = json.loads(Config.PREPROC_FILE.read_text())
        self.size = pre["image_size"]
        self.tf = T.Compose([T.Resize((self.size, self.size)), T.ToTensor(),
                             T.Normalize(pre["mean"], pre["std"])])
        ckpt = torch.load(Config.MODEL_FILE, map_location="cpu")
        self.model = build_model(ckpt["arch"], ckpt["num_classes"], pretrained=False)
        self.model.load_state_dict(ckpt["state_dict"])
        self.model.eval()
        self.classes = self.cmap["classes"]
        roles = self.cmap["roles"]
        self.fire_idx = next((int(i) for i, r in roles.items() if r == "fire"), None)
        self.smoke_idx = next((int(i) for i, r in roles.items() if r == "smoke"), None)

    def tensor(self, pil: Image.Image):
        return self.tf(pil.convert("RGB")).unsqueeze(0)

    @torch.no_grad()
    def probabilities(self, pil: Image.Image):
        return torch.softmax(self.model(self.tensor(pil)), 1)[0].numpy()

    def analyse(self, pil: Image.Image):
        pil = pil.convert("RGB")
        probs = self.probabilities(pil)
        rgb = np.asarray(pil)
        col = colour_analysis(rgb)
        p_fire = float(probs[self.fire_idx]) if self.fire_idx is not None else 0.0
        p_smoke = float(probs[self.smoke_idx]) if self.smoke_idx is not None else 0.0
        thr = Config.DETECT_THRESHOLD
        f = s = 0
        if p_fire >= thr:
            f = level_index(col["fire_score"], Config.FIRE_AREA_BOUNDS)
        # Fire / Smoke / non-fire are mutually exclusive dataset classes, so a
        # softmax can suppress the smoke probability even when a fire image also
        # clearly contains smoke. Permit that overlap only when the smoke class
        # has meaningful probability and the independent haze mask corroborates it.
        mixed_smoke = (p_fire >= thr
                       and p_smoke >= Config.MIXED_FIRE_SMOKE_PROB_THRESHOLD
                       and col["smoke_score"] >= Config.MIXED_FIRE_SMOKE_VISUAL_THRESHOLD)
        if p_smoke >= thr or mixed_smoke:
            s = level_index(col["smoke_score"], Config.SMOKE_AREA_BOUNDS)
        smoke_fallback = f > 0 and s == 0
        if smoke_fallback:
            s = 1
        top = int(np.argmax(probs))
        return {"probs": {c: float(p) for c, p in zip(self.classes, probs)},
                "top_class": self.classes[top], "top_idx": top, "confidence": float(probs[top]),
                "p_fire": p_fire, "p_smoke": p_smoke, "fire_idx": f, "smoke_idx": s,
                "smoke_fallback": smoke_fallback,
                "risk_idx": overall_risk_index(f, s),
                "fire_score": col["fire_score"], "smoke_score": col["smoke_score"],
                "fire_mask": col["fire_mask"], "smoke_mask": col["smoke_mask"]}


def load_predictor_or_exit():
    try:
        return Predictor()
    except ModelNotTrainedError as exc:
        print("\n" + "=" * 70 + f"\n[ERROR] {exc}\n" + "=" * 70 + "\n", file=sys.stderr)
        sys.exit(1)
