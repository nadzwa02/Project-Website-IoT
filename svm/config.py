"""Konfigurasi terpusat untuk pipeline SVM deteksi api & asap."""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

# Bisa dioverride lewat environment variable SVM_DATASET_DIR jika dataset berada di folder lain
DATASET_DIR = Path(os.environ.get("SVM_DATASET_DIR", r"D:\cadok\jalas\dataset"))
OUTPUT_DIR = BASE_DIR
_MODELS_DIR_MODEL = BASE_DIR / "models" / "fire_svm.joblib"
MODEL_PATH = _MODELS_DIR_MODEL if _MODELS_DIR_MODEL.exists() else (OUTPUT_DIR / "fire_svm.joblib")

IMG_SIZE = (128, 128)

# Sudah dikoreksi sesuai label YOLO: id 0 = smoke, id 1 = fire
ID_TO_NAME = {0: "smoke", 1: "fire"}
CLASSES = ["no_fire", "smoke", "fire"]  # urutan = label 0, 1, 2

