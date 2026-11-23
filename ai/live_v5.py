
"""
JALAS - YOLOv5 FIRE & SMOKE LIVE DETECTION

Model:
    hasil_yolov5/yolov5s_fire_smoke/weights/best.pt

Framework:
    YOLOv5 Darknet-style PyTorch repository

Kamera:
    Default index 1 (kamera eksternal)

Penggunaan:
    python live_prediksi.py
    python live_prediksi.py --source 0
    python live_prediksi.py --source 1
    python live_prediksi.py --source video.mp4
    python live_prediksi.py --source gambar.jpg

Kontrol:
    Q / ESC = Keluar
    S       = Simpan screenshot
    + / =   = Naikkan confidence
    - / _   = Turunkan confidence
"""

import argparse
import sys
import time
from pathlib import Path

import cv2
import torch
import numpy as np


# =========================================================
# 1. KONFIGURASI
# =========================================================

BASE_DIR = Path(__file__).resolve().parent

# Repository YOLOv5
YOLOV5_DIR = BASE_DIR / "yolov5"

# Model hasil training
MODEL_PATH = Path(
    r"D:\cadok\jalas\hasil_yolov5\yolov5s_fire_smoke\weights\best.pt"
)

# Kamera eksternal
CAMERA_INDEX = 0

# Confidence
CONF_THRESHOLD = 0.25

# IoU threshold
IOU_THRESHOLD = 0.45

# Ukuran input model
IMAGE_SIZE = 640

# Screenshot
SCREENSHOT_DIR = BASE_DIR / "hasil_live_yolov5"

WINDOW_NAME = "JALAS - YOLOv5 Fire Smoke Detection"


# =========================================================
# 2. IMPORT YOLOv5
# =========================================================

if not YOLOV5_DIR.exists():
    raise FileNotFoundError(
        f"Repository YOLOv5 tidak ditemukan: {YOLOV5_DIR}"
    )

sys.path.insert(0, str(YOLOV5_DIR))

from models.common import DetectMultiBackend
from utils.augmentations import letterbox
from utils.general import non_max_suppression, scale_boxes
from utils.torch_utils import select_device


# =========================================================
# 3. LOAD MODEL
# =========================================================

def load_model():

    if not MODEL_PATH.exists():
        raise FileNotFoundError(
            f"Model tidak ditemukan:\n{MODEL_PATH}"
        )

    print("=" * 60)
    print("JALAS - YOLOv5 FIRE & SMOKE DETECTION")
    print("=" * 60)

    # Pilih GPU atau CPU
    device = select_device(
        "0" if torch.cuda.is_available() else "cpu"
    )

    if torch.cuda.is_available():
        print("[INFO] GPU NVIDIA terdeteksi.")
        print("[INFO] GPU:", torch.cuda.get_device_name(0))
    else:
        print("[INFO] Menggunakan CPU.")

    print("[INFO] Memuat model YOLOv5...")

    model = DetectMultiBackend(
        str(MODEL_PATH),
        device=device,
        dnn=False,
        data=None,
        fp16=False
    )

    model.eval()
    model.warmup(
        imgsz=(1, 3, IMAGE_SIZE, IMAGE_SIZE)
    )

    print("[INFO] Model berhasil dimuat!")
    print("[INFO] Classes:", model.names)
    print("[INFO] Device:", device)

    return model, device


# =========================================================
# 4. NAMA KELAS
# =========================================================

def get_class_name(model, class_id):

    names = model.names

    if isinstance(names, dict):
        name = names.get(class_id, f"CLASS_{class_id}")
    else:
        name = (
            names[class_id]
            if class_id < len(names)
            else f"CLASS_{class_id}"
        )

    return str(name).upper()


# =========================================================
# 5. PREPROCESSING IMAGE
# =========================================================

def preprocess_frame(frame, device, model):

    image = letterbox(
        frame,
        IMAGE_SIZE,
        stride=model.stride,
        auto=model.pt
    )[0]

    # BGR ke RGB
    image = image[:, :, ::-1].transpose(2, 0, 1)

    image = np.ascontiguousarray(image)

    image = torch.from_numpy(image).to(device)

    image = image.float() / 255.0

    if image.ndimension() == 3:
        image = image.unsqueeze(0)

    return image


# =========================================================
# 6. PREDICTION
# =========================================================

def predict_frame(frame, model, device):

    image = preprocess_frame(
        frame,
        device,
        model
    )

    # Forward inference
    with torch.no_grad():

        prediction = model(image)

        prediction = non_max_suppression(
            prediction,
            CONF_THRESHOLD,
            IOU_THRESHOLD,
            classes=None,
            agnostic=False,
            max_det=300
        )

    detections = prediction[0]

    if detections is None or len(detections) == 0:
        return frame

    # Kembalikan koordinat ke ukuran gambar asli
    detections[:, :4] = scale_boxes(
        image.shape[2:],
        detections[:, :4],
        frame.shape
    ).round()

    # Draw bounding box
    for detection in detections:

        x1, y1, x2, y2 = (
            detection[:4].cpu().numpy().astype(int)
        )

        confidence = float(detection[4].item())

        class_id = int(detection[5].item())

        class_name = get_class_name(
            model,
            class_id
        )

        # Warna berdasarkan kelas
        if "FIRE" in class_name:
            color = (0, 0, 255)

        elif "SMOKE" in class_name:
            color = (255, 140, 0)

        else:
            color = (0, 255, 0)

        # Bounding box
        cv2.rectangle(
            frame,
            (x1, y1),
            (x2, y2),
            color,
            2
        )

        # Label
        label = f"{class_name} {confidence:.2f}"

        (text_width, text_height), baseline = (
            cv2.getTextSize(
                label,
                cv2.FONT_HERSHEY_SIMPLEX,
                0.6,
                2
            )
        )

        top = max(
            0,
            y1 - text_height - baseline - 6
        )

        cv2.rectangle(
            frame,
            (x1, top),
            (
                x1 + text_width + 6,
                top + text_height + baseline + 6
            ),
            color,
            -1
        )

        cv2.putText(
            frame,
            label,
            (x1 + 3, top + text_height + 2),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.6,
            (255, 255, 255),
            2,
            cv2.LINE_AA
        )

    return frame


# =========================================================
# 7. OPEN CAMERA / VIDEO
# =========================================================

def open_source(source):

    if isinstance(source, int):

        print(f"[INFO] Membuka kamera index {source}...")

        cap = cv2.VideoCapture(
            source,
            cv2.CAP_DSHOW
        )

    else:

        print(f"[INFO] Membuka video: {source}")

        cap = cv2.VideoCapture(source)

    if not cap.isOpened():

        cap.release()

        raise RuntimeError(
            f"Tidak dapat membuka sumber: {source}"
        )

    if isinstance(source, int):

        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)

    return cap


# =========================================================
# 8. LIVE PREDICTION
# =========================================================

def predict_live(model, device, source):

    global CONF_THRESHOLD

    cap = open_source(source)

    print("\n[INFO] Live detection aktif!")
    print("[INFO] Q / ESC : Keluar")
    print("[INFO] S       : Screenshot")
    print("[INFO] + / =   : Naikkan confidence")
    print("[INFO] - / _   : Turunkan confidence")

    fps_start_time = time.time()

    frame_count = 0
    fps = 0.0

    try:

        while True:

            success, frame = cap.read()

            if not success:
                print("[INFO] Frame tidak tersedia.")
                break

            # -------------------------------------
            # PREDICTION
            # -------------------------------------

            frame = predict_frame(
                frame,
                model,
                device
            )

            # -------------------------------------
            # FPS
            # -------------------------------------

            frame_count += 1

            elapsed = time.time() - fps_start_time

            if elapsed >= 1.0:

                fps = frame_count / elapsed

                frame_count = 0
                fps_start_time = time.time()

            # -------------------------------------
            # HUD
            # -------------------------------------

            cv2.rectangle(
                frame,
                (8, 8),
                (420, 115),
                (25, 25, 25),
                -1
            )

            cv2.putText(
                frame,
                f"JALAS YOLOv5 | FPS: {fps:.1f}",
                (18, 36),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.6,
                (255, 255, 255),
                2
            )

            cv2.putText(
                frame,
                f"Confidence: {CONF_THRESHOLD:.2f}",
                (18, 65),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                (0, 255, 255),
                2
            )

            cv2.putText(
                frame,
                f"Source: {source}",
                (18, 92),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.5,
                (255, 255, 255),
                1
            )

            # -------------------------------------
            # DISPLAY
            # -------------------------------------

            cv2.imshow(
                WINDOW_NAME,
                frame
            )

            key = cv2.waitKey(1) & 0xFF

            if key in (ord("q"), 27):
                break

            # Screenshot
            elif key == ord("s"):

                output = SCREENSHOT_DIR / (
                    f"hasil_{int(time.time())}.jpg"
                )

                cv2.imwrite(
                    str(output),
                    frame
                )

                print(f"[INFO] Screenshot: {output}")

            # Confidence naik
            elif key in (ord("+"), ord("=")):

                CONF_THRESHOLD = min(
                    0.95,
                    CONF_THRESHOLD + 0.05
                )

                print(
                    f"[INFO] Confidence: {CONF_THRESHOLD:.2f}"
                )

            # Confidence turun
            elif key in (ord("-"), ord("_")):

                CONF_THRESHOLD = max(
                    0.05,
                    CONF_THRESHOLD - 0.05
                )

                print(
                    f"[INFO] Confidence: {CONF_THRESHOLD:.2f}"
                )

    finally:

        cap.release()
        cv2.destroyAllWindows()

    print("[INFO] Live prediction dihentikan.")


# =========================================================
# 9. MAIN
# =========================================================

def main():

    parser = argparse.ArgumentParser(
        description="JALAS YOLOv5 Live Detection"
    )

    parser.add_argument(
        "--source",
        default=str(CAMERA_INDEX),
        help="Index kamera, video, atau gambar."
    )

    args = parser.parse_args()

    SCREENSHOT_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    model, device = load_model()

    source = (
        int(args.source)
        if args.source.isdigit()
        else args.source
    )

    image_extensions = {
        ".jpg",
        ".jpeg",
        ".png",
        ".bmp",
        ".webp"
    }

    # -----------------------------------------
    # MODE GAMBAR
    # -----------------------------------------

    if (
        isinstance(source, str)
        and Path(source).suffix.lower() in image_extensions
    ):

        image = cv2.imread(source)

        if image is None:
            raise RuntimeError(
                f"Gambar tidak dapat dibaca: {source}"
            )

        image = predict_frame(
            image,
            model,
            device
        )

        cv2.imshow(
            WINDOW_NAME,
            image
        )

        print("[INFO] Tekan Q atau ESC untuk keluar.")

        while True:

            if cv2.waitKey(0) & 0xFF in (ord("q"), 27):
                break

        cv2.destroyAllWindows()

    # -----------------------------------------
    # MODE KAMERA / VIDEO
    # -----------------------------------------

    else:

        predict_live(
            model,
            device,
            source
        )


# =========================================================
# 10. RUN
# =========================================================

if __name__ == "__main__":

    try:
        main()

    except KeyboardInterrupt:
        print("\n[INFO] Program dihentikan.")

    except Exception as error:
        print(f"\n[ERROR] {error}")
        raise
