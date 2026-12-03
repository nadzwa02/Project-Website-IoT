"""
Persiapan data & preprocessing dataset untuk training SVM deteksi api dan asap:
1. Inspeksi jumlah gambar, label, dan metadata YAML pada DATASET_DIR.
2. Konversi anotasi deteksi objek YOLO (.txt) menjadi label kelas per gambar (no_fire / smoke / fire).
3. Visualisasi sampel gambar per kelas (opsional dengan flag --show).
4. Ekstraksi fitur numerik (HOG + Histogram HSV) dan penyimpanan ke file .npy.
"""

import argparse
import glob
import os

import cv2
import matplotlib.pyplot as plt
import numpy as np

from config import CLASSES, DATASET_DIR, ID_TO_NAME, OUTPUT_DIR
from features import build_features


def inspect_dataset() -> None:
    """
    Memeriksa jumlah pasangan file gambar dan file label (.txt) pada split train & test,
    serta mencetak isi file konfigurasi .yaml jika tersedia di DATASET_DIR.
    """
    for split in ["train", "test"]:
        n_img = len(glob.glob(str(DATASET_DIR / split / "images" / "*")))
        n_lbl = len(glob.glob(str(DATASET_DIR / split / "labels" / "*.txt")))
        print(f"{split} -> gambar: {n_img} | label: {n_lbl}")

    for yaml_path in glob.glob(str(DATASET_DIR / "*.yaml")):
        print("==", yaml_path)
        with open(yaml_path, encoding="utf-8") as f:
            print(f.read())


def get_image_label(label_path: str) -> str:
    """
    Mengonversi file anotasi YOLO (.txt) menjadi satu label kelas tingkat gambar
    dengan aturan prioritas: fire > smoke > no_fire.
    - Jika file label tidak ada atau kosong -> 'no_fire'
    - Jika mengandung ID kelas api (1)      -> 'fire'
    - Jika hanya mengandung ID asap (0)     -> 'smoke'
    """
    if not os.path.exists(label_path):
        return "no_fire"
    with open(label_path, encoding="utf-8") as f:
        # Ambil angka pertama (class_id) dari setiap baris anotasi YOLO
        ids = [int(line.split()[0]) for line in f if line.strip()]
    names = {ID_TO_NAME.get(i) for i in ids}
    if "fire" in names:
        return "fire"
    if "smoke" in names:
        return "smoke"
    return "no_fire"


def load_split(split: str) -> tuple[list[str], np.ndarray]:
    """
    Memuat seluruh path gambar pada split ('train' atau 'test') beserta array label numeriknya
    sesuai urutan CLASSES: 0 = no_fire, 1 = smoke, 2 = fire.
    """
    paths, labels = [], []
    for img_path in glob.glob(str(DATASET_DIR / split / "images" / "*")):
        # Cari file label .txt dengan nama dasar yang sama seperti nama file gambar
        name = os.path.splitext(os.path.basename(img_path))[0]
        lbl_path = str(DATASET_DIR / split / "labels" / f"{name}.txt")
        paths.append(img_path)
        labels.append(CLASSES.index(get_image_label(lbl_path)))
    return paths, np.array(labels)


def visualize_samples(paths: list[str], labels: np.ndarray) -> None:
    """
    Menampilkan grid contoh 3 baris x 4 kolom (masing-masing 4 gambar per kelas)
    untuk verifikasi visual bahwa pemetaan label sudah benar.
    """
    fig, axes = plt.subplots(len(CLASSES), 4, figsize=(12, 9))
    for c, cname in enumerate(CLASSES):
        idxs = np.where(labels == c)[0][:4]
        for ax, i in zip(axes[c], idxs):
            # Konversi BGR (OpenCV) ke RGB agar warna tampil normal di matplotlib
            img = cv2.cvtColor(cv2.imread(paths[i]), cv2.COLOR_BGR2RGB)
            ax.imshow(img)
            ax.set_title(cname)
            ax.axis("off")
    plt.tight_layout()
    plt.show()


def main() -> None:
    """
    Menjalankan seluruh alur persiapan data:
    inspeksi dataset -> load split train/test -> cek distribusi kelas ->
    ekstraksi fitur HOG+HSV -> simpan matriks X_train, y_train, X_test, y_test ke .npy.
    """
    parser = argparse.ArgumentParser(description="Preprocess dataset and extract SVM features.")
    parser.add_argument("--show", action="store_true", help="Tampilkan grid contoh gambar per kelas.")
    args = parser.parse_args()

    # 1. Cek kelengkapan jumlah file gambar dan label
    inspect_dataset()

    # 2. Pasangkan seluruh gambar train & test dengan label kelasnya
    train_paths, y_train = load_split("train")
    test_paths, y_test = load_split("test")

    # 3. Cetak distribusi jumlah sampel tiap kelas (untuk cek class imbalance)
    print("Train:", {CLASSES[i]: int((y_train == i).sum()) for i in range(len(CLASSES))})
    print("Test :", {CLASSES[i]: int((y_test == i).sum()) for i in range(len(CLASSES))})

    # 4. Opsional: tampilkan contoh gambar per kelas jika flag --show diberikan
    if args.show and train_paths:
        visualize_samples(train_paths, y_train)

    # 5. Ekstraksi fitur HOG (1764) + Histogram HSV (512) = 2276 fitur per gambar
    X_train = build_features(train_paths)
    X_test = build_features(test_paths)

    # 6. Simpan hasil ekstraksi ke file .npy agar training SVM bisa cepat & tidak ulang ekstraksi
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    np.save(OUTPUT_DIR / "X_train.npy", X_train)
    np.save(OUTPUT_DIR / "y_train.npy", y_train)
    np.save(OUTPUT_DIR / "X_test.npy", X_test)
    np.save(OUTPUT_DIR / "y_test.npy", y_test)

    print(f"Fitur tersimpan di {OUTPUT_DIR}:")
    print("X_train:", X_train.shape, "| X_test:", X_test.shape)


if __name__ == "__main__":
    main()
