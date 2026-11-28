import json
import os
import queue
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone


class SupabaseCameraLogger:
    """
    Mengirim hasil deteksi kamera YOLO ke tabel Supabase (`devices`, `camera_detections`, `alerts`)
    secara asynchronous (non-blocking) dengan cooldown agar tidak membebani inferensi kamera
    dan tidak spam database setiap frame.
    """

    def __init__(self):
        self.url = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
        service_role_key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
        anon_key = os.environ.get("SUPABASE_ANON_KEY", "").strip()
        self.api_key = service_role_key or anon_key

        self.detection_cooldown = max(
            1.0, float(os.environ.get("CAMERA_SUPABASE_COOLDOWN_SECONDS", "5"))
        )
        self.alert_cooldown = max(
            10.0, float(os.environ.get("CAMERA_ALERT_COOLDOWN_SECONDS", "60"))
        )

        self.enabled = bool(self.url and self.api_key)
        self._lock = threading.Lock()
        self._device_uuid_cache: dict[str, str] = {}
        self._last_detection_sent: dict[str, float] = {}
        self._last_alert_sent: dict[str, float] = {}

        self.total_saved = 0
        self.last_saved_at: str | None = None
        self.last_error: str | None = None

        self._queue: queue.Queue = queue.Queue(maxsize=30)
        self._worker = threading.Thread(target=self._worker_loop, daemon=True)
        if self.enabled:
            self._worker.start()
            print(f"[SUPABASE] Camera logger aktif -> {self.url}")
        else:
            print("[SUPABASE] Camera logger nonaktif (SUPABASE_URL / SUPABASE_ANON_KEY belum diset)")

    def _headers(self) -> dict[str, str]:
        return {
            "apikey": self.api_key,
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Prefer": "return=representation",
        }

    def _request(self, method: str, path: str, payload=None, params: dict | None = None):
        if not self.enabled:
            return None

        url = f"{self.url}/rest/v1/{path.lstrip('/')}"
        if params:
            url = f"{url}?{urllib.parse.urlencode(params)}"

        data = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")

        req = urllib.request.Request(url, data=data, headers=self._headers(), method=method)
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                raw = resp.read().decode("utf-8").strip()
                return json.loads(raw) if raw else []
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="ignore")
            err_msg = f"HTTP {exc.code} {method} /{path}: {body}"
            with self._lock:
                self.last_error = err_msg
            print(f"[SUPABASE ERROR] {err_msg}")
            return None
        except Exception as exc:
            err_msg = f"{method} /{path} gagal: {exc}"
            with self._lock:
                self.last_error = err_msg
            print(f"[SUPABASE ERROR] {err_msg}")
            return None

    def _device_name(self, camera_index: int) -> str:
        return f"JALAS-CAMERA-{camera_index}"

    def _resolve_device_uuid(self, camera_index: int) -> str | None:
        device_name = self._device_name(camera_index)
        with self._lock:
            cached = self._device_uuid_cache.get(device_name)
        if cached:
            return cached

        existing = self._request(
            "GET",
            "devices",
            params={"device_name": f"eq.{device_name}", "select": "id", "limit": "1"},
        )
        if isinstance(existing, list) and existing and existing[0].get("id"):
            uuid_val = str(existing[0]["id"])
            with self._lock:
                self._device_uuid_cache[device_name] = uuid_val
            return uuid_val

        now_iso = datetime.now(timezone.utc).isoformat()
        created = self._request(
            "POST",
            "devices",
            payload={
                "device_name": device_name,
                "device_type": "ai_camera",
                "location": "Area Pemantauan Utama",
                "status": "online",
                "last_seen": now_iso,
            },
        )
        if isinstance(created, list) and created and created[0].get("id"):
            uuid_val = str(created[0]["id"])
            with self._lock:
                self._device_uuid_cache[device_name] = uuid_val
            return uuid_val

        return None

    def _normalize_class_name(self, raw_name: str) -> str:
        lower = str(raw_name).lower()
        if "fire" in lower:
            return "fire"
        if "smoke" in lower:
            return "smoke"
        return "no_fire"

    def set_camera_status(self, camera_index: int, status: str) -> None:
        if not self.enabled:
            return
        normalized = "online" if status == "online" else "offline"
        try:
            self._queue.put_nowait(
                {"type": "device_status", "camera_index": camera_index, "status": normalized}
            )
        except queue.Full:
            pass

    def log_detections(self, camera_index: int, detections: list[dict]) -> None:
        """
        Ambil deteksi tertinggi per kelas (`fire` / `smoke`) dan antrekan ke Supabase
        jika cooldown sudah terpenuhi.
        """
        if not self.enabled or not detections:
            return

        now_ts = time.time()
        best_per_class: dict[str, dict] = {}

        for det in detections:
            cls = self._normalize_class_name(det.get("class_name", ""))
            if cls not in ("fire", "smoke"):
                continue

            conf = float(det.get("confidence", 0.0))
            if cls not in best_per_class or conf > float(best_per_class[cls].get("confidence", 0.0)):
                best_per_class[cls] = {
                    "class_name": cls,
                    "confidence": max(0.0, min(1.0, round(conf, 4))),
                    "bounding_box": det.get("bbox"),
                }

        for cls, item in best_per_class.items():
            with self._lock:
                last_sent = self._last_detection_sent.get(cls, 0.0)
                if (now_ts - last_sent) < self.detection_cooldown:
                    continue
                self._last_detection_sent[cls] = now_ts

            try:
                self._queue.put_nowait(
                    {
                        "type": "detection",
                        "camera_index": camera_index,
                        "detection": item,
                    }
                )
            except queue.Full:
                pass

    def _worker_loop(self) -> None:
        while True:
            job = self._queue.get()
            try:
                if job["type"] == "device_status":
                    self._handle_device_status(job["camera_index"], job["status"])
                elif job["type"] == "detection":
                    self._handle_detection(job["camera_index"], job["detection"])
            except Exception as exc:
                with self._lock:
                    self.last_error = str(exc)
                print(f"[SUPABASE ERROR] Worker exception: {exc}")
            finally:
                self._queue.task_done()

    def _handle_device_status(self, camera_index: int, status: str) -> None:
        device_uuid = self._resolve_device_uuid(camera_index)
        if not device_uuid:
            return
        self._request(
            "PATCH",
            "devices",
            params={"id": f"eq.{device_uuid}"},
            payload={
                "status": status,
                "last_seen": datetime.now(timezone.utc).isoformat(),
            },
        )

    def _handle_detection(self, camera_index: int, det: dict) -> None:
        device_uuid = self._resolve_device_uuid(camera_index)
        now_iso = datetime.now(timezone.utc).isoformat()

        if device_uuid:
            self._request(
                "PATCH",
                "devices",
                params={"id": f"eq.{device_uuid}"},
                payload={"status": "online", "last_seen": now_iso},
            )

        payload = {
            "device_id": device_uuid,
            "class_name": det["class_name"],
            "confidence": det["confidence"],
            "bounding_box": det.get("bounding_box"),
            "image_url": None,
        }

        inserted = self._request("POST", "camera_detections", payload=payload)
        if isinstance(inserted, list) and inserted:
            detection_id = inserted[0].get("id")
            with self._lock:
                self.total_saved += 1
                self.last_saved_at = datetime.now().strftime("%H:%M:%S")
                self.last_error = None
            print(
                f"[SUPABASE] Deteksi kamera tersimpan: {det['class_name']} "
                f"({int(det['confidence'] * 100)}%) [id={detection_id}]"
            )
            self._maybe_create_alert(det, detection_id)

    def _maybe_create_alert(self, det: dict, detection_id) -> None:
        cls = det["class_name"]
        now_ts = time.time()
        with self._lock:
            last_alert = self._last_alert_sent.get(cls, 0.0)
            if (now_ts - last_alert) < self.alert_cooldown:
                return
            self._last_alert_sent[cls] = now_ts

        pct = int(round(float(det["confidence"]) * 100))
        if cls == "fire":
            alert_type = "camera_fire"
            severity = "critical"
            message = f"Kamera AI mendeteksi nyala api (confidence {pct}%)!"
        else:
            alert_type = "camera_smoke"
            severity = "high"
            message = f"Kamera AI mendeteksi asap (confidence {pct}%)!"

        self._request(
            "POST",
            "alerts",
            payload={
                "camera_detection_id": detection_id,
                "alert_type": alert_type,
                "severity": severity,
                "message": message,
                "status": "active",
            },
        )

    def get_info(self) -> dict:
        with self._lock:
            return {
                "enabled": self.enabled,
                "total_saved": self.total_saved,
                "last_saved_at": self.last_saved_at,
                "last_error": self.last_error,
            }

