"""
train_yolo11_finetune.py

JALAS - Fine-Tuning YOLO11n
Deteksi objek:
    0 = fire
    1 = smoke

Fine-tuning:
    Model lama + dataset tambahan/negative samples

Struktur Dataset:
    dataset_preprocessed/
        train/images, train/labels
        val/images, val/labels
        test/images, test/labels

Framework : Ultralytics
Model     : YOLO11n
"""

from pathlib import Path
import random
import json
import csv
import yaml
import numpy as np
import torch
from ultralytics import YOLO

# ============================================================
# KONFIGURASI DIREKTORI & MODEL
# ============================================================

BASE_DIR = Path(__file__).resolve().parent
DATASET_DIR = BASE_DIR / "dataset_preprocessed"
OUTPUT_DIR = BASE_DIR / "hasil_yolo11"
DATA_YAML = BASE_DIR / "data.yaml"

# Checkpoint dari pelatihan sebelumnya
PREVIOUS_OUTPUT_DIR = OUTPUT_DIR / "yolo11n_fire_smoke"
PREVIOUS_CHECKPOINT_NAME = "best.pt"

# Kelas target
CLASS_NAMES = ["fire", "smoke"]

# ============================================================
# HYPERPARAMETER & STRATEGI PELATIHAN
# ============================================================

EPOCHS = 50
IMAGE_SIZE = 640
BATCH_SIZE = 8
WORKERS = 4
PATIENCE = 15
LEARNING_RATE = 0.0001  # LR lebih kecil khusus untuk fine-tuning
SEED = 42

DEVICE = 0 if torch.cuda.is_available() else "cpu"
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


# ============================================================
# FUNGSI PENDUKUNG
# ============================================================

def set_seed():
    """Mengunci random seed untuk memastikan reproduksibilitas eksperimen."""
    random.seed(SEED)
    np.random.seed(SEED)
    torch.manual_seed(SEED)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(SEED)


def find_previous_checkpoint():
    """Mencari bobot (weights) model terbaik dari sesi training sebelumnya."""
    print("\n========== MENCARI MODEL LAMA ==========")
    if not PREVIOUS_OUTPUT_DIR.exists():
        raise FileNotFoundError(
            f"Folder training sebelumnya tidak ditemukan:\n{PREVIOUS_OUTPUT_DIR}"
        )

    checkpoint = PREVIOUS_OUTPUT_DIR / "weights" / PREVIOUS_CHECKPOINT_NAME
    if checkpoint.is_file():
        print(f"Checkpoint ditemukan: {checkpoint}")
        return checkpoint

    # Pencarian rekursif jika struktur folder berbeda
    checkpoints = list(PREVIOUS_OUTPUT_DIR.rglob(PREVIOUS_CHECKPOINT_NAME))
    if not checkpoints:
        raise FileNotFoundError(
            f"File '{PREVIOUS_CHECKPOINT_NAME}' tidak ditemukan di:\n{PREVIOUS_OUTPUT_DIR}"
        )

    # Mengambil checkpoint dengan waktu modifikasi terbaru
    checkpoints.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    checkpoint = checkpoints[0]
    print(f"Checkpoint ditemukan: {checkpoint}")
    return checkpoint


def validate_dataset():
    """Memeriksa integritas dataset, pemetaan label, dan menghitung sampel negatif."""
    print("\n========== VALIDASI DATASET ==========")
    total_images = 0
    total_labels = 0
    total_empty_labels = 0

    for split in ["train", "val", "test"]:
        image_dir = DATASET_DIR / split / "images"
        label_dir = DATASET_DIR / split / "labels"

        if not image_dir.is_dir():
            raise FileNotFoundError(f"Folder gambar tidak ditemukan: {image_dir}")
        if not label_dir.is_dir():
            raise FileNotFoundError(f"Folder label tidak ditemukan: {label_dir}")

        images = sorted(
            p for p in image_dir.iterdir()
            if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS
        )
        labels = list(label_dir.glob("*.txt"))

        print(f"\n[{split.upper()}]")
        print(f"Jumlah gambar : {len(images)}")
        print(f"Jumlah label  : {len(labels)}")

        if not images:
            raise ValueError(f"Tidak ada gambar valid di folder split '{split}'")

        missing_labels = []
        empty_labels = 0

        for image in images:
            label_path = label_dir / f"{image.stem}.txt"
            if not label_path.is_file():
                missing_labels.append(image.name)
                continue

            # Menghitung label kosong (negative samples/background images)
            try:
                content = label_path.read_text(encoding="utf-8").strip()
                if not content:
                    empty_labels += 1
            except Exception:
                pass

        if missing_labels:
            raise ValueError(
                f"{len(missing_labels)} gambar tidak memiliki file label pasangan.\n"
                f"Contoh: {missing_labels[:5]}"
            )

        print(f"Negative / empty label : {empty_labels}")
        total_images += len(images)
        total_labels += len(labels)
        total_empty_labels += empty_labels

    print("\n========================================")
    print(f"Total gambar       : {total_images}")
    print(f"Total file label   : {total_labels}")
    print(f"Total empty label  : {total_empty_labels}")
    print("========================================")
    print("Dataset berhasil divalidasi!")


def create_data_yaml():
    """Membuat file konfigurasi data.yaml yang dibutuhkan Ultralytics YOLO."""
    data_config = {
        "path": DATASET_DIR.resolve().as_posix(),
        "train": "train/images",
        "val": "val/images",
        "test": "test/images",
        "nc": len(CLASS_NAMES),
        "names": CLASS_NAMES,
    }

    with open(DATA_YAML, "w", encoding="utf-8") as file:
        yaml.safe_dump(data_config, file, sort_keys=False, allow_unicode=True)

    print("\n========== DATA YAML ==========")
    print(DATA_YAML.read_text(encoding="utf-8"))


# ============================================================
# PROSES TRAINING & EVALUASI
# ============================================================

def train_model(checkpoint_path):
    """Menjalankan proses fine-tuning model YOLO11n dari bobot lama."""
    print("\n========== FINE-TUNING YOLO11n ==========")
    print(f"Checkpoint   : {checkpoint_path}")
    print(f"Device       : {DEVICE}")
    print(f"Epochs       : {EPOCHS}")
    print(f"Image size   : {IMAGE_SIZE}")
    print(f"Batch size   : {BATCH_SIZE}")
    print(f"Learning rate: {LEARNING_RATE}")
    print(f"Patience     : {PATIENCE}")

    # Memuat bobot checkpoint sebelumnya
    model = YOLO(str(checkpoint_path))

    # Menjalankan proses training
    results = model.train(
        data=str(DATA_YAML),
        epochs=EPOCHS,
        imgsz=IMAGE_SIZE,
        batch=BATCH_SIZE,
        workers=WORKERS,
        device=DEVICE,
        patience=PATIENCE,
        optimizer="AdamW",
        lr0=LEARNING_RATE,
        lrf=0.01,
        weight_decay=0.0005,
        cos_lr=True,
        # Augmentasi warna & bentuk
        hsv_h=0.015,
        hsv_s=0.5,
        hsv_v=0.3,
        degrees=5.0,
        translate=0.1,
        scale=0.4,
        shear=0.0,
        perspective=0.0,
        fliplr=0.5,
        flipud=0.0,
        mosaic=0.8,
        mixup=0.0,
        close_mosaic=10,
        # Reproducibility & Penyimpanan
        seed=SEED,
        deterministic=True,
        project=str(OUTPUT_DIR),
        name="yolo11n_finetune_negative",
        exist_ok=True,
        save=True,
        save_period=10,
        plots=True,
        verbose=True,
        val=True,
        split="val",
    )

    print("\n========== FINE-TUNING SELESAI ==========")
    print(f"Lokasi hasil : {results.save_dir}")
    return Path(results.save_dir)


def evaluate_model(save_dir):
    """Melakukan evaluasi performa model pada data pengujian (test set)."""
    print("\n========== EVALUASI DATA TEST ==========")
    best_model_path = Path(save_dir) / "weights" / "best.pt"

    if not best_model_path.is_file():
        raise FileNotFoundError(f"Best model tidak ditemukan: {best_model_path}")

    evaluation_dir = OUTPUT_DIR / "evaluation_test_finetune"
    evaluation_dir.mkdir(parents=True, exist_ok=True)

    # Memuat bobot terbaik dari fine-tuning
    model = YOLO(str(best_model_path))

    # Evaluasi pada test split
    metrics = model.val(
        data=str(DATA_YAML),
        split="test",
        imgsz=IMAGE_SIZE,
        batch=BATCH_SIZE,
        device=DEVICE,
        conf=0.001,
        iou=0.6,
        plots=True,
        verbose=True,
        save_json=True,
        project=str(OUTPUT_DIR),
        name="evaluation_test_finetune",
        exist_ok=True,
    )

    # 1. Ekstraksi metrik keseluruhan
    overall_metrics = {
        "precision": float(metrics.box.mp),
        "recall": float(metrics.box.mr),
        "mAP50": float(metrics.box.map50),
        "mAP50_95": float(metrics.box.map),
    }

    print("\n========== HASIL KESELURUHAN ==========")
    for name, value in overall_metrics.items():
        print(f"{name:12}: {value:.4f}")

    # 2. Ekstraksi metrik per kelas
    class_metrics = []
    for class_id, class_name in enumerate(CLASS_NAMES):
        if class_id >= len(metrics.box.p):
            continue

        precision = float(metrics.box.p[class_id])
        recall = float(metrics.box.r[class_id])
        map50 = float(metrics.box.ap50[class_id])
        ap_values = metrics.box.ap[class_id]
        map50_95 = float(ap_values.mean()) if len(ap_values) > 0 else 0.0

        class_result = {
            "class_id": class_id,
            "class_name": class_name,
            "precision": precision,
            "recall": recall,
            "mAP50": map50,
            "mAP50_95": map50_95,
        }
        class_metrics.append(class_result)

    print("\n========== HASIL PER KELAS ==========")
    for result in class_metrics:
        print(f"\n{result['class_name'].upper()}")
        print(f"Precision : {result['precision']:.4f}")
        print(f"Recall    : {result['recall']:.4f}")
        print(f"mAP50     : {result['mAP50']:.4f}")
        print(f"mAP50-95  : {result['mAP50_95']:.4f}")

    # 3. Export hasil ke JSON
    report = {
        "model": "YOLO11n fine-tuned",
        "base_checkpoint": str(PREVIOUS_OUTPUT_DIR),
        "checkpoint": str(best_model_path),
        "dataset": str(DATASET_DIR),
        "image_size": IMAGE_SIZE,
        "classes": CLASS_NAMES,
        "overall_metrics": overall_metrics,
        "class_metrics": class_metrics,
    }
    json_path = evaluation_dir / "evaluation_results.json"
    with open(json_path, "w", encoding="utf-8") as file:
        json.dump(report, file, indent=4, ensure_ascii=False)

    # 4. Export hasil ke CSV
    csv_path = evaluation_dir / "evaluation_results.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as file:
        fieldnames = ["class_id", "class_name", "precision", "recall", "mAP50", "mAP50_95"]
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(class_metrics)

    # 5. Export Confusion Matrix
    confusion_matrix = metrics.confusion_matrix.matrix
    cm_path = evaluation_dir / "confusion_matrix.csv"
    np.savetxt(cm_path, confusion_matrix, delimiter=",", fmt="%.4f")

    print("\n========== FILE HASIL EVALUASI ==========")
    print(f"JSON             : {json_path}")
    print(f"CSV              : {csv_path}")
    print(f"Confusion Matrix : {cm_path}")
    print(f"Visualisasi      : {evaluation_dir}")
    print("\nEvaluasi selesai!")


# ============================================================
# ENTRY POINT
# ============================================================

def main():
    print("=" * 65)
    print("       JALAS - FINE-TUNING YOLO11n")
    print("       DETEKSI FIRE DAN SMOKE")
    print("=" * 65)

    print(f"\nPyTorch : {torch.__version__}")
    print(f"CUDA    : {torch.cuda.is_available()}")
    if torch.cuda.is_available():
        print(f"GPU     : {torch.cuda.get_device_name(0)}")

    set_seed()
    checkpoint_path = find_previous_checkpoint()
    validate_dataset()
    create_data_yaml()
    save_dir = train_model(checkpoint_path)
    evaluate_model(save_dir)

    print("\n" + "=" * 65)
    print("       SELURUH PROSES SELESAI")
    print("=" * 65)


if __name__ == "__main__":
    main()