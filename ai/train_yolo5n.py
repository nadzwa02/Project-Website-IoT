"""
train_yolov5_pretrained.py

JALAS - YOLOv5s Pretrained Training
Deteksi objek:
    0 = fire
    1 = smoke

Dataset:
    dataset_preprocessed/
        train/images
        train/labels
        val/images
        val/labels
        test/images
        test/labels

Laporan preprocessing:
    preprocessing_report.csv
    negative_addition_report.csv

Framework : YOLOv5
Model     : YOLOv5s pretrained
GPU       : NVIDIA RTX 3050 6GB
"""

# ============================================================
# 1. IMPORT LIBRARY
# ============================================================

import csv
import json
from pathlib import Path
import random
import subprocess
import sys

import numpy as np
import torch
import yaml


# ============================================================
# 2. KONFIGURASI
# ============================================================

BASE_DIR = Path(__file__).resolve().parent
DATASET_DIR = BASE_DIR / "dataset_preprocessed"
OUTPUT_DIR = BASE_DIR / "hasil_yolov5"
DATA_YAML = BASE_DIR / "data.yaml"
YOLOV5_DIR = BASE_DIR / "yolov5"

# LAPORAN PREPROCESSING
PREPROCESSING_REPORT = DATASET_DIR / "preprocessing_report.csv"
NEGATIVE_REPORT = DATASET_DIR / "negative_addition_report.csv"

# MODEL PRETRAINED
MODEL_NAME = "yolov5n.pt"

# CLASS
CLASS_NAMES = ["fire", "smoke"]

# TRAINING PARAMETERS
EPOCHS = 100
IMAGE_SIZE = 640
BATCH_SIZE = 8
WORKERS = 2

# EARLY STOPPING & LEARNING RATE
PATIENCE = 20
LEARNING_RATE = 0.01

# REPRODUCIBILITY & HARDWARE
SEED = 42
DEVICE = "0" if torch.cuda.is_available() else "cpu"

# IMAGE EXTENSIONS & OUTPUT
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
RUN_NAME = "yolov5s_fire_smoke"


# ============================================================
# 3. SEED
# ============================================================

def set_seed():
    random.seed(SEED)
    np.random.seed(SEED)
    torch.manual_seed(SEED)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(SEED)


# ============================================================
# 4. CEK HARDWARE
# ============================================================

def show_hardware():
    print("\n========== HARDWARE ==========")
    print("PyTorch :", torch.__version__)
    print("CUDA    :", torch.cuda.is_available())

    if torch.cuda.is_available():
        gpu_name = torch.cuda.get_device_name(0)
        gpu_ram = round(torch.cuda.get_device_properties(0).total_memory / (1024 ** 3), 2)
        print("GPU     :", gpu_name)
        print("GPU RAM :", gpu_ram, "GB")
    else:
        print("GPU tidak tersedia. Training akan menggunakan CPU.")


# ============================================================
# 5. CEK YOLOV5
# ============================================================

def validate_yolov5():
    print("\n========== VALIDASI YOLOv5 ==========")
    if not YOLOV5_DIR.exists():
        raise FileNotFoundError(
            f"Folder YOLOv5 tidak ditemukan:\n{YOLOV5_DIR}\n\n"
            f"Silakan clone YOLOv5 terlebih dahulu."
        )

    train_script = YOLOV5_DIR / "train.py"
    val_script = YOLOV5_DIR / "val.py"

    if not train_script.is_file():
        raise FileNotFoundError(f"train.py tidak ditemukan:\n{train_script}")

    if not val_script.is_file():
        raise FileNotFoundError(f"val.py tidak ditemukan:\n{val_script}")

    print("YOLOv5 folder :", YOLOV5_DIR)
    print("train.py      : OK")
    print("val.py        : OK")


# ============================================================
# 6. CEK MODEL PRETRAINED
# ============================================================

def validate_pretrained_model():
    print("\n========== MODEL PRETRAINED ==========")
    model_path = YOLOV5_DIR / MODEL_NAME

    if model_path.is_file():
        print("Model ditemukan:", model_path)
    else:
        print(f"{MODEL_NAME} belum ditemukan.")
        print("YOLOv5 akan mencoba mengunduh pretrained weight secara otomatis.")

    return model_path


# ============================================================
# 7. VALIDASI DATASET
# ============================================================

def validate_dataset():
    print("\n========== VALIDASI DATASET ==========")
    if not DATASET_DIR.exists():
        raise FileNotFoundError(f"Dataset tidak ditemukan:\n{DATASET_DIR}")

    total_images = 0
    total_labels = 0
    total_empty_labels = 0
    class_counts = {0: 0, 1: 0}

    for split in ["train", "val", "test"]:
        image_dir = DATASET_DIR / split / "images"
        label_dir = DATASET_DIR / split / "labels"

        if not image_dir.is_dir():
            raise FileNotFoundError(f"Folder images tidak ditemukan:\n{image_dir}")

        if not label_dir.is_dir():
            raise FileNotFoundError(f"Folder labels tidak ditemukan:\n{label_dir}")

        images = sorted(
            p for p in image_dir.iterdir()
            if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS
        )
        labels = list(label_dir.glob("*.txt"))

        print(f"\n--- {split.upper()} ---")
        print("Images:", len(images))
        print("Labels:", len(labels))

        if not images:
            raise ValueError(f"Tidak ada gambar pada:\n{image_dir}")

        missing_labels = []
        empty_labels = 0

        for image in images:
            label_path = label_dir / f"{image.stem}.txt"

            if not label_path.is_file():
                missing_labels.append(image.name)
                continue

            try:
                content = label_path.read_text(encoding="utf-8").strip()

                # EMPTY LABEL = NEGATIVE SAMPLE
                if not content:
                    empty_labels += 1
                    continue

                # HITUNG CLASS
                for line in content.splitlines():
                    parts = line.split()
                    if len(parts) != 5:
                        continue

                    try:
                        class_id = int(parts[0])
                        if class_id in class_counts:
                            class_counts[class_id] += 1
                    except ValueError:
                        continue

            except Exception as e:
                print(f"Warning membaca {label_path}: {e}")

        if missing_labels:
            print(f"WARNING: {len(missing_labels)} gambar tanpa label.")
            print("Contoh:", missing_labels[:5])

        print("Empty labels:", empty_labels)

        total_images += len(images)
        total_labels += len(labels)
        total_empty_labels += empty_labels

    print("\n========================================")
    print("TOTAL DATASET")
    print("========================================")
    print("Total images      :", total_images)
    print("Total label files :", total_labels)
    print("Negative samples  :", total_empty_labels)
    print()
    print("Object fire       :", class_counts[0])
    print("Object smoke      :", class_counts[1])
    print("========================================")


# ============================================================
# 8. CEK CSV PREPROCESSING
# ============================================================

def inspect_csv_reports():
    print("\n========== LAPORAN PREPROCESSING ==========")

    # preprocessing_report.csv
    if PREPROCESSING_REPORT.is_file():
        print("\n[OK] preprocessing_report.csv")
        try:
            with open(PREPROCESSING_REPORT, "r", encoding="utf-8-sig") as file:
                reader = csv.DictReader(file)
                rows = list(reader)

            print("Jumlah baris:", len(rows))
            status_counts = {}

            for row in rows:
                status = row.get("status", "UNKNOWN")
                status_counts[status] = status_counts.get(status, 0) + 1

            print("Status:")
            for status, count in status_counts.items():
                print(f"  {status}: {count}")

        except Exception as e:
            print(f"WARNING membaca preprocessing_report.csv: {e}")
    else:
        print("[WARNING] preprocessing_report.csv tidak ditemukan.")

    # negative_addition_report.csv
    if NEGATIVE_REPORT.is_file():
        print("\n[OK] negative_addition_report.csv")
        try:
            with open(NEGATIVE_REPORT, "r", encoding="utf-8-sig") as file:
                reader = csv.DictReader(file)
                rows = list(reader)

            print("Jumlah baris:", len(rows))
            if rows:
                print("Kolom:", list(rows[0].keys()))
                print("\nContoh data:")
                for row in rows[:5]:
                    print(row)

        except Exception as e:
            print(f"WARNING membaca negative_addition_report.csv: {e}")
    else:
        print("[WARNING] negative_addition_report.csv tidak ditemukan.")


# ============================================================
# 9. BUAT DATA.YAML
# ============================================================

def create_data_yaml():
    print("\n========== MEMBUAT DATA.YAML ==========")

    data_config = {
        "path": DATASET_DIR.resolve().as_posix(),
        "train": "train/images",
        "val": "val/images",
        "test": "test/images",
        "nc": len(CLASS_NAMES),
        "names": CLASS_NAMES,
    }

    with open(DATA_YAML, "w", encoding="utf-8") as file:
        yaml.safe_dump(
            data_config,
            file,
            sort_keys=False,
            allow_unicode=True
        )

    print(DATA_YAML.read_text(encoding="utf-8"))


# ============================================================
# 10. TRAINING YOLOv5
# ============================================================

def train_model():
    print("\n========== TRAINING YOLOv5s ==========")
    print("Model        :", MODEL_NAME)
    print("Dataset      :", DATA_YAML)
    print("Epochs       :", EPOCHS)
    print("Image size   :", IMAGE_SIZE)
    print("Batch size   :", BATCH_SIZE)
    print("Workers      :", WORKERS)
    print("Device       :", DEVICE)
    print("Patience     :", PATIENCE)
    print("Learning rate:", LEARNING_RATE)

    train_script = YOLOV5_DIR / "train.py"
    hyp_yaml = YOLOV5_DIR / "data" / "hyps" / "hyp.scratch-low.yaml"

    command = [
        sys.executable,
        str(train_script),
        "--data", str(DATA_YAML),
        "--weights", MODEL_NAME,
        "--img", str(IMAGE_SIZE),
        "--batch-size", str(BATCH_SIZE),
        "--epochs", str(EPOCHS),
        "--device", DEVICE,
        "--workers", str(WORKERS),
        "--patience", str(PATIENCE),
        "--hyp", str(hyp_yaml),
        "--project", str(OUTPUT_DIR),
        "--name", RUN_NAME,
        "--exist-ok",
        "--cache",
    ]

    print("\nCommand training:")
    print(" ".join(f'"{x}"' if " " in str(x) else str(x) for x in command))
    print("\nTraining dimulai...\n")

    result = subprocess.run(command, cwd=YOLOV5_DIR)

    if result.returncode != 0:
        raise RuntimeError("Training YOLOv5 gagal.")

    save_dir = OUTPUT_DIR / RUN_NAME

    print("\n========== TRAINING SELESAI ==========")
    print("Output:", save_dir)
    print("Best  :", save_dir / "weights" / "best.pt")
    print("Last  :", save_dir / "weights" / "last.pt")

    return save_dir


# ============================================================
# 11. EVALUASI TEST
# ============================================================

def evaluate_model(save_dir):
    print("\n========== EVALUASI TEST ==========")
    best_model = save_dir / "weights" / "best.pt"

    if not best_model.is_file():
        raise FileNotFoundError(f"best.pt tidak ditemukan:\n{best_model}")

    val_script = YOLOV5_DIR / "val.py"
    evaluation_dir = OUTPUT_DIR / "evaluation_test"

    command = [
        sys.executable,
        str(val_script),
        "--weights", str(best_model),
        "--data", str(DATA_YAML),
        "--task", "test",
        "--img", str(IMAGE_SIZE),
        "--batch-size", str(BATCH_SIZE),
        "--device", DEVICE,
        "--conf-thres", "0.001",
        "--iou-thres", "0.6",
        "--save-json",
        "--project", str(OUTPUT_DIR),
        "--name", "evaluation_test",
        "--exist-ok",
    ]

    print("\nMenjalankan evaluasi...")
    result = subprocess.run(command, cwd=YOLOV5_DIR)

    if result.returncode != 0:
        raise RuntimeError("Evaluasi YOLOv5 gagal.")

    print("\n========== EVALUASI SELESAI ==========")
    print("Folder evaluasi:", evaluation_dir)


# ============================================================
# 12. BUAT RINGKASAN KONFIGURASI
# ============================================================

def save_training_config():
    config = {
        "model": MODEL_NAME,
        "classes": CLASS_NAMES,
        "dataset": str(DATASET_DIR),
        "data_yaml": str(DATA_YAML),
        "epochs": EPOCHS,
        "image_size": IMAGE_SIZE,
        "batch_size": BATCH_SIZE,
        "workers": WORKERS,
        "patience": PATIENCE,
        "learning_rate": LEARNING_RATE,
        "device": DEVICE,
        "seed": SEED,
        "preprocessing_report": str(PREPROCESSING_REPORT),
        "negative_addition_report": str(NEGATIVE_REPORT),
    }

    config_path = OUTPUT_DIR / "training_config.json"
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    with open(config_path, "w", encoding="utf-8") as file:
        json.dump(config, file, indent=4, ensure_ascii=False)

    print("\nKonfigurasi disimpan:")
    print(config_path)


# ============================================================
# 13. MAIN
# ============================================================

def main():
    print("=" * 70)
    print("        JALAS - YOLOv5s PRETRAINED")
    print("        FIRE + SMOKE DETECTION")
    print("=" * 70)

    show_hardware()
    set_seed()
    validate_yolov5()
    validate_pretrained_model()
    validate_dataset()
    inspect_csv_reports()
    create_data_yaml()
    save_training_config()

    save_dir = train_model()
    evaluate_model(save_dir)

    print("\n" + "=" * 70)
    print("        SELURUH PROSES SELESAI")
    print("=" * 70)

    print("\nBest model:")
    print(save_dir / "weights" / "best.pt")


# ============================================================
# ENTRY POINT
# ============================================================

if __name__ == "__main__":
    main()