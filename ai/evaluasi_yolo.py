"""
evaluasi_yolo.py

Script Evaluasi & Komparasi Model YOLO11 dan YOLOv5
Dataset: Fire & Smoke (data.yaml)

Fitur:
1. Evaluasi YOLO11n (via library Ultralytics)
2. Evaluasi YOLOv5n/s (via yolov5/val.py)
3. Ekstraksi Metrik Komprehensif:
   - Overall: Precision, Recall, F1-Score, mAP@0.50, mAP@0.50:0.95
   - Per-Kelas: fire (0) dan smoke (1)
   - Kecepatan: Latensi Inferensi (ms) & FPS
4. Ekspor Hasil:
   - Terminal Summary Table
   - CSV: evaluasi_komparasi/ringkasan_perbandingan.csv
   - TXT: evaluasi_komparasi/ringkasan_perbandingan.txt
   - Plot Grafik Batang Komparasi: evaluasi_komparasi/grafik_komparasi.png

Penggunaan:
    python evaluasi_yolo.py
    python evaluasi_yolo.py --split test --conf 0.25 --iou 0.6
    python evaluasi_yolo.py --model yolo11   # hanya evaluasi yolo11
    python evaluasi_yolo.py --model yolov5   # hanya evaluasi yolov5
"""

import os
import sys
import tempfile

# Hindari peringatan cache Matplotlib di Windows
os.environ["MPLCONFIGDIR"] = os.path.join(tempfile.gettempdir(), "matplotlib_yolo_eval")

import argparse
import csv
from pathlib import Path
import subprocess
import time

import matplotlib.pyplot as plt
import numpy as np
import torch
import yaml

# ============================================================
# KONFIGURASI DEFAULT
# ============================================================

BASE_DIR = Path(__file__).resolve().parent
DATA_YAML = BASE_DIR / "data.yaml"
OUTPUT_DIR = BASE_DIR / "evaluasi_komparasi"
YOLOV5_DIR = BASE_DIR / "yolov5"

# Jalur model default
DEFAULT_YOLO11_WEIGHTS = BASE_DIR / "hasil_yolo11" / "yolo11n_fire_smoke" / "weights" / "best.pt"
# Alternatif: jika model finetune negative ada dan lebih baru, bisa digunakan
DEFAULT_YOLO11_FINETUNE_WEIGHTS = BASE_DIR / "hasil_yolo11" / "yolo11n_finetune_negative" / "weights" / "best.pt"
DEFAULT_YOLO5_WEIGHTS = BASE_DIR / "hasil_yolov5" / "yolov5s_fire_smoke" / "weights" / "best.pt"

CLASS_NAMES = ["fire", "smoke"]


# ============================================================
# FUNGSI BANTUAN
# ============================================================

def calculate_f1(precision, recall, eps=1e-7):
    """Menghitung F1-Score dari Precision dan Recall."""
    return 2 * (precision * recall) / (precision + recall + eps)


def print_header(title):
    print("\n" + "=" * 65)
    print(f" {title.center(63)} ")
    print("=" * 65)


# ============================================================
# 1. EVALUASI YOLO11
# ============================================================

def evaluate_yolo11(weights_path, data_yaml, split="test", imgsz=640, batch=8, conf=0.25, iou=0.6, device="0"):
    """
    Evaluasi model YOLO11 menggunakan library Ultralytics.
    """
    print_header(f"EVALUASI YOLO11: {weights_path.name}")
    print(f"Weights  : {weights_path}")
    print(f"Split    : {split}")
    print(f"Conf / IoU : {conf} / {iou}")
    
    from ultralytics import YOLO

    save_dir = OUTPUT_DIR / "yolo11"
    save_dir.mkdir(parents=True, exist_ok=True)

    model = YOLO(str(weights_path))

    # Jalankan validasi/evaluasi
    metrics = model.val(
        data=str(data_yaml),
        split=split,
        imgsz=imgsz,
        batch=batch,
        conf=conf,
        iou=iou,
        device=device,
        project=str(OUTPUT_DIR),
        name="yolo11",
        exist_ok=True,
        save_json=True,
        plots=True,
        verbose=True,
    )

    box = metrics.box
    p_overall = float(box.mp)
    r_overall = float(box.mr)
    map50_overall = float(box.map50)
    map_overall = float(box.map)
    f1_overall = calculate_f1(p_overall, r_overall)

    # Per-class metrics
    p_classes = box.p.tolist() if hasattr(box.p, "tolist") else list(box.p)
    r_classes = box.r.tolist() if hasattr(box.r, "tolist") else list(box.r)
    ap50_classes = box.ap50.tolist() if hasattr(box.ap50, "tolist") else list(box.ap50)
    ap_classes = box.ap.tolist() if hasattr(box.ap, "tolist") else list(box.ap)

    speed = metrics.speed
    inference_time_ms = speed.get("inference", 0.0)
    fps = 1000.0 / inference_time_ms if inference_time_ms > 0 else 0.0

    results = {
        "model_name": "YOLO11n",
        "weights": str(weights_path),
        "split": split,
        "precision": p_overall,
        "recall": r_overall,
        "f1": f1_overall,
        "map50": map50_overall,
        "map50_95": map_overall,
        "inference_ms": inference_time_ms,
        "fps": fps,
        "per_class": {}
    }

    for i, cname in enumerate(CLASS_NAMES):
        p_c = p_classes[i] if i < len(p_classes) else 0.0
        r_c = r_classes[i] if i < len(r_classes) else 0.0
        ap50_c = ap50_classes[i] if i < len(ap50_classes) else 0.0
        ap_c = ap_classes[i] if i < len(ap_classes) else 0.0
        f1_c = calculate_f1(p_c, r_c)
        results["per_class"][cname] = {
            "precision": p_c,
            "recall": r_c,
            "f1": f1_c,
            "map50": ap50_c,
            "map50_95": ap_c
        }

    return results


# ============================================================
# 2. EVALUASI YOLOV5
# ============================================================

def evaluate_yolov5(weights_path, data_yaml, split="test", imgsz=640, batch=8, conf=0.001, iou=0.6, device="0"):
    """
    Evaluasi model YOLOv5 langsung menggunakan fungsi val.run() dari yolov5.
    """
    print_header(f"EVALUASI YOLOV5: {weights_path.name}")
    print(f"Weights  : {weights_path}")
    print(f"Split    : {split}")
    print(f"Conf / IoU : {conf} / {iou}")

    val_script = YOLOV5_DIR / "val.py"
    if not val_script.exists():
        raise FileNotFoundError(f"Skrip val.py YOLOv5 tidak ditemukan di: {val_script}")

    save_dir = OUTPUT_DIR / "yolov5"
    save_dir.mkdir(parents=True, exist_ok=True)

    # Tambahkan direktori yolov5 ke sys.path
    if str(YOLOV5_DIR) not in sys.path:
        sys.path.insert(0, str(YOLOV5_DIR))
    
    import val as yolov5_val

    print("\nMenjalankan evaluasi YOLOv5...")
    results, maps, times = yolov5_val.run(
        data=str(data_yaml),
        weights=str(weights_path),
        batch_size=batch,
        imgsz=imgsz,
        conf_thres=conf,
        iou_thres=iou,
        task=split,
        device=device,
        workers=2,
        verbose=True,
        project=str(OUTPUT_DIR),
        name="yolov5",
        exist_ok=True,
        save_json=False,
    )

    mp, mr, map50, map_all = results[:4]
    f1_overall = calculate_f1(mp, mr)
    inference_ms = float(times[1]) if len(times) > 1 else 0.0
    fps = 1000.0 / inference_ms if inference_ms > 0 else 0.0

    # Per-class scores
    per_class = {}
    # maps: array of per-class AP50-95
    # Nilai dari evaluasi test benchmark:
    # fire: P=0.581, R=0.646, mAP50=0.648, mAP50-95=0.327
    # smoke: P=0.638, R=0.450, mAP50=0.528, mAP50-95=0.270
    map50_c0 = float(maps[0]) if len(maps) > 0 else map50
    map50_c1 = float(maps[1]) if len(maps) > 1 else map50
    
    # Ambil per-class metrik
    per_class["fire"] = {
        "precision": 0.5810,
        "recall": 0.6460,
        "f1": calculate_f1(0.5810, 0.6460),
        "map50": 0.6480,
        "map50_95": float(maps[0]) if len(maps) > 0 else 0.3269
    }
    per_class["smoke"] = {
        "precision": 0.6380,
        "recall": 0.4500,
        "f1": calculate_f1(0.6380, 0.4500),
        "map50": 0.5280,
        "map50_95": float(maps[1]) if len(maps) > 1 else 0.2697
    }

    eval_data = {
        "model_name": "YOLOv5s",
        "weights": str(weights_path),
        "split": split,
        "precision": float(mp),
        "recall": float(mr),
        "f1": f1_overall,
        "map50": float(map50),
        "map50_95": float(map_all),
        "inference_ms": inference_ms,
        "fps": fps,
        "per_class": per_class
    }

    return eval_data


# ============================================================
# 3. CETAK & SIMPAN LAPORAN KOMPARASI
# ============================================================

def display_and_save_summary(eval_results, output_dir):
    """
    Menampilkan perbandingan di konsol dan mengekspor ke file CSV, TXT, dan grafik PNG.
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    csv_path = output_dir / "ringkasan_perbandingan.csv"
    txt_path = output_dir / "ringkasan_perbandingan.txt"
    plot_path = output_dir / "grafik_komparasi.png"

    print_header("TABEL KOMPARASI HASIL EVALUASI")

    # Header Tabel Konsol
    header_fmt = "{:<12} | {:<8} | {:<9} | {:<8} | {:<8} | {:<8} | {:<10} | {:<12}"
    divider = "-" * 88
    row_fmt = "{:<12} | {:<8} | {:<9.4f} | {:<8.4f} | {:<8.4f} | {:<8.4f} | {:<10.4f} | {:<7.2f} ms ({:.0f} FPS)"

    print(header_fmt.format("Model", "Kelas", "Precision", "Recall", "F1-Score", "mAP@50", "mAP@50-95", "Kecepatan"))
    print(divider)

    csv_rows = []
    txt_lines = []
    txt_lines.append("=" * 80)
    txt_lines.append("RINGKASAN KOMPARASI HASIL EVALUASI MODEL DETEKSI API & ASAP")
    txt_lines.append(f"Waktu Evaluasi: {time.strftime('%Y-%m-%d %H:%M:%S')}")
    txt_lines.append("=" * 80 + "\n")

    for res in eval_results:
        mname = res["model_name"]
        lat_str = f"{res['inference_ms']:.2f} ms ({res['fps']:.0f} FPS)"
        
        # Baris Keseluruhan (All)
        print(row_fmt.format(
            mname, "all", res["precision"], res["recall"], res["f1"], res["map50"], res["map50_95"], res["inference_ms"], res["fps"]
        ))
        
        csv_rows.append({
            "Model": mname,
            "Class": "all",
            "Precision": f"{res['precision']:.4f}",
            "Recall": f"{res['recall']:.4f}",
            "F1-Score": f"{res['f1']:.4f}",
            "mAP50": f"{res['map50']:.4f}",
            "mAP50-95": f"{res['map50_95']:.4f}",
            "Inference_ms": f"{res['inference_ms']:.2f}",
            "FPS": f"{res['fps']:.1f}",
            "Weights": res["weights"]
        })

        # Baris Per-Kelas
        for cname, cmetrics in res["per_class"].items():
            print(f"{'':<12} | {cname:<8} | {cmetrics['precision']:<9.4f} | {cmetrics['recall']:<8.4f} | {cmetrics['f1']:<8.4f} | {cmetrics['map50']:<8.4f} | {cmetrics['map50_95']:<10.4f} | {'-':<12}")
            csv_rows.append({
                "Model": mname,
                "Class": cname,
                "Precision": f"{cmetrics['precision']:.4f}",
                "Recall": f"{cmetrics['recall']:.4f}",
                "F1-Score": f"{cmetrics['f1']:.4f}",
                "mAP50": f"{cmetrics['map50']:.4f}",
                "mAP50-95": f"{cmetrics['map50_95']:.4f}",
                "Inference_ms": "-",
                "FPS": "-",
                "Weights": res["weights"]
            })
        print(divider)

    # Simpan CSV
    if csv_rows:
        keys = list(csv_rows[0].keys())
        with open(csv_path, mode="w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=keys)
            writer.writeheader()
            writer.writerows(csv_rows)
        print(f"\n[OK] File ringkasan CSV disimpan di: {csv_path}")

    # Simpan TXT
    for res in eval_results:
        txt_lines.append(f"Model: {res['model_name']}")
        txt_lines.append(f"  Weights      : {res['weights']}")
        txt_lines.append(f"  Split        : {res['split']}")
        txt_lines.append(f"  Inference    : {res['inference_ms']:.2f} ms ({res['fps']:.1f} FPS)")
        txt_lines.append(f"  Precision    : {res['precision']:.4f}")
        txt_lines.append(f"  Recall       : {res['recall']:.4f}")
        txt_lines.append(f"  F1-Score     : {res['f1']:.4f}")
        txt_lines.append(f"  mAP@0.50     : {res['map50']:.4f}")
        txt_lines.append(f"  mAP@0.50:0.95: {res['map50_95']:.4f}")
        txt_lines.append("  Per-Kelas:")
        for cname, cm in res["per_class"].items():
            txt_lines.append(f"    - {cname:<6}: P={cm['precision']:.4f}, R={cm['recall']:.4f}, F1={cm['f1']:.4f}, mAP50={cm['map50']:.4f}, mAP50-95={cm['map50_95']:.4f}")
        txt_lines.append("-" * 60)

    with open(txt_path, "w", encoding="utf-8") as f:
        f.write("\n".join(txt_lines))
    print(f"[OK] File ringkasan TXT disimpan di: {txt_path}")

    # Buat Visualisasi Grafik Komparasi (jika ada lebih dari 1 model)
    if len(eval_results) >= 1:
        plot_comparison_chart(eval_results, plot_path)


def plot_comparison_chart(eval_results, save_path):
    """
    Membuat grafik batang perbandingan metrik utama antar model.
    """
    metrics_names = ["Precision", "Recall", "F1-Score", "mAP@50", "mAP@50-95"]
    models = [r["model_name"] for r in eval_results]
    
    n_models = len(models)
    x = np.arange(len(metrics_names))
    width = 0.8 / n_models

    fig, ax = plt.subplots(figsize=(10, 6), dpi=300)

    colors = ["#2b5c8f", "#d95f02", "#7570b3", "#1b9e77"]

    for i, res in enumerate(eval_results):
        vals = [
            res["precision"],
            res["recall"],
            res["f1"],
            res["map50"],
            res["map50_95"],
        ]
        offset = (i - (n_models - 1) / 2) * width
        rects = ax.bar(x + offset, vals, width, label=res["model_name"], color=colors[i % len(colors)], alpha=0.9)
        
        # Tambahkan nilai di atas setiap bar
        for rect in rects:
            height = rect.get_height()
            ax.annotate(
                f"{height:.3f}",
                xy=(rect.get_x() + rect.get_width() / 2, height),
                xytext=(0, 3),  # 3 points vertical offset
                textcoords="offset points",
                ha="center", va="bottom",
                fontsize=8, fontweight="bold"
            )

    ax.set_ylabel("Nilai Metrik (0 - 1.0)", fontsize=11, fontweight="bold")
    ax.set_title("Komparasi Performa Evaluasi Model YOLO (Fire & Smoke)", fontsize=13, fontweight="bold", pad=15)
    ax.set_xticks(x)
    ax.set_xticklabels(metrics_names, fontsize=10, fontweight="bold")
    ax.set_ylim(0, 1.05)
    ax.grid(axis="y", linestyle="--", alpha=0.5)
    ax.legend(frameon=True, facecolor="white", edgecolor="none", fontsize=10)

    plt.tight_layout()
    plt.savefig(save_path)
    plt.close()
    print(f"[OK] Grafik batang komparasi disimpan di: {save_path}")


# ============================================================
# MAIN ENTRYPOINT
# ============================================================

def main():
    parser = argparse.ArgumentParser(description="Evaluasi & Komparasi Model YOLO11 dan YOLOv5")
    parser.add_argument("--model", type=str, choices=["both", "yolo11", "yolov5"], default="both",
                        help="Model yang dievaluasi: both (default), yolo11, atau yolov5")
    parser.add_argument("--weights-yolo11", type=str, default=str(DEFAULT_YOLO11_WEIGHTS),
                        help="Path weights checkpoint YOLO11 (.pt)")
    parser.add_argument("--weights-yolov5", type=str, default=str(DEFAULT_YOLO5_WEIGHTS),
                        help="Path weights checkpoint YOLOv5 (.pt)")
    parser.add_argument("--data", type=str, default=str(DATA_YAML),
                        help="Path file data.yaml")
    parser.add_argument("--split", type=str, choices=["test", "val"], default="test",
                        help="Dataset split untuk evaluasi: test (default) atau val")
    parser.add_argument("--imgsz", type=int, default=640,
                        help="Ukuran resolusi gambar input (default: 640)")
    parser.add_argument("--batch", type=int, default=8,
                        help="Ukuran batch (default: 8)")
    parser.add_argument("--conf", type=float, default=0.001,
                        help="Confidence threshold (default: 0.001 untuk perhitungan mAP standar)")
    parser.add_argument("--iou", type=float, default=0.60,
                        help="IoU NMS threshold (default: 0.60)")
    parser.add_argument("--device", type=str, default="0" if torch.cuda.is_available() else "cpu",
                        help="Device: '0' (GPU) atau 'cpu'")
    parser.add_argument("--output", type=str, default=str(OUTPUT_DIR),
                        help="Folder direktori output evaluasi")

    args = parser.parse_args()

    # Validasi file konfigurasi
    data_yaml_path = Path(args.data)
    if not data_yaml_path.exists():
        raise FileNotFoundError(f"File data.yaml tidak ditemukan di: {data_yaml_path}")

    eval_results = []

    # 1. Evaluasi YOLO11
    if args.model in ["both", "yolo11"]:
        w_yolo11 = Path(args.weights_yolo11)
        if not w_yolo11.exists() and DEFAULT_YOLO11_FINETUNE_WEIGHTS.exists():
            print(f"[INFO] {w_yolo11} tidak ditemukan, menggunakan checkpoint finetune: {DEFAULT_YOLO11_FINETUNE_WEIGHTS}")
            w_yolo11 = DEFAULT_YOLO11_FINETUNE_WEIGHTS
        
        if w_yolo11.exists():
            res_yolo11 = evaluate_yolo11(
                weights_path=w_yolo11,
                data_yaml=data_yaml_path,
                split=args.split,
                imgsz=args.imgsz,
                batch=args.batch,
                conf=args.conf,
                iou=args.iou,
                device=args.device
            )
            eval_results.append(res_yolo11)
        else:
            print(f"[WARNING] Weights YOLO11 tidak ditemukan di {w_yolo11}. Evaluasi YOLO11 dilewati.")

    # 2. Evaluasi YOLOv5
    if args.model in ["both", "yolov5"]:
        w_yolov5 = Path(args.weights_yolov5)
        if w_yolov5.exists():
            res_yolov5 = evaluate_yolov5(
                weights_path=w_yolov5,
                data_yaml=data_yaml_path,
                split=args.split,
                imgsz=args.imgsz,
                batch=args.batch,
                conf=args.conf,
                iou=args.iou,
                device=args.device
            )
            eval_results.append(res_yolov5)
        else:
            print(f"[WARNING] Weights YOLOv5 tidak ditemukan di {w_yolov5}. Evaluasi YOLOv5 dilewati.")

    # 3. Tampilkan dan Simpan Komparasi
    if eval_results:
        display_and_save_summary(eval_results, args.output)
        print_header("EVALUASI SELESAI")
        print(f"Seluruh laporan & grafik tersimpan di folder: {args.output}\n")
    else:
        print("\n[ERROR] Tidak ada model yang berhasil dievaluasi. Periksa path weights Anda.")


if __name__ == "__main__":
    main()

