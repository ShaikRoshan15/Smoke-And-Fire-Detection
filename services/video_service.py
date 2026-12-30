"""Internal video handling. Nothing here is shown to the user."""
import math
import cv2
import numpy as np


def open_video(path):
    cap = cv2.VideoCapture(str(path))
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    if not cap.isOpened() or n <= 0:
        cap.release()
        raise ValueError("This video could not be read. Please upload a valid video file.")
    return cap, n, float(cap.get(cv2.CAP_PROP_FPS) or 25.0)


def sample_frames(path, count):
    """Evenly spaced frames -> list of (frame_number, seconds, RGB uint8 array)."""
    cap, n, fps = open_video(path)
    out = []
    try:
        for idx in np.unique(np.linspace(0, n - 1, min(count, n)).astype(int)):
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(idx))
            ok, bgr = cap.read()
            if ok and bgr is not None:
                out.append((int(idx), idx / fps, cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)))
    finally:
        cap.release()
    if not out:
        raise ValueError("No frames could be read from this video.")
    return out


def aggregate(frame_results, detect_frac=0.15, smoke_detect_frac=0.05):
    """Aggregate per-frame levels while filtering single-frame false positives.

    Smoke can enter and leave the sampled view quickly, so one corroborated smoke
    frame is enough to mark the clip. Severity is calculated from detected frames
    only; including all the clear frames in the percentile can erase a real event.
    """
    n = len(frame_results)

    def pick(key, fraction):
        vals = [r[key] for r in frame_results]
        need = max(1, math.ceil(fraction * n))
        detected = [v for v in vals if v > 0]
        if len(detected) < need:
            return 0
        sample = detected if key == "smoke_idx" else vals
        return int(round(np.percentile(sample, 90)))
    return pick("fire_idx", detect_frac), pick("smoke_idx", smoke_detect_frac)
