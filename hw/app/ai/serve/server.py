"""SiteGate YOLO detection API with a single-GPU inference worker.

The worker serializes access to one model and optionally batches queued images.
Set FAKE_MODE=1 to exercise the HTTP contract without CUDA or model weights.
"""
import asyncio
import hmac
import json
import os
import queue
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

import cv2
import numpy as np
from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse

MODEL_PATH = os.environ.get("MODEL_PATH", "best.pt")
MODE = os.environ.get("MODE", "micro").lower()
FAKE_MODE = os.environ.get("FAKE_MODE", "0").lower() in {"1", "true", "yes"}
IMGSZ = int(os.environ.get("IMGSZ", "640"))
CONFIG_PATH = Path(os.environ.get("TRAIN_CONFIG", "~/hw/results/train/train-config.json")).expanduser()
MAX_WAIT_MS = float(os.environ.get("MAX_WAIT_MS", "5"))
MAX_UPLOAD_BYTES = int(os.environ.get("MAX_UPLOAD_MB", "5")) * 1024 * 1024
SERVER_ID = os.environ.get("SERVER_ID", "gpu0-8101")
API_KEY = os.environ.get("API_KEY", "")
FAKE_DELAY_MS = int(os.environ.get("FAKE_DELAY_MS", "0"))

if MODE not in {"single", "micro"}:
    raise SystemExit("MODE must be single or micro")
if not API_KEY:
    raise SystemExit("API_KEY is not set")
MAX_BATCH = 1 if MODE == "single" else int(os.environ.get("MAX_BATCH", "32"))
if MAX_BATCH < 1 or MAX_BATCH > 256:
    raise SystemExit("MAX_BATCH must be 1..256")


def load_config():
    try:
        config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        threshold = float(config["conf_threshold"])
        imgsz = int(config.get("image_size", config.get("imgsz", IMGSZ)))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise RuntimeError(f"cannot read conf_threshold from {CONFIG_PATH}: {exc}") from exc
    if not 0.10 <= threshold <= 0.90:
        raise RuntimeError("conf_threshold in train-config.json must be 0.10..0.90")
    if imgsz < 32:
        raise RuntimeError("image_size in train-config.json must be at least 32")
    return threshold, imgsz


CONF_THRESHOLD, IMGSZ = load_config()
COUNTED_CLASSES = {"Person": "P", "NO-Hardhat": "NH", "NO-Mask": "NM", "NO-Safety Vest": "NV"}


class Job:
    def __init__(self, image, loop):
        self.image, self.loop = image, loop
        self.future = loop.create_future()
        self.enqueued = time.perf_counter()


class InferenceWorker(threading.Thread):
    def __init__(self):
        super().__init__(name="inference-worker", daemon=True)
        self.jobs = queue.Queue()
        self.ready = threading.Event()
        self.error = None
        self.device = "fake" if FAKE_MODE else None
        self.model = None
        self.names = {}

    def _load(self):
        if FAKE_MODE:
            self.names = {}
            return
        import torch
        from ultralytics import YOLO
        self.device = "cuda:0" if torch.cuda.is_available() else "cpu"
        self.model = YOLO(MODEL_PATH)
        self.model.to(self.device)
        self.names = dict(self.model.names)
        dummy = np.zeros((IMGSZ, IMGSZ, 3), dtype=np.uint8)
        self.model.predict([dummy], imgsz=IMGSZ, conf=0.10, verbose=False)

    def _infer(self, jobs):
        if FAKE_MODE:
            if FAKE_DELAY_MS:
                time.sleep(FAKE_DELAY_MS / 1000)
            return [[] for _ in jobs]
        results = self.model.predict([j.image for j in jobs], imgsz=IMGSZ, conf=0.10, verbose=False)
        outs = []
        for result in results:
            boxes = result.boxes
            rows = []
            if boxes is not None and len(boxes):
                coords = boxes.xyxy.cpu().numpy()
                confs = boxes.conf.cpu().numpy()
                classes = boxes.cls.cpu().numpy().astype(int)
                for xyxy, confidence, class_id in zip(coords, confs, classes):
                    if float(confidence) < 0.10:
                        continue
                    name = self.names.get(int(class_id), str(int(class_id)))
                    rows.append({"cls": str(name), "conf": round(float(confidence), 4),
                                 "xyxy": [round(float(v), 1) for v in xyxy],
                                 "_conf_exact": float(confidence)})
            outs.append(rows)
        return outs

    def run(self):
        try:
            self._load()
        except Exception as exc:
            self.error = f"{type(exc).__name__}: {exc}"
            self.ready.set()
            return
        self.ready.set()
        while True:
            first = self.jobs.get()
            if first is None:
                return
            batch = [first]
            if MAX_BATCH > 1:
                deadline = time.perf_counter() + MAX_WAIT_MS / 1000
                while len(batch) < MAX_BATCH:
                    remaining = deadline - time.perf_counter()
                    try:
                        nxt = self.jobs.get(timeout=max(0, remaining)) if remaining > 0 else self.jobs.get_nowait()
                    except queue.Empty:
                        break
                    if nxt is None:
                        self.jobs.put(None)
                        break
                    batch.append(nxt)
            try:
                all_boxes = self._infer(batch)
                for job, boxes in zip(batch, all_boxes):
                    answer = {value: 0 for value in ("P", "NH", "NM", "NV")}
                    for box in boxes:
                        exact_confidence = box.pop("_conf_exact", box["conf"])
                        if exact_confidence >= CONF_THRESHOLD:
                            key = COUNTED_CLASSES.get(box["cls"])
                            if key:
                                answer[key] += 1
                    payload = {"raw": {"boxes": boxes, "conf_threshold": CONF_THRESHOLD, "imgsz": IMGSZ},
                               "answer": answer}
                    job.loop.call_soon_threadsafe(resolve, job.future, payload, None)
            except Exception as exc:
                for job in batch:
                    job.loop.call_soon_threadsafe(resolve, job.future, None, exc)


def resolve(future, value, error):
    if future.done():
        return
    if error:
        future.set_exception(error)
    else:
        future.set_result(value)


worker = InferenceWorker()


@asynccontextmanager
async def lifespan(_app):
    worker.start()
    await asyncio.to_thread(worker.ready.wait)
    if worker.error:
        raise RuntimeError(f"model startup failed: {worker.error}")
    yield
    worker.jobs.put(None)


app = FastAPI(title="SiteGate detection API", lifespan=lifespan)


def require_key(request: Request):
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(token.strip().encode(), API_KEY.encode()):
        raise HTTPException(401, "missing or invalid API key", headers={"WWW-Authenticate": "Bearer"})


@app.middleware("http")
async def authenticate_before_body(request: Request, call_next):
    if request.url.path.startswith("/v1/"):
        try:
            require_key(request)
        except HTTPException as exc:
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)
    return await call_next(request)


@app.get("/health")
async def health():
    ok = worker.ready.is_set() and worker.error is None and worker.is_alive()
    return JSONResponse({"status": "ready" if ok else "not_ready", "server": SERVER_ID,
                         "mode": "fake" if FAKE_MODE else MODE, "max_batch": MAX_BATCH,
                         "max_wait_ms": MAX_WAIT_MS if MAX_BATCH > 1 else 0, "imgsz": IMGSZ,
                         "conf_threshold": CONF_THRESHOLD, "device": worker.device,
                         "classes": list(worker.names.values()), "queue_len": worker.jobs.qsize()},
                        status_code=200 if ok else 503)


def decode_image(data):
    return cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)


@app.post("/v1/detect", dependencies=[Depends(require_key)])
async def detect(file: UploadFile = File(...)):
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "file too large")
    image = await asyncio.to_thread(decode_image, data) if data else None
    if image is None:
        raise HTTPException(400, "file is not a readable image")
    job = Job(image, asyncio.get_running_loop())
    worker.jobs.put(job)
    try:
        result = await job.future
    except Exception as exc:
        raise HTTPException(500, f"inference failed: {type(exc).__name__}") from exc
    return result
