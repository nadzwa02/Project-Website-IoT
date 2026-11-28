"""Dataset inspection, label loading, and feature extraction preprocessing."""

import argparse
import glob
import os

import cv2
import matplotlib.pyplot as plt
import numpy as np

from config import CLASSES, DATASET_DIR, ID_TO_NAME, OUTPUT_DIR
from features import build_features


def inspect_dataset() -> None:
    """Print image/label counts and any YAML metadata in DATASET_DIR."""
    for split in ["train", "test"]:
        n_img = len(glob.glob(str(DATASET_DIR / split / "images" / "*")))
        n_lbl = len(glob.glob(str(DATASET_DIR / split / "labels" / "*.txt")))
        print(f"{split} -> gambar: {n_img} | label: {n_lbl}")

    for yaml_path in glob.glob(str(DATASET_DIR / "*.yaml")):
        print("==", yaml_path)
        with open(yaml_path, encoding="utf-8") as f:
            print(f.read())


def get_image_label(label_path: str) -> str:
    """Resolve image-level class name from a YOLO label file."""
    if not os.path.exists(label_path):
        return "no_fire"
    with open(label_path, encoding="utf-8") as f:
        ids = [int(line.split()[0]) for line in f if line.strip()]
    names = {ID_TO_NAME.get(i) for i in ids}
    if "fire" in names:
        return "fire"
    if "smoke" in names:
        return "smoke"
    return "no_fire"


def load_split(split: str) -> tuple[list[str], np.ndarray]:
    """Load image paths and integer class labels for a dataset split."""
    paths, labels = [], []
    for img_path in glob.glob(str(DATASET_DIR / split / "images" / "*")):
        name = os.path.splitext(os.path.basename(img_path))[0]
        lbl_path = str(DATASET_DIR / split / "labels" / f"{name}.txt")
        paths.append(img_path)
        labels.append(CLASSES.index(get_image_label(lbl_path)))
    return paths, np.array(labels)


def visualize_samples(paths: list[str], labels: np.ndarray) -> None:
    """Display a 3x4 grid of sample images per class."""
    fig, axes = plt.subplots(len(CLASSES), 4, figsize=(12, 9))
    for c, cname in enumerate(CLASSES):
        idxs = np.where(labels == c)[0][:4]
        for ax, i in zip(axes[c], idxs):
            img = cv2.cvtColor(cv2.imread(paths[i]), cv2.COLOR_BGR2RGB)
            ax.imshow(img)
            ax.set_title(cname)
            ax.axis("off")
    plt.tight_layout()
    plt.show()


def main() -> None:
    parser = argparse.ArgumentParser(description="Preprocess dataset and extract SVM features.")
    parser.add_argument("--show", action="store_true", help="Tampilkan grid contoh gambar per kelas.")
    args = parser.parse_args()

    inspect_dataset()

    train_paths, y_train = load_split("train")
    test_paths, y_test = load_split("test")

    print("Train:", {CLASSES[i]: int((y_train == i).sum()) for i in range(len(CLASSES))})
    print("Test :", {CLASSES[i]: int((y_test == i).sum()) for i in range(len(CLASSES))})

    if args.show and train_paths:
        visualize_samples(train_paths, y_train)

    X_train = build_features(train_paths)
    X_test = build_features(test_paths)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    np.save(OUTPUT_DIR / "X_train.npy", X_train)
    np.save(OUTPUT_DIR / "y_train.npy", y_train)
    np.save(OUTPUT_DIR / "X_test.npy", X_test)
    np.save(OUTPUT_DIR / "y_test.npy", y_test)

    print(f"Fitur tersimpan di {OUTPUT_DIR}:")
    print("X_train:", X_train.shape, "| X_test:", X_test.shape)


if __name__ == "__main__":
    main()

