import os
from threading import Condition, Event, Thread


class ChairCamera:
    def __init__(self, weights):
        self.weights = weights
        self.changed = Condition()
        self.stop_event = Event()
        self.thread = None
        self.version = 0
        self.jpeg = None
        self.count = None
        self.message = "Kamera belum dihidupkan."
        self.model = None

    def status(self):
        with self.changed:
            return {"running": bool(self.thread and self.thread.is_alive() and not self.stop_event.is_set()),
                    "chairs": self.count, "message": self.message}

    def start(self):
        with self.changed:
            if self.thread and self.thread.is_alive():
                return
            self.stop_event.clear()
            self.message = "Sedang membuka kamera…"
            self.thread = Thread(target=self.capture, daemon=True)
            self.thread.start()

    def stop(self):
        with self.changed:
            self.stop_event.set()
            self.jpeg = self.count = None
            self.message = "Kamera dihentikan."
            self.changed.notify_all()
        if self.thread:
            self.thread.join(timeout=2)

    def capture(self):
        import cv2

        camera = None
        com = None
        com_initialized = False
        try:
            if os.name == "nt":
                from ctypes import windll
                com = windll.ole32
                com_initialized = com.CoInitializeEx(None, 2) in (0, 1)
            if not self.weights.is_file():
                raise RuntimeError("Fail best.pt tiada dalam folder PTA PROJEK.")
            camera, frame = self.open_camera(cv2)
            while not self.stop_event.is_set():
                if self.is_dark(cv2, frame):
                    with self.changed:
                        self.jpeg = self.count = None
                        self.message = "Kamera menghantar imej gelap. Buka penutup lensa dan pastikan kawasan terang."
                        self.changed.notify_all()
                    if self.stop_event.wait(0.15):
                        break
                else:
                    self.publish_detection(cv2, frame)
                if self.stop_event.is_set():
                    break
                ok, frame = camera.read()
                if not ok or frame is None:
                    raise RuntimeError("Kamera tidak dapat membaca video.")
        except Exception as error:
            with self.changed:
                if not self.stop_event.is_set():
                    self.message = str(error)
        finally:
            if camera is not None:
                camera.release()
            if com_initialized:
                com.CoUninitialize()
            with self.changed:
                self.jpeg = self.count = None
                self.stop_event.set()
                self.changed.notify_all()

    @staticmethod
    def is_dark(cv2, frame):
        sample = cv2.resize(frame, (64, 48), interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(sample, cv2.COLOR_BGR2GRAY)
        return cv2.countNonZero(cv2.compare(gray, 8, cv2.CMP_GT)) < gray.size * 0.05

    def open_camera(self, cv2):
        selected = os.environ.get("PTA_CAMERA_INDEX")
        indices = (int(selected),) if selected is not None else (0, 1, 2)
        backends = (cv2.CAP_DSHOW, cv2.CAP_MSMF) if os.name == "nt" else (cv2.CAP_ANY,)
        dark_source = None
        for index in indices:
            for backend in backends:
                if self.stop_event.is_set():
                    raise RuntimeError("Kamera dihentikan.")
                candidate = cv2.VideoCapture(index, backend)
                found = False
                try:
                    if not candidate.isOpened():
                        continue
                    for _ in range(4):
                        if self.stop_event.is_set():
                            raise RuntimeError("Kamera dihentikan.")
                        ok, frame = candidate.read()
                        if not ok or frame is None:
                            break
                        if not self.is_dark(cv2, frame):
                            found = True
                            return candidate, frame
                        if dark_source is None:
                            dark_source = (index, backend)
                except cv2.error:
                    continue
                finally:
                    if not found:
                        candidate.release()
        if dark_source is not None and not self.stop_event.is_set():
            camera = cv2.VideoCapture(*dark_source)
            try:
                ok, frame = camera.read()
                if ok and frame is not None:
                    return camera, frame
            except cv2.error:
                pass
            camera.release()
        raise RuntimeError("Tiada kamera yang boleh dibaca. Tutup aplikasi kamera lain dan semak kebenaran kamera Windows.")

    def publish_detection(self, cv2, frame):
        if self.model is None:
            with self.changed:
                self.message = "Kamera dibuka. Sedang memuatkan model kerusi…"
            from ultralytics import YOLO
            self.model = YOLO(str(self.weights))
        if self.stop_event.is_set():
            return
        result = self.model.predict(frame, imgsz=320, conf=0.25, verbose=False)[0]
        ok, jpeg = cv2.imencode(".jpg", result.plot(), [cv2.IMWRITE_JPEG_QUALITY, 80])
        if ok:
            with self.changed:
                if self.stop_event.is_set():
                    return
                self.jpeg, self.count = jpeg.tobytes(), len(result.boxes)
                self.version += 1
                self.message = "Kamera sedang bersiaran."
                self.changed.notify_all()

    def frames(self):
        version = -1
        while True:
            with self.changed:
                self.changed.wait_for(
                    lambda: self.stop_event.is_set() or (self.jpeg is not None and self.version != version),
                    timeout=15,
                )
                if self.stop_event.is_set() or self.jpeg is None or self.version == version:
                    return
                frame, version = self.jpeg, self.version
            yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + frame + b"\r\n"

