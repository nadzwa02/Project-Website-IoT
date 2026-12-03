"""
Ekstraksi fitur citra untuk klasifikasi SVM (no_fire / smoke / fire):
mengubah gambar 2D menjadi vektor angka 1D berdimensi 2.276
(1.764 fitur bentuk/tekstur HOG + 512 fitur distribusi warna HSV).
"""

import cv2
import numpy as np
from skimage.feature import hog

from config import IMG_SIZE

try:
    from tqdm import tqdm
except ImportError:
    # Fallback sederhana jika library tqdm belum terpasang
    def tqdm(iterable, **_kwargs):
        return iterable


def extract_features_from_array(img: np.ndarray) -> np.ndarray:
    """
    Mengekstrak vektor fitur 1D (panjang 2.276) dari citra BGR:
    1. Resize gambar ke IMG_SIZE (128x128) agar dimensi fitur selalu sama.
    2. Konversi ke Grayscale lalu hitung HOG -> 1.764 fitur gradien/bentuk.
    3. Konversi ke HSV lalu hitung Histogram 3D (8x8x8) ter-normalisasi -> 512 fitur warna.
    4. Gabungkan (concatenate) kedua vektor menjadi satu array 1D.
    """
    if img is None or img.size == 0:
        raise ValueError("Gambar kosong atau tidak valid untuk ekstraksi fitur.")

    # 1. Penyeragaman ukuran gambar (wajib agar vektor fitur SVM konsisten)
    resized = cv2.resize(img, IMG_SIZE)

    # 2. Ekstraksi fitur HOG (menangkap pola tepi & tekstur nyala api / gumpalan asap)
    gray = cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY)
    hog_feat = hog(
        gray,
        orientations=9,
        pixels_per_cell=(16, 16),
        cells_per_block=(2, 2),
    )

    # 3. Ekstraksi Histogram Warna 3D di ruang HSV (lebih tahan perubahan pencahayaan dibanding RGB)
    hsv = cv2.cvtColor(resized, cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1, 2], None, [8, 8, 8], [0, 180, 0, 256, 0, 256])
    hist = cv2.normalize(hist, hist).flatten()

    # 4. Gabungkan HOG (1764) + HSV Histogram (512) -> total 2.276 fitur
    return np.concatenate([hog_feat, hist])


def extract_features(img_path: str) -> np.ndarray:
    """Membaca file gambar dari disk lalu mengekstrak vektor fiturnya."""
    img = cv2.imread(img_path)
    
    if img is None:
        raise FileNotFoundError(f"Gambar tidak dapat dibaca: {img_path}")
    return extract_features_from_array(img)


def build_features(paths: list[str]) -> np.ndarray:
    """
    Menjalankan ekstraksi fitur secara berurutan pada seluruh daftar path gambar
    dan mengembalikan matriks 2D berukuran (jumlah_gambar, 2276).
    """
    if not paths:
        return np.empty((0,), dtype=np.float32)
    return np.array([extract_features(p) for p in tqdm(paths, desc="Ekstraksi fitur")])
