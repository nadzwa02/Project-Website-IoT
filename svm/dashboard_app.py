"""Dashboard Web Standalone untuk Visualisasi Tahap Preprocessing & Deteksi SVM (JALAS)."""

import os

# Matikan hardware transform MSMF agar kamera USB Windows cepat terbuka & tidak layar hitam
os.environ["OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS"] = "0"

import base64
import glob
import threading
import time
from datetime import datetime
from pathlib import Path

import cv2
import joblib
import numpy as np
from flask import Flask, Response, jsonify, render_template, request
from skimage.exposure import rescale_intensity
from skimage.feature import hog

from config import CLASSES, DATASET_DIR, IMG_SIZE, MODEL_PATH
from features import extract_features_from_array

app = Flask(__name__)

FIRE_ID = CLASSES.index("fire")
SMOKE_ID = CLASSES.index("smoke")
COL_FIRE = (0, 69, 255)    # BGR oranye
COL_SMOKE = (255, 140, 0)  # BGR biru

_loaded_model = None
if MODEL_PATH.exists():
    try:
        bundle = joblib.load(MODEL_PATH)
        _loaded_model = bundle["model"] if isinstance(bundle, dict) else bundle
        print(f"[SVM DASHBOARD] Model berhasil dimuat: {MODEL_PATH}")
    except Exception as exc:
        print(f"[SVM DASHBOARD] Gagal memuat model {MODEL_PATH}: {exc}")
else:
    print(f"[SVM DASHBOARD] Model {MODEL_PATH} belum ditemukan. Mode visualisasi preprocessing tetap aktif.")


def _softmax(x: np.ndarray) -> np.ndarray:
    e = np.exp(x - np.max(x))
    return e / e.sum()


def _to_base64_png(img: np.ndarray) -> str:
    ok, buf = cv2.imencode(".png", img)
    if not ok:
        raise RuntimeError("Gagal mengonversi citra ke PNG.")
    return "data:image/png;base64," + base64.b64encode(buf.tobytes()).decode("ascii")


def _get_candidates(mask: np.ndarray, min_area: int) -> list[np.ndarray]:
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    return [c for c in cnts if cv2.contourArea(c) >= min_area]


def _make_sample_image() -> tuple[np.ndarray, str]:
    """Ambil gambar contoh dari dataset_fire jika ada, atau buat gambar simulasi api+asap."""
    for pattern in (
        str(DATASET_DIR / "test" / "images" / "*"),
        str(DATASET_DIR / "train" / "images" / "*"),
    ):
        files = glob.glob(pattern)
        if files:
            img = cv2.imread(files[0])
            if img is not None:
                return img, Path(files[0]).name

    # Gambar simulasi 640x420 (langit/hutan gelap + gumpalan asap abu-abu + nyala api oranye/kuning)
    h, w = 420, 640
    img = np.zeros((h, w, 3), dtype=np.uint8)
    # Latar belakang hutan hijau tua gelap
    img[:, :] = (32, 48, 28)
    cv2.rectangle(img, (0, 290), (w, h), (22, 34, 20), -1)

    # Simulasi gumpalan asap abu-abu di bagian atas-tengah
    smoke_layer = img.copy()
    for (cx, cy, rx, ry) in [(310, 140, 110, 65), (365, 110, 90, 55), (260, 175, 85, 50)]:
        cv2.ellipse(smoke_layer, (cx, cy), (rx, ry), 0, 0, 360, (175, 178, 180), -1)
    smoke_layer = cv2.GaussianBlur(smoke_layer, (51, 51), 0)
    img = cv2.addWeighted(img, 0.35, smoke_layer, 0.65, 0)

    # Simulasi nyala api merah-oranye-kuning di bagian bawah-tengah
    fire_outer = np.array([[265, 340], [295, 225], [325, 265], [350, 205], [385, 340]], np.int32)
    fire_mid = np.array([[285, 340], [312, 250], [335, 280], [352, 235], [370, 340]], np.int32)
    fire_core = np.array([[305, 340], [322, 282], [342, 275], [354, 340]], np.int32)
    cv2.fillPoly(img, [fire_outer], (0, 65, 255))     # BGR merah-oranye
    cv2.fillPoly(img, [fire_mid], (0, 155, 255))      # BGR oranye terang
    cv2.fillPoly(img, [fire_core], (90, 245, 255))    # BGR kuning terang
    img = cv2.GaussianBlur(img, (5, 5), 0)

    return img, "simulasi_api_asap.png"


def run_preprocessing_pipeline(
    img: np.ndarray,
    fire_min_area: int = 300,
    smoke_min_area: int = 3000,
    pad: int = 10,
    conf_thr: float = 0.5,
) -> dict:
    """Jalankan seluruh tahap preprocessing klasifikasi (HOG+HSV) & lokalisasi (HSV+Morfologi+Canny+SVM)."""
    t0 = time.perf_counter()
    orig_h, orig_w = img.shape[:2]

    # ==========================================================
    # TAHAP A: PREPROCESSING KLASIFIKASI SVM (features.py)
    # ==========================================================
    resized = cv2.resize(img, IMG_SIZE)
    gray_128 = cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY)

    hog_feat, hog_image = hog(
        gray_128,
        orientations=9,
        pixels_per_cell=(16, 16),
        cells_per_block=(2, 2),
        visualize=True,
    )
    hog_vis = rescale_intensity(hog_image, in_range=(0, max(float(hog_image.max()), 1e-6)))
    hog_vis_u8 = np.clip(hog_vis * 255, 0, 255).astype(np.uint8)
    hog_vis_color = cv2.applyColorMap(hog_vis_u8, cv2.COLORMAP_INFERNO)

    hsv_128 = cv2.cvtColor(resized, cv2.COLOR_BGR2HSV)
    hist_3d = cv2.calcHist([hsv_128], [0, 1, 2], None, [8, 8, 8], [0, 180, 0, 256, 0, 256])
    hist_norm = cv2.normalize(hist_3d, hist_3d).flatten()

    # Distribusi ringkas 1D (Hue 18 bin, Sat 16 bin, Val 16 bin) untuk grafik UI
    h_bins = cv2.calcHist([hsv_128], [0], None, [18], [0, 180]).flatten()
    s_bins = cv2.calcHist([hsv_128], [1], None, [16], [0, 256]).flatten()
    v_bins = cv2.calcHist([hsv_128], [2], None, [16], [0, 256]).flatten()
    h_bins = (h_bins / max(float(h_bins.max()), 1.0)).round(3).tolist()
    s_bins = (s_bins / max(float(s_bins.max()), 1.0)).round(3).tolist()
    v_bins = (v_bins / max(float(v_bins.max()), 1.0)).round(3).tolist()

    feature_vector = np.concatenate([hog_feat, hist_norm])

    # ==========================================================
    # TAHAP B: PREPROCESSING LOKALISASI KANDIDAT (detect.py)
    # ==========================================================
    hsv_full = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    gray_full = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

    # 1. Mask Api (HSV + Morfologi Open/Close)
    k5 = np.ones((5, 5), np.uint8)
    fire_mask_raw = cv2.inRange(hsv_full, (0, 120, 150), (35, 255, 255))
    fire_mask = cv2.morphologyEx(fire_mask_raw, cv2.MORPH_OPEN, k5)
    fire_mask = cv2.morphologyEx(fire_mask, cv2.MORPH_CLOSE, k5, iterations=2)

    # 2. Mask Asap (HSV + Gaussian Blur + Threshold + Morfologi Open/Close)
    smoke_mask_raw = cv2.inRange(hsv_full, (0, 0, 90), (180, 70, 235))
    smoke_blur = cv2.GaussianBlur(smoke_mask_raw, (15, 15), 0)
    _, smoke_mask = cv2.threshold(smoke_blur, 127, 255, cv2.THRESH_BINARY)
    k15 = np.ones((15, 15), np.uint8)
    smoke_mask = cv2.morphologyEx(smoke_mask, cv2.MORPH_OPEN, k15)
    smoke_mask = cv2.morphologyEx(smoke_mask, cv2.MORPH_CLOSE, k15, iterations=2)

    # 3. Canny Edge + Overlay gabungan kandidat
    edges = cv2.Canny(gray_full, 100, 200)
    prep_overlay = cv2.cvtColor(edges, cv2.COLOR_GRAY2BGR)
    prep_overlay[edges > 0] = (200, 200, 0)
    prep_overlay[smoke_mask > 0] = (200, 120, 60)
    prep_overlay[fire_mask > 0] = (0, 165, 255)

    # 4. Kontur Kandidat + Verifikasi SVM (jika fire_svm.joblib tersedia)
    fire_candidates = _get_candidates(fire_mask, fire_min_area)
    smoke_candidates = _get_candidates(smoke_mask, smoke_min_area)

    seg = np.zeros((orig_h, orig_w, 3), dtype=np.uint8)
    result = img.copy()

    scene_label = None
    scene_probs = None
    detections = []
    n_fire = 0
    n_smoke = 0

    if _loaded_model is not None:
        raw_scene_probs = _softmax(_loaded_model.decision_function(feature_vector.reshape(1, -1))[0])
        scene_label = CLASSES[int(np.argmax(raw_scene_probs))]
        scene_probs = {CLASSES[i]: round(float(raw_scene_probs[i]) * 100, 1) for i in range(len(CLASSES))}

        def verify(c, target_id, color, name):
            x, y, bw, bh = cv2.boundingRect(c)
            x0, y0 = max(x - pad, 0), max(y - pad, 0)
            x1, y1 = min(x + bw + pad, orig_w), min(y + bh + pad, orig_h)
            feat = extract_features_from_array(img[y0:y1, x0:x1]).reshape(1, -1)
            probs = _softmax(_loaded_model.decision_function(feat)[0])
            pred_id = int(np.argmax(probs))
            conf = float(probs[target_id])
            passed = pred_id == target_id and conf >= conf_thr
            detections.append({
                "type": name,
                "area": int(cv2.contourArea(c)),
                "bbox": [int(x), int(y), int(bw), int(bh)],
                "confidence": round(conf * 100, 1),
                "verified": passed,
            })
            if passed:
                cv2.drawContours(seg, [c], -1, color, -1)
                cv2.rectangle(result, (x, y), (x + bw, y + bh), color, 2)
                cv2.putText(
                    result,
                    f"{name}: {conf * 100:.1f}%",
                    (x, max(y - 6, 16)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.6,
                    color,
                    2,
                )
            return passed

        for c in fire_candidates:
            n_fire += int(verify(c, FIRE_ID, COL_FIRE, "FIRE"))
        if scene_label in ("smoke", "fire"):
            for c in smoke_candidates:
                n_smoke += int(verify(c, SMOKE_ID, COL_SMOKE, "SMOKE"))

        if n_fire:
            status = "FIRE DETECTED"
        elif n_smoke:
            status = "SMOKE DETECTED"
        else:
            status = "NO FIRE"
    else:
        # Mode preview preprocessing: gambar semua kontur kandidat yang lolos filter luas
        for c in fire_candidates:
            x, y, bw, bh = cv2.boundingRect(c)
            n_fire += 1
            cv2.drawContours(seg, [c], -1, COL_FIRE, -1)
            cv2.rectangle(result, (x, y), (x + bw, y + bh), COL_FIRE, 2)
            cv2.putText(result, "KANDIDAT API", (x, max(y - 6, 16)), cv2.FONT_HERSHEY_SIMPLEX, 0.55, COL_FIRE, 2)
            detections.append({
                "type": "FIRE (Kandidat HSV)",
                "area": int(cv2.contourArea(c)),
                "bbox": [int(x), int(y), int(bw), int(bh)],
                "confidence": None,
                "verified": None,
            })

        for c in smoke_candidates:
            x, y, bw, bh = cv2.boundingRect(c)
            n_smoke += 1
            cv2.drawContours(seg, [c], -1, COL_SMOKE, -1)
            cv2.rectangle(result, (x, y), (x + bw, y + bh), COL_SMOKE, 2)
            cv2.putText(result, "KANDIDAT ASAP", (x, max(y - 6, 16)), cv2.FONT_HERSHEY_SIMPLEX, 0.55, COL_SMOKE, 2)
            detections.append({
                "type": "SMOKE (Kandidat HSV)",
                "area": int(cv2.contourArea(c)),
                "bbox": [int(x), int(y), int(bw), int(bh)],
                "confidence": None,
                "verified": None,
            })

        status = (
            f"KANDIDAT ({n_fire} API, {n_smoke} ASAP)"
            if (n_fire or n_smoke)
            else "TIDAK ADA KANDIDAT"
        )

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)

    return {
        "success": True,
        "model_loaded": _loaded_model is not None,
        "status": status,
        "scene": scene_label,
        "scene_probs": scene_probs,
        "elapsed_ms": elapsed_ms,
        "stats": {
            "original_size": f"{orig_w} × {orig_h} px",
            "resize_size": f"{IMG_SIZE[0]} × {IMG_SIZE[1]} px",
            "hog_dim": int(hog_feat.shape[0]),
            "hsv_dim": int(hist_norm.shape[0]),
            "total_features": int(feature_vector.shape[0]),
            "fire_pixels": int(np.count_nonzero(fire_mask)),
            "smoke_pixels": int(np.count_nonzero(smoke_mask)),
            "fire_candidates": len(fire_candidates),
            "smoke_candidates": len(smoke_candidates),
            "n_fire": n_fire,
            "n_smoke": n_smoke,
        },
        "histograms": {
            "hue": h_bins,
            "sat": s_bins,
            "val": v_bins,
        },
        "detections": detections,
        "stages": {
            "original": _to_base64_png(img),
            "resized": _to_base64_png(resized),
            "grayscale": _to_base64_png(gray_128),
            "hog": _to_base64_png(hog_vis_color),
            "hsv": _to_base64_png(hsv_128),
            "fire_mask": _to_base64_png(fire_mask),
            "smoke_mask": _to_base64_png(smoke_mask),
            "canny_overlay": _to_base64_png(prep_overlay),
            "segmented": _to_base64_png(seg),
            "result": _to_base64_png(result),
        },
    }


@app.route("/", methods=["GET"])
def index():
    return render_template("index.html", model_loaded=_loaded_model is not None)


class LiveSvmStream:
    """Mengelola live streaming webcam + deteksi HSV/Morfologi/Canny & verifikasi SVM secara real-time."""

    def __init__(self):
        self.lock = threading.Lock()
        self.frame_cond = threading.Condition(self.lock)

        self.running = False
        self.camera_index = 0
        self.conf_thr = 0.5
        self.view_mode = "result"  # result | overlay | fire_mask | smoke_mask | segmented

        self.cap = None
        self.raw_frame = None
        self.jpeg_bytes = None
        self.frame_id = 0

        self.status = "OFFLINE"
        self.n_fire = 0
        self.n_smoke = 0
        self.fps = 0.0
        self.updated_at = None
        self.error_message = None
        self._thread = None

    def _open_camera(self, index: int):
        candidates = [
            (index, cv2.CAP_DSHOW),
            (index, cv2.CAP_MSMF),
            (index, cv2.CAP_ANY),
        ]
        alt = 0 if index != 0 else 1
        candidates.extend([(alt, cv2.CAP_DSHOW), (alt, cv2.CAP_MSMF)])

        for idx, backend in candidates:
            cap = cv2.VideoCapture(idx, backend)
            if not cap or not cap.isOpened():
                if cap:
                    cap.release()
                continue
            if backend == cv2.CAP_DSHOW:
                cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            cap.set(cv2.CAP_PROP_FPS, 30)

            valid = None
            for _ in range(10):
                ok, frame = cap.read()
                if ok and frame is not None and frame.size > 0:
                    valid = frame
                    if float(np.mean(frame)) > 5.0:
                        break
                time.sleep(0.01)

            if valid is not None:
                return cap, valid
            cap.release()

        return None, None

    def _process_frame(self, img: np.ndarray, conf_thr: float, view_mode: str):
        h, w = img.shape[:2]
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

        k5 = np.ones((5, 5), np.uint8)
        fire_mask = cv2.inRange(hsv, (0, 120, 150), (35, 255, 255))
        fire_mask = cv2.morphologyEx(fire_mask, cv2.MORPH_OPEN, k5)
        fire_mask = cv2.morphologyEx(fire_mask, cv2.MORPH_CLOSE, k5, iterations=2)

        smoke_mask = cv2.inRange(hsv, (0, 0, 90), (180, 70, 235))
        smoke_mask = cv2.GaussianBlur(smoke_mask, (15, 15), 0)
        _, smoke_mask = cv2.threshold(smoke_mask, 127, 255, cv2.THRESH_BINARY)
        k15 = np.ones((15, 15), np.uint8)
        smoke_mask = cv2.morphologyEx(smoke_mask, cv2.MORPH_OPEN, k15)
        smoke_mask = cv2.morphologyEx(smoke_mask, cv2.MORPH_CLOSE, k15, iterations=2)

        fire_candidates = _get_candidates(fire_mask, 300)
        smoke_candidates = _get_candidates(smoke_mask, 3000)

        seg = np.zeros((h, w, 3), dtype=np.uint8)
        result = img.copy()
        n_fire = 0
        n_smoke = 0
        pad = 10

        if _loaded_model is not None:
            for c in fire_candidates:
                x, y, bw, bh = cv2.boundingRect(c)
                x0, y0 = max(x - pad, 0), max(y - pad, 0)
                x1, y1 = min(x + bw + pad, w), min(y + bh + pad, h)
                feat = extract_features_from_array(img[y0:y1, x0:x1]).reshape(1, -1)
                probs = _softmax(_loaded_model.decision_function(feat)[0])
                if int(np.argmax(probs)) == FIRE_ID and float(probs[FIRE_ID]) >= conf_thr:
                    n_fire += 1
                    cv2.drawContours(seg, [c], -1, COL_FIRE, -1)
                    cv2.rectangle(result, (x, y), (x + bw, y + bh), COL_FIRE, 2)
                    cv2.putText(
                        result, f"FIRE {probs[FIRE_ID]*100:.0f}%", (x, max(y - 6, 16)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.55, COL_FIRE, 2,
                    )

            for c in smoke_candidates:
                x, y, bw, bh = cv2.boundingRect(c)
                x0, y0 = max(x - pad, 0), max(y - pad, 0)
                x1, y1 = min(x + bw + pad, w), min(y + bh + pad, h)
                feat = extract_features_from_array(img[y0:y1, x0:x1]).reshape(1, -1)
                probs = _softmax(_loaded_model.decision_function(feat)[0])
                if int(np.argmax(probs)) == SMOKE_ID and float(probs[SMOKE_ID]) >= conf_thr:
                    n_smoke += 1
                    cv2.drawContours(seg, [c], -1, COL_SMOKE, -1)
                    cv2.rectangle(result, (x, y), (x + bw, y + bh), COL_SMOKE, 2)
                    cv2.putText(
                        result, f"SMOKE {probs[SMOKE_ID]*100:.0f}%", (x, max(y - 6, 16)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.55, COL_SMOKE, 2,
                    )

            status = "FIRE DETECTED" if n_fire else ("SMOKE DETECTED" if n_smoke else "NO FIRE")
        else:
            for c in fire_candidates:
                x, y, bw, bh = cv2.boundingRect(c)
                n_fire += 1
                cv2.drawContours(seg, [c], -1, COL_FIRE, -1)
                cv2.rectangle(result, (x, y), (x + bw, y + bh), COL_FIRE, 2)
                cv2.putText(result, "KANDIDAT API", (x, max(y - 6, 16)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, COL_FIRE, 2)
            for c in smoke_candidates:
                x, y, bw, bh = cv2.boundingRect(c)
                n_smoke += 1
                cv2.drawContours(seg, [c], -1, COL_SMOKE, -1)
                cv2.rectangle(result, (x, y), (x + bw, y + bh), COL_SMOKE, 2)
                cv2.putText(result, "KANDIDAT ASAP", (x, max(y - 6, 16)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, COL_SMOKE, 2)
            status = f"KANDIDAT ({n_fire} API, {n_smoke} ASAP)" if (n_fire or n_smoke) else "AMAN"

        if view_mode == "fire_mask":
            display = cv2.cvtColor(fire_mask, cv2.COLOR_GRAY2BGR)
        elif view_mode == "smoke_mask":
            display = cv2.cvtColor(smoke_mask, cv2.COLOR_GRAY2BGR)
        elif view_mode == "segmented":
            display = seg
        elif view_mode == "overlay":
            edges = cv2.Canny(gray, 100, 200)
            display = cv2.cvtColor(edges, cv2.COLOR_GRAY2BGR)
            display[edges > 0] = (200, 200, 0)
            display[smoke_mask > 0] = (200, 120, 60)
            display[fire_mask > 0] = (0, 165, 255)
        else:
            display = result

        badge_color = (0, 34, 220) if n_fire else ((200, 110, 0) if n_smoke else (30, 150, 60))
        cv2.rectangle(display, (8, 8), (330, 36), (13, 35, 24), -1)
        cv2.putText(
            display,
            f"SVM LIVE | {status}",
            (16, 27),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (250, 204, 21) if (n_fire or n_smoke) else (187, 247, 208),
            2,
            cv2.LINE_AA,
        )
        cv2.circle(display, (315, 22), 6, badge_color, -1)

        return display, status, n_fire, n_smoke

    def start(self, camera_index: int = 0, conf_thr: float = 0.5, view_mode: str = "result"):
        self.stop()
        cap, first_frame = self._open_camera(camera_index)
        if cap is None or first_frame is None:
            msg = f"Tidak dapat membuka Kamera {camera_index}. Pastikan kamera tidak sedang dipakai aplikasi lain."
            with self.lock:
                self.error_message = msg
            return False, msg

        display, status, n_fire, n_smoke = self._process_frame(first_frame, conf_thr, view_mode)
        ok, buf = cv2.imencode(".jpg", display, [int(cv2.IMWRITE_JPEG_QUALITY), 78])

        with self.lock:
            self.cap = cap
            self.camera_index = camera_index
            self.conf_thr = conf_thr
            self.view_mode = view_mode
            self.running = True
            self.error_message = None
            self.raw_frame = first_frame.copy()
            self.status = status
            self.n_fire = n_fire
            self.n_smoke = n_smoke
            self.updated_at = datetime.now().strftime("%H:%M:%S")
            if ok:
                self.jpeg_bytes = buf.tobytes()
                self.frame_id += 1

        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return True, f"Live SVM Kamera {camera_index} aktif"

    def stop(self):
        with self.lock:
            self.running = False
            self.frame_cond.notify_all()

        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.5)

        with self.lock:
            if self.cap is not None:
                try:
                    self.cap.release()
                except Exception:
                    pass
                self.cap = None
            self.raw_frame = None
            self.jpeg_bytes = None
            self.status = "OFFLINE"
            self.n_fire = 0
            self.n_smoke = 0
            self.fps = 0.0

    def update_config(self, conf_thr: float | None = None, view_mode: str | None = None):
        with self.lock:
            if conf_thr is not None:
                self.conf_thr = conf_thr
            if view_mode in ("result", "overlay", "fire_mask", "smoke_mask", "segmented"):
                self.view_mode = view_mode

    def _loop(self):
        while True:
            t_start = time.perf_counter()
            with self.lock:
                if not self.running or self.cap is None:
                    break
                cap = self.cap
                conf_thr = self.conf_thr
                view_mode = self.view_mode

            ok, frame = cap.read()
            if not ok or frame is None:
                time.sleep(0.02)
                continue

            try:
                display, status, n_fire, n_smoke = self._process_frame(frame, conf_thr, view_mode)
                enc_ok, buf = cv2.imencode(".jpg", display, [int(cv2.IMWRITE_JPEG_QUALITY), 78])
                dt = max(time.perf_counter() - t_start, 1e-3)

                with self.frame_cond:
                    self.raw_frame = frame.copy()
                    self.status = status
                    self.n_fire = n_fire
                    self.n_smoke = n_smoke
                    self.fps = round(1.0 / dt, 1)
                    self.updated_at = datetime.now().strftime("%H:%M:%S")
                    if enc_ok:
                        self.jpeg_bytes = buf.tobytes()
                        self.frame_id += 1
                        self.frame_cond.notify_all()
            except Exception as exc:
                with self.lock:
                    self.error_message = str(exc)
            time.sleep(0.01)

    def get_snapshot(self):
        with self.lock:
            return self.raw_frame.copy() if self.raw_frame is not None else None

    def get_status(self) -> dict:
        with self.lock:
            return {
                "success": True,
                "running": self.running,
                "camera_index": self.camera_index,
                "view_mode": self.view_mode,
                "conf_thr": self.conf_thr,
                "status": self.status if self.running else "OFFLINE",
                "n_fire": self.n_fire,
                "n_smoke": self.n_smoke,
                "fps": self.fps,
                "updated_at": self.updated_at,
                "error": self.error_message,
            }

    def generate_mjpeg(self):
        last_id = -1
        while True:
            with self.frame_cond:
                while self.running and (self.jpeg_bytes is None or self.frame_id == last_id):
                    self.frame_cond.wait(timeout=1.0)
                if not self.running or self.jpeg_bytes is None:
                    break
                frame_bytes = self.jpeg_bytes
                last_id = self.frame_id

            yield (
                b"--frame\r\n"
                b"Content-Type: image/jpeg\r\n\r\n" + frame_bytes + b"\r\n"
            )


live_stream = LiveSvmStream()


@app.route("/api/live/start", methods=["POST"])
def live_start():
    payload = request.get_json(silent=True) or {}
    camera_index = int(payload.get("camera_index", 0))
    conf_thr = float(payload.get("conf_thr", 0.5))
    view_mode = str(payload.get("view_mode", "result"))
    ok, msg = live_stream.start(camera_index=camera_index, conf_thr=conf_thr, view_mode=view_mode)
    data = live_stream.get_status()
    data["success"] = ok
    data["message"] = msg
    return jsonify(data), (200 if ok else 400)


@app.route("/api/live/stop", methods=["POST"])
def live_stop():
    live_stream.stop()
    data = live_stream.get_status()
    data["message"] = "Live kamera dihentikan."
    return jsonify(data)


@app.route("/api/live/config", methods=["POST"])
def live_config():
    payload = request.get_json(silent=True) or {}
    conf_thr = float(payload["conf_thr"]) if "conf_thr" in payload else None
    view_mode = str(payload["view_mode"]) if "view_mode" in payload else None
    live_stream.update_config(conf_thr=conf_thr, view_mode=view_mode)
    return jsonify(live_stream.get_status())


@app.route("/api/live/status", methods=["GET"])
def live_status():
    return jsonify(live_stream.get_status())


@app.route("/api/live/stream", methods=["GET"])
def live_mjpeg():
    if not live_stream.running:
        return jsonify({"success": False, "message": "Live kamera belum aktif."}), 404
    resp = Response(
        live_stream.generate_mjpeg(),
        mimetype="multipart/x-mixed-replace; boundary=frame",
    )
    resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    resp.headers["Pragma"] = "no-cache"
    resp.headers["Expires"] = "0"
    return resp


@app.route("/api/live/snapshot", methods=["POST"])
def live_snapshot():
    frame = live_stream.get_snapshot()
    if frame is None:
        return jsonify({"success": False, "message": "Live kamera belum aktif atau frame belum tersedia."}), 400
    payload = run_preprocessing_pipeline(frame, conf_thr=live_stream.conf_thr)
    payload["filename"] = f"live_cam_{live_stream.camera_index}_{datetime.now().strftime('%H%M%S')}.png"
    return jsonify(payload)


@app.route("/api/sample", methods=["GET"])
def sample():
    conf_thr = request.args.get("conf_thr", default=0.5, type=float)
    img, filename = _make_sample_image()
    payload = run_preprocessing_pipeline(img, conf_thr=conf_thr)
    payload["filename"] = filename
    return jsonify(payload)


@app.route("/api/preprocess", methods=["POST"])
def preprocess():
    if "image" not in request.files:
        return jsonify({"success": False, "message": "File gambar tidak ditemukan."}), 400

    file = request.files["image"]
    raw_bytes = file.read()
    arr = np.frombuffer(raw_bytes, np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        return jsonify({"success": False, "message": "File gambar tidak dapat dibaca."}), 400

    conf_thr = request.form.get("conf_thr", default=0.5, type=float)
    fire_min_area = request.form.get("fire_min_area", default=300, type=int)
    smoke_min_area = request.form.get("smoke_min_area", default=3000, type=int)

    payload = run_preprocessing_pipeline(
        img,
        fire_min_area=fire_min_area,
        smoke_min_area=smoke_min_area,
        conf_thr=conf_thr,
    )
    payload["filename"] = file.filename or "uploaded_image.png"
    return jsonify(payload)


if __name__ == "__main__":
    print("==========================================")
    print("JALAS SVM PREPROCESSING DASHBOARD")
    print("Buka di browser: http://127.0.0.1:5050")
    print("==========================================")
    app.run(host="127.0.0.1", port=5050, debug=False, threaded=True)

