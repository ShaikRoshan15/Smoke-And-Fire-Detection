"""Central configuration. Override with environment variables if needed."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "change-this-secret-before-deploying")
    SQLALCHEMY_DATABASE_URI = "sqlite:///" + (BASE_DIR / "instance" / "wildfire.db").as_posix()
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    MAX_CONTENT_LENGTH = 500 * 1024 * 1024  # 500 MB

    # Dataset location: change with the DATASET_DIR environment variable, no code edits needed.
    DATASET_DIR = Path(os.getenv("DATASET_DIR", BASE_DIR / "dataset"))

    MODEL_DIR = BASE_DIR / "models"
    MODEL_FILE = MODEL_DIR / "trained_model.pth"
    CLASS_MAP_FILE = MODEL_DIR / "class_mapping.json"
    PREPROC_FILE = MODEL_DIR / "preprocessing_config.json"
    SHAP_BACKGROUND_FILE = MODEL_DIR / "shap_background.npy"
    EVAL_DIR = MODEL_DIR / "evaluation"

    TEMP_DIR = BASE_DIR / "uploads" / "temporary"
    REPORT_DIR = BASE_DIR / "reports"
    RESULT_DIR = BASE_DIR / "static" / "results"

    IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp", "bmp", "tif", "tiff", "gif", "ppm", "pgm", "jfif"}
    VIDEO_EXTENSIONS = {"mp4", "avi", "mov", "mkv", "webm", "m4v", "wmv", "flv", "mpeg", "mpg", "3gp"}

    # Video analysis
    VIDEO_FRAMES = 16          # frames sampled evenly across the video
    VIDEO_SHAP_FRAMES = 3      # representative frames that receive SHAP explanations
    SHAP_NSAMPLES = 48

    # A class counts as "detected" when its predicted probability reaches this value.
    DETECT_THRESHOLD = 0.40
    # The training labels are mutually exclusive. In a strong fire prediction, allow
    # a lower smoke probability only when the independent image haze signal agrees.
    MIXED_FIRE_SMOKE_PROB_THRESHOLD = 0.20
    MIXED_FIRE_SMOKE_VISUAL_THRESHOLD = 0.035

    # Severity estimation (see README "How severity is estimated"). Upper bounds for
    # Low / Moderate / High; anything above the last bound is Critical / Dense.
    FIRE_AREA_BOUNDS = (0.02, 0.07, 0.18)
    SMOKE_AREA_BOUNDS = (0.08, 0.25, 0.50)
