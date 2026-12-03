"""Deteksi lokalisasi api & asap menggunakan segmentasi HSV + verifikasi SVM."""

import argparse
import random
from collections import Counter

import cv2
import joblib
import matplotlib.pyplot as plt
import numpy as np

from config import CLASSES, MODEL_PATH
from features import extract_features_from_array
from preprocessing import load_split

# Indeks kelas target sesuai urutan CLASSES = ["no_fire", "smoke", "fire"]
FIRE_ID = CLASSES.index("fire")
SMOKE_ID = CLASSES.index("smoke")

# Warna gambar kotak & mask (format OpenCV = BGR)
COL_FIRE = (0, 69, 255)    # Oranye-merah untuk api
COL_SMOKE = (255, 140, 0)  # Biru untuk asap


def softmax(x: np.ndarray) -> np.ndarray:
    """
    Mengubah skor mentah decision_function() dari SVM menjadi probabilitas (0..1)
    yang totalnya = 1, sehingga mudah dibandingkan dengan threshold confidence.
    """
    e = np.exp(x - np.max(x))
    return e / e.sum()
 

def get_candidates(mask: np.ndarray, min_area: int) -> list[np.ndarray]:
    """
    Mencari kontur (bidang objek) dari mask biner hasil segmentasi HSV,
    lalu menyaring hanya kontur yang luasnya >= min_area (membuang noise kecil).
    """
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    return [c for c in cnts if cv2.contourArea(c) >= min_area]


def load_trained_model(model_path=MODEL_PATH):
    """
    Memuat model SVM terlatih (fire_svm.joblib) dari disk.
    Menghasilkan error jika file model belum dibuat oleh train.py.
    """
    if not model_path.exists():
        raise FileNotFoundError(
            f"Model tidak ditemukan: {model_path}. Jalankan train.py terlebih dahulu."
        )
    bundle = joblib.load(model_path)
    return bundle["model"]


def detect_fire(img_path: str, model, min_area=300, pad=10, conf_thr=0.5, show=True, save_path=None):
    """
    Mendeteksi khusus api pada satu gambar dengan alur:
    1. Segmentasi warna api di ruang HSV + pembersihan noise (morfologi Open/Close).
    2. Deteksi tepi Canny untuk visualisasi panel preprocessing.
    3. Crop setiap kandidat kontur >= min_area, ekstrak fitur HOG+HSV, lalu verifikasi dengan SVM.
    4. Gambar bounding box hanya pada kandidat yang lolos conf_thr dan tampilkan 4 panel hasil.
    """
    img = cv2.imread(img_path)
    if img is None:
        raise FileNotFoundError(f"Gambar tidak dapat dibaca: {img_path}")
    h, w = img.shape[:2]

    # 1. Segmentasi warna api (merah-oranye-kuning terang) + morfologi Open/Close
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (0, 120, 150), (35, 255, 255))
    k = np.ones((5, 5), np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, k)                  # Hapus bintik noise kecil
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, k, iterations=2)   # Tutup lubang dalam area api

    # 2. Deteksi tepi Canny + overlay warna untuk panel preprocessing (format BGR)
    edges = cv2.Canny(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), 100, 200)
    prep = cv2.cvtColor(edges, cv2.COLOR_GRAY2BGR)
    prep[edges > 0] = (200, 200, 0)   # Warna tepi Canny (cyan)
    prep[mask > 0] = (0, 165, 255)    # Warna kandidat api (oranye)

    # 3. Verifikasi setiap kontur kandidat menggunakan model SVM
    svm_mask = np.zeros((h, w), np.uint8)
    result = img.copy()
    n_det = 0

    for c in get_candidates(mask, min_area):
        x, y, bw, bh = cv2.boundingRect(c)
        # Tambahkan padding agar konteks sekitar objek ikut masuk saat di-crop
        x0, y0 = max(x - pad, 0), max(y - pad, 0)
        x1, y1 = min(x + bw + pad, w), min(y + bh + pad, h)
        crop = img[y0:y1, x0:x1]

        # Ekstraksi fitur HOG+HSV lalu prediksi probabilitas kelas dengan SVM
        feat = extract_features_from_array(crop).reshape(1, -1)
        probs = softmax(model.decision_function(feat)[0])
        pred = int(np.argmax(probs))

        # Tandai sebagai api hanya jika kelas prediksi = FIRE dan confidence >= conf_thr
        if pred == FIRE_ID and probs[FIRE_ID] >= conf_thr:
            n_det += 1
            cv2.drawContours(svm_mask, [c], -1, 255, -1)
            cv2.rectangle(result, (x, y), (x + bw, y + bh), COL_FIRE, 2)
            cv2.putText(
                result,
                f"FIRE: {probs[FIRE_ID] * 100:.1f}%",
                (x, max(y - 6, 12)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.6,
                COL_FIRE,
                2,
            )

    status = "FIRE DETECTED" if n_det else "NO FIRE"
    cv2.putText(result, f"Status: {status}", (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255), 2)

    # 4. Tampilkan atau simpan visualisasi 4 panel
    if show or save_path:
        fig, ax = plt.subplots(2, 2, figsize=(14, 8))
        panels = [
            (cv2.cvtColor(img, cv2.COLOR_BGR2RGB), "1. Original Image"),
            (cv2.cvtColor(prep, cv2.COLOR_BGR2RGB), "2. Preprocessing (HSV Mask & Edges)"),
            (svm_mask, "3. SVM Segmented Fire Mask"),
            (cv2.cvtColor(result, cv2.COLOR_BGR2RGB), f"4. Bounding Box ({n_det} detected region(s))"),
        ]
        for a, (im, title) in zip(ax.ravel(), panels):
            a.imshow(im, cmap="gray" if im.ndim == 2 else None)
            a.set_title(title)
            a.axis("off")
        plt.tight_layout()
        if save_path:
            plt.savefig(save_path, dpi=150, bbox_inches="tight")
        if show:
            plt.show()
        else:
            plt.close(fig)

    return status, result, svm_mask


def detect_all_4panel(
    img_path: str,
    model,
    fire_min_area=300,
    smoke_min_area=3000,
    pad=10,
    conf_thr=0.5,
    gate_smoke_by_scene=True,
    show=True,
    save_path=None,
):
    """
    Mendeteksi api DAN asap sekaligus pada satu gambar lalu menampilkannya dalam 4 panel:
    1. Prediksi konteks gambar utuh (scene) dengan SVM untuk membatasi false alarm asap.
    2. Buat mask HSV api (kernel 5x5) dan mask HSV asap (blur 15x15 + threshold 127 + kernel 15x15).
    3. Gabungkan tepi Canny + mask api + mask asap pada panel preprocessing.
    4. Verifikasi setiap kandidat api & asap dengan SVM, lalu kembalikan (status, scene).
    """
    img = cv2.imread(img_path)
    if img is None:
        raise FileNotFoundError(f"Gambar tidak dapat dibaca: {img_path}")
    h, w = img.shape[:2]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

    # 1. Prediksi kelas gambar utuh (dipakai sebagai konteks gating untuk deteksi asap)
    scene_probs = softmax(
        model.decision_function(extract_features_from_array(img).reshape(1, -1))[0]
    )
    scene = CLASSES[int(np.argmax(scene_probs))]

    # 2a. Mask kandidat api (HSV warna merah-oranye-kuning terang + morfologi 5x5)
    k5 = np.ones((5, 5), np.uint8)
    fire_mask = cv2.inRange(hsv, (0, 120, 150), (35, 255, 255))
    fire_mask = cv2.morphologyEx(fire_mask, cv2.MORPH_OPEN, k5)
    fire_mask = cv2.morphologyEx(fire_mask, cv2.MORPH_CLOSE, k5, iterations=2)

    # 2b. Mask kandidat asap (HSV abu-abu/pucat + Gaussian Blur + threshold biner + morfologi 15x15)
    smoke_mask = cv2.inRange(hsv, (0, 0, 90), (180, 70, 235))
    smoke_mask = cv2.GaussianBlur(smoke_mask, (15, 15), 0)
    _, smoke_mask = cv2.threshold(smoke_mask, 127, 255, cv2.THRESH_BINARY)
    k15 = np.ones((15, 15), np.uint8)
    smoke_mask = cv2.morphologyEx(smoke_mask, cv2.MORPH_OPEN, k15)
    smoke_mask = cv2.morphologyEx(smoke_mask, cv2.MORPH_CLOSE, k15, iterations=2)

    # 3. Overlay Canny edge + warna kandidat api & asap (format BGR)
    edges = cv2.Canny(gray, 100, 200)
    prep = cv2.cvtColor(edges, cv2.COLOR_GRAY2BGR)
    prep[edges > 0] = (200, 200, 0)         # Tepi Canny (cyan)
    prep[smoke_mask > 0] = (200, 120, 60)   # Kandidat asap (biru)
    prep[fire_mask > 0] = (0, 165, 255)     # Kandidat api (oranye)

    seg = np.zeros((h, w, 3), np.uint8)
    result = img.copy()
    n_fire = 0
    n_smoke = 0

    def verify(c, target_id, color, name) -> bool:
        """
        Fungsi bantu untuk memverifikasi 1 kontur kandidat dengan SVM:
        crop area kontur (+ padding) -> ekstrak fitur -> prediksi SVM -> gambar kotak jika valid.
        """
        x, y, bw, bh = cv2.boundingRect(c)
        x0, y0 = max(x - pad, 0), max(y - pad, 0)
        x1, y1 = min(x + bw + pad, w), min(y + bh + pad, h)
        feat = extract_features_from_array(img[y0:y1, x0:x1]).reshape(1, -1)
        p = softmax(model.decision_function(feat)[0])
        if int(np.argmax(p)) == target_id and p[target_id] >= conf_thr:
            cv2.drawContours(seg, [c], -1, color, -1)
            cv2.rectangle(result, (x, y), (x + bw, y + bh), color, 2)
            cv2.putText(
                result,
                f"{name}: {p[target_id] * 100:.1f}%",
                (x, max(y - 6, 12)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.6,
                color,
                2,
            )
            return True
        return False

    # 4a. Verifikasi seluruh kandidat api
    for c in get_candidates(fire_mask, fire_min_area):
        n_fire += int(verify(c, FIRE_ID, COL_FIRE, "FIRE"))

    # 4b. Verifikasi kandidat asap (jika gate_smoke_by_scene aktif, hanya jalan bila scene = smoke/fire)
    allow_smoke = (scene in ("smoke", "fire")) if gate_smoke_by_scene else True
    if allow_smoke:
        for c in get_candidates(smoke_mask, smoke_min_area):
            n_smoke += int(verify(c, SMOKE_ID, COL_SMOKE, "SMOKE"))

    # Tentukan status akhir dengan prioritas FIRE > SMOKE > NO FIRE
    if n_fire:
        status = "FIRE DETECTED"
    elif n_smoke:
        status = "SMOKE DETECTED"
    else:
        status = "NO FIRE"

    cv2.putText(result, f"Status: {status}", (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255), 2)

    # 5. Tampilkan atau simpan visualisasi 4 panel
    if show or save_path:
        fig, ax = plt.subplots(2, 2, figsize=(14, 8))
        panels = [
            (cv2.cvtColor(img, cv2.COLOR_BGR2RGB), f"1. Original Image (SVM gambar utuh: {scene.upper()})"),
            (cv2.cvtColor(prep, cv2.COLOR_BGR2RGB), "2. Preprocessing (HSV Mask & Edges)"),
            (cv2.cvtColor(seg, cv2.COLOR_BGR2RGB), "3. SVM Segmented Mask (api=oranye, asap=biru)"),
            (cv2.cvtColor(result, cv2.COLOR_BGR2RGB), f"4. Bounding Box (fire: {n_fire}, smoke: {n_smoke})"),
        ]
        for a, (im, title) in zip(ax.ravel(), panels):
            a.imshow(im)
            a.set_title(title, fontsize=10)
            a.axis("off")
        plt.tight_layout()
        if save_path:
            plt.savefig(save_path, dpi=150, bbox_inches="tight")
        if show:
            plt.show()
        else:
            plt.close(fig)

    return status, scene


def main() -> None:
    """
    Entry point CLI untuk menjalankan deteksi gambar tunggal (--image)
    atau evaluasi sampel acak dari dataset test (--eval-samples).
    """
    parser = argparse.ArgumentParser(description="Deteksi api & asap menggunakan model SVM terlatih.")
    parser.add_argument("--image", type=str, help="Path gambar tunggal untuk diuji.")
    parser.add_argument("--fire-only", action="store_true", help="Gunakan mode detect_fire khusus api.")
    parser.add_argument("--conf", type=float, default=0.5, help="Threshold confidence (default: 0.5).")
    parser.add_argument("--save", type=str, help="Simpan hasil visualisasi 4-panel ke file PNG.")
    parser.add_argument("--no-show", action="store_true", help="Jangan buka jendela plot matplotlib.")
    parser.add_argument(
        "--eval-samples",
        type=int,
        default=0,
        help="Evaluasi N sampel acak per kelas dari split test (misal: --eval-samples 50).",
    )
    args = parser.parse_args()

    model = load_trained_model()

    # Mode 1: Uji pada satu file gambar
    if args.image:
        show = not args.no_show
        if args.fire_only:
            status, _, _ = detect_fire(args.image, model, conf_thr=args.conf, show=show, save_path=args.save)
            print(f"Hasil deteksi ({args.image}): {status}")
        else:
            status, scene = detect_all_4panel(args.image, model, conf_thr=args.conf, show=show, save_path=args.save)
            print(f"Hasil deteksi ({args.image}): {status} | Scene: {scene}")
        return

    # Mode 2: Evaluasi acak N gambar per kelas dari dataset test
    if args.eval_samples > 0:
        random.seed(7)
        test_paths, y_test = load_split("test")
        if not test_paths:
            raise ValueError("Dataset test tidak ditemukan. Pastikan dataset_fire tersedia.")
        for cname in CLASSES:
            cid = CLASSES.index(cname)
            idxs = np.where(y_test == cid)[0]
            sample = random.sample(list(idxs), min(args.eval_samples, len(idxs)))
            hasil = Counter(
                detect_all_4panel(test_paths[i], model, conf_thr=args.conf, show=False)[0]
                for i in sample
            )
            print(f"{cname:<8} -> {dict(hasil)}")
        return

    parser.print_help()


if __name__ == "__main__":
    main()
