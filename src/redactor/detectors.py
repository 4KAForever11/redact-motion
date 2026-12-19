import hashlib, json, os, io, zipfile, urllib.request
from pathlib import Path
import cv2 as cv
import numpy as np

MANIFEST = json.loads(
    Path(__file__).with_name("models").joinpath("manifest.json").read_text("utf-8")
)
ROOT = Path(
    os.environ.get(
        "REDACT_MODELS",
        Path(os.environ.get("LOCALAPPDATA", Path.home())) / "RedactMotion" / "models",
    )
)


def required(kind):
    return ["det", "rec"] if kind == "text" else [kind]


def weights(key):
    path = ROOT / (key + ".onnx")
    if not path.is_file():
        raise ValueError(f"未安装 {key} 模型")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != MANIFEST[key]["sha256"]:
        raise ValueError(f"{key} 模型校验失败，请重新安装")
    return data


def install(kind, progress):
    ROOT.mkdir(exist_ok=True, parents=True)
    archives = {}
    for key in required(kind):
        url = MANIFEST[key]["sourceUrl"]
        if url not in archives:
            with urllib.request.urlopen(url, timeout=40) as r:
                buf = bytearray()
                while chunk := r.read(65536):
                    buf.extend(chunk)
                    if len(buf) > 40000000:
                        raise ValueError("模型包超出上限")
                    progress("下载", len(buf), int(r.headers.get("Content-Length", 0)))
                archives[url] = bytes(buf)
        data = archives[url]
        if url.endswith(".whl"):
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                data = z.read(f"rapidocr_onnxruntime/models/ch_PP-OCRv4_{key}_infer.onnx")
        if hashlib.sha256(data).hexdigest() != MANIFEST[key]["sha256"]:
            raise ValueError("下载模型校验失败")
        path = ROOT / (key + ".onnx")
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_bytes(data)
        tmp.replace(path)


def session(key):
    import onnxruntime as ort

    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 4
    return ort.InferenceSession(weights(key), opts, providers=["CPUExecutionProvider"])


def infer(model, x):
    return model.run(None, {model.get_inputs()[0].name: np.float32(x.transpose(2, 0, 1)[None])})[0]


def tiles(w, h):
    yield 0, 0, w, h
    if max(w, h) <= 1300:
        return

    def axis(n):
        return sorted(set([*range(0, max(1, n - 1024), 819), max(0, n - 1024)]))

    for y in axis(h):
        for x in axis(w):
            yield x, y, min(w, 1024), min(h, 1024)


class Detector:
    def __init__(self, kind, options):
        self.kind = kind
        if kind == "face":
            self.model = cv.FaceDetectorYN.create(
                "onnx",
                np.frombuffer(weights("face"), np.uint8),
                np.empty(0, np.uint8),
                (320, 320),
                0.65,
                0.3,
            )
        elif kind == "plate":
            self.model = session(kind)
        else:
            from .ocr import Text

            self.model = Text(options)

    def local(self, image):
        h, w = image.shape[:2]
        if self.kind == "text":
            return self.model(image)
        side = 640 if self.kind == "plate" else 960
        scale = side / max(w, h)
        dw, dh = max(1, round(w * scale)), max(1, round(h * scale))
        x, y = (side - dw) // 2, (side - dh) // 2
        buf = np.full((side, side, 3), 114, np.uint8)
        buf[y : y + dh, x : x + dw] = cv.resize(image, (dw, dh))
        out = []
        if self.kind == "plate":
            for _, l, t, r, b, _, score in infer(self.model, buf[:, :, ::-1] / 255.0):
                if score >= 0.35:
                    out.append(((np.array([[l, t], [r, b]]) - [x, y]) / scale, float(score)))
        else:
            self.model.setInputSize((side, side))
            faces = self.model.detect(buf)[1]
            if faces is not None:
                for l, t, a, b, *rest in faces:
                    rect = np.array([[l - 0.15 * a, t - 0.25 * b], [l + 1.15 * a, t + 1.15 * b]])
                    out.append(((rect - [x, y]) / scale, float(rest[-1])))
        return out

    def detect(self, image):
        h, w = image.shape[:2]
        items = []
        for x, y, a, b in tiles(w, h):
            for rect, score in self.local(image[y : y + b, x : x + a]):
                items.append((rect + [x, y], score))
        if not items:
            return []
        boxes = [[float(l), float(t), float(r - l), float(b - t)] for ((l, t), (r, b)), _ in items]
        ids = cv.dnn.NMSBoxes(boxes, [float(s) for _, s in items], 0.0, 0.5)
        return [items[i] for i in np.ravel(ids)]
