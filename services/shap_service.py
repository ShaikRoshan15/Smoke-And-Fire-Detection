"""SHAP (GradientExplainer / expected gradients) on the trained network + visualisations."""
import cv2
import numpy as np
import shap
import torch

from config import Config

MAX_SIDE = 720


def fit(rgb, max_side=MAX_SIDE):
    h, w = rgb.shape[:2]
    k = max_side / max(h, w)
    return cv2.resize(rgb, (int(w * k), int(h * k)), interpolation=cv2.INTER_AREA) if k < 1 else rgb


class ShapService:
    def __init__(self, predictor):
        self.p = predictor
        if not Config.SHAP_BACKGROUND_FILE.exists():
            raise RuntimeError("SHAP background file missing. Re-run: python models/train_model.py")
        bg = torch.from_numpy(np.load(Config.SHAP_BACKGROUND_FILE))
        self.explainer = shap.GradientExplainer(predictor.model, bg)

    def _values(self, x, class_idx, nsamples):
        sv = self.explainer.shap_values(x, nsamples=nsamples, rseed=0)
        if isinstance(sv, list):                         # older shap: list[class] of (1,3,H,W)
            arr = sv[class_idx][0]
        else:                                            # newer shap: (1,3,H,W,classes)
            arr = np.asarray(sv)[0][..., class_idx]
        return arr.sum(0)                                # (H,W) signed attribution

    def explain(self, pil, rgb, analysis, nsamples=None):
        """Returns images (RGB uint8) + a human-readable explanation derived from the SHAP values."""
        class_idx = analysis["top_idx"]
        x = self.p.tensor(pil)
        sv = self._values(x, class_idx, nsamples or Config.SHAP_NSAMPLES)
        sv = cv2.GaussianBlur(sv.astype(np.float32), (0, 0), 3)
        base = fit(rgb)
        h, w = base.shape[:2]
        sv_full = cv2.resize(sv, (w, h), interpolation=cv2.INTER_CUBIC)
        norm = sv_full / (np.abs(sv_full).max() + 1e-12)

        pos, neg = np.clip(norm, 0, 1), np.clip(-norm, 0, 1)
        heat = np.stack([255 * (1 - neg), 255 * (1 - np.maximum(pos, neg)), 255 * (1 - pos)], -1).astype(np.uint8)
        alpha = np.clip(np.abs(norm) * 1.4, 0, 0.75)[..., None]
        overlay = (base * (1 - alpha) + heat * alpha).astype(np.uint8)

        detection = self._detection_view(base, analysis)
        return {"heatmap": heat, "overlay": overlay, "detection": detection, "base": base,
                "text": self._explain(base, norm, sv, analysis)}

    def _detection_view(self, base, a):
        out = base.copy()
        h, w = base.shape[:2]
        for key, colour, show in (("smoke_mask", (150, 150, 160), a["smoke_idx"] > 0),
                                  ("fire_mask", (255, 120, 0), a["fire_idx"] > 0)):
            if not show:
                continue
            m = cv2.resize(a[key], (w, h), interpolation=cv2.INTER_NEAREST)
            tint = np.zeros_like(out); tint[:] = colour
            out = np.where(m[..., None] > 0, (out * 0.55 + tint * 0.45).astype(np.uint8), out)
            cnts, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            cv2.drawContours(out, [c for c in cnts if cv2.contourArea(c) > 0.0005 * h * w], -1, colour, 2)
        return out

    def _explain(self, base, norm, raw, a):
        h, w = norm.shape
        cls = a["top_class"]
        pos_sum, neg_sum = float(np.clip(raw, 0, None).sum()), float(np.clip(-raw, 0, None).sum())
        share = pos_sum / (pos_sum + neg_sum + 1e-12) * 100
        strong = norm > 0.4
        area = strong.mean() * 100
        lines = [f"The model's top prediction is '{cls}' with {a['confidence'] * 100:.1f}% confidence "
                 f"(fire probability {a['p_fire'] * 100:.0f}%, smoke probability {a['p_smoke'] * 100:.0f}%)."]
        if strong.any():
            ys, xs = np.where(strong)
            v = "upper" if ys.mean() < h / 3 else "lower" if ys.mean() > 2 * h / 3 else "central"
            hz = "left" if xs.mean() < w / 3 else "right" if xs.mean() > 2 * w / 3 else "middle"
            where = "centre" if (v, hz) == ("central", "middle") else f"{v}-{hz}" if v != "central" else hz
            hsv = cv2.cvtColor(base, cv2.COLOR_RGB2HSV)[strong].mean(0)
            hue, sat, val = hsv
            if (hue <= 25 or hue >= 165) and sat > 100 and val > 140:
                look = "bright orange-red, flame-coloured pixels"
            elif sat < 60 and val >= 90:
                look = "grey, low-saturation haze typical of smoke"
            elif val < 80:
                look = "dark regions such as charred ground or dense dark smoke"
            else:
                look = "mixed-colour texture"
            lines.append(f"The strongest supporting evidence (red areas in the heatmap, about {area:.0f}% of the image) "
                         f"sits mainly in the {where} of the picture and consists of {look}.")
        else:
            lines.append("No single region dominated: the decision was spread thinly across the image.")
        lines.append(f"About {share:.0f}% of the total attribution pushes towards this prediction (red); "
                     f"{100 - share:.0f}% pushes against it (blue), for example regions that look like ordinary "
                     f"background such as sky, vegetation or lighting.")
        if a.get("smoke_fallback"):
            lines.append(f"Estimated fire covers about {a['fire_score'] * 100:.1f}% (weighted) of the frame. "
                         f"Smoke intensity is set to Low because fire was detected but smoke was not independently "
                         f"detected; this is a minimum fallback, not a separate smoke confirmation. The image-based "
                         f"smoke-like haze measure is {a['smoke_score'] * 100:.1f}%.")
        elif a["fire_idx"] or a["smoke_idx"]:
            lines.append(f"Estimated levels: fire covers about {a['fire_score'] * 100:.1f}% (weighted) of the frame "
                         f"and smoke-like haze about {a['smoke_score'] * 100:.1f}%. These levels are measured from "
                         f"the image once the model has confirmed fire/smoke; they are estimates, not trained labels.")
        return " ".join(lines)
