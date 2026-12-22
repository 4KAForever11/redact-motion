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


def session(key, gpu=False):
    import onnxruntime as ort

    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 4
    providers = ["CPUExecutionProvider"]
    data = weights(key)
    if gpu:
        if "DmlExecutionProvider" not in ort.get_available_providers():
            raise RuntimeError("DirectML 不可用")
        providers.insert(0, "DmlExecutionProvider")
        opts.enable_mem_pattern = False
        opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        opts.log_severity_level = 3
        if key == "face":
            import onnx

            # Match FaceDetectorYN's 960px input without changing the pinned model on disk.
            model = onnx.load_model_from_string(data)
            graph = model.graph
            graph.ClearField("value_info")
            for i in (2, 3):
                graph.input[0].type.tensor_type.shape.dim[i].dim_value = 960
            for output in graph.output:
                stride = int(output.name.split("_")[-1])
                output.type.tensor_type.shape.dim[1].dim_value = (960 // stride) ** 2
            data = model.SerializeToString()
    result = ort.InferenceSession(data, opts, providers=providers)
    if gpu:
        if result.get_providers()[0] != providers[0]:
            raise RuntimeError("DirectML 初始化失败")
        result.disable_fallback()
    return result


def yunet(model, buf):
    outputs = model.run(
        None, {model.get_inputs()[0].name: np.float32(buf.transpose(2, 0, 1)[None])}
    )
    heads = {o.name: x[0] for o, x in zip(model.get_outputs(), outputs)}
    boxes, scores = [], []
    for stride in (8, 16, 32):
        cls = heads[f"cls_{stride}"].ravel().clip(0, 1)
        obj = heads[f"obj_{stride}"].ravel().clip(0, 1)
        score = np.sqrt(cls * obj)
        ids = np.flatnonzero(score >= 0.65)
        if not len(ids):
            continue
        rows, cols = np.divmod(ids, buf.shape[1] // stride)
        raw = heads[f"bbox_{stride}"][ids]
        center = (raw[:, :2] + np.column_stack((cols, rows))) * stride
        size = np.exp(raw[:, 2:]) * stride
        boxes.extend(np.column_stack((center - size / 2, size)).tolist())
        scores.extend(score[ids].tolist())
    keep = cv.dnn.NMSBoxes(boxes, scores, 0.65, 0.3, top_k=5000)
    return [(*boxes[i], scores[i]) for i in keep]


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
    def __init__(self, kind, options, gpu=False):
        self.kind = kind
        self.gpu = gpu
        if kind == "face" and not gpu:
            self.model = cv.FaceDetectorYN.create(
                "onnx",
                np.frombuffer(weights("face"), np.uint8),
                np.empty(0, np.uint8),
                (320, 320),
                0.65,
                0.3,
            )
        elif kind in ("plate", "face"):
            self.model = session(kind, gpu)
        else:
            from .ocr import Text

            self.model = Text(options, gpu)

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
            if self.gpu:
                faces = yunet(self.model, buf)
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
