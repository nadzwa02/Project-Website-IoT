"""
Training dan evaluasi model SVM (StandardScaler + SVC kernel RBF)
untuk klasifikasi citra no_fire, smoke, dan fire.
"""

import argparse

import joblib
import matplotlib.pyplot as plt
import numpy as np
from sklearn.metrics import ConfusionMatrixDisplay, classification_report, confusion_matrix
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import SVC

from config import CLASSES, IMG_SIZE, MODEL_PATH, OUTPUT_DIR


def main() -> None:
    """
    Memuat matriks fitur (.npy) hasil preprocessing.py, melatih pipeline StandardScaler + SVC,
    menyimpan model ke fire_svm.joblib, serta mencetak classification report & confusion matrix.
    """
    parser = argparse.ArgumentParser(description="Train dan evaluasi model SVM api/asap.")
    parser.add_argument("--c", type=float, default=10.0, help="Parameter regularisasi C (default: 10.0)")
    parser.add_argument("--kernel", type=str, default="rbf", help="Kernel SVM (default: rbf)")
    parser.add_argument("--show", action="store_true", help="Tampilkan plot confusion matrix di layar.")
    args = parser.parse_args()

    # 1. Pastikan seluruh file hasil ekstraksi fitur (.npy) sudah tersedia
    x_train_path = OUTPUT_DIR / "X_train.npy"
    y_train_path = OUTPUT_DIR / "y_train.npy"
    x_test_path = OUTPUT_DIR / "X_test.npy"
    y_test_path = OUTPUT_DIR / "y_test.npy"

    for path in (x_train_path, y_train_path, x_test_path, y_test_path):
        if not path.exists():
            raise FileNotFoundError(
                f"File fitur tidak ditemukan: {path}. Jalankan preprocessing.py terlebih dahulu."
            )

    # 2. Muat data latih dan data uji dari file .npy
    X_train = np.load(x_train_path)
    y_train = np.load(y_train_path)
    X_test = np.load(x_test_path)
    y_test = np.load(y_test_path)

    if X_train.size == 0 or X_test.size == 0:
        raise ValueError(
            "File .npy masih kosong (0 sampel). Pastikan folder dataset_fire tersedia, "
            "lalu jalankan preprocessing.py terlebih dahulu."
        )

    # 3. Bangun pipeline: StandardScaler (normalisasi skala fitur) + SVC RBF (class_weight balanced)
    print(f"Melatih SVM (kernel={args.kernel}, C={args.c}) pada {X_train.shape[0]} sampel train...")
    model = make_pipeline(
        StandardScaler(),
        SVC(kernel=args.kernel, C=args.c, gamma="scale", class_weight="balanced"),
    )
    model.fit(X_train, y_train)

    # 4. Simpan model beserta metadata kelas dan ukuran gambar ke disk
    joblib.dump({"model": model, "classes": CLASSES, "img_size": IMG_SIZE}, MODEL_PATH)
    print(f"Model tersimpan: {MODEL_PATH}")

    # 5. Evaluasi performa model pada data test (Precision, Recall, F1-Score, & Confusion Matrix)
    y_pred = model.predict(X_test)
    print("\n=== Classification Report ===")
    print(classification_report(y_test, y_pred, target_names=CLASSES))

    cm = confusion_matrix(y_test, y_pred)
    disp = ConfusionMatrixDisplay(cm, display_labels=CLASSES)
    disp.plot(cmap="Blues")
    plt.title("Confusion Matrix - SVM Fire & Smoke")
    cm_path = OUTPUT_DIR / "confusion_matrix.png"
    plt.savefig(cm_path, dpi=150, bbox_inches="tight")
    print(f"Confusion matrix tersimpan: {cm_path}")

    if args.show:
        plt.show()
    else:
        plt.close()


if __name__ == "__main__":
    main()
