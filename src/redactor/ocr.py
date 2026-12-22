import re, unicodedata
import cv2 as cv
import numpy as np
from .detectors import session, infer


def match(text, rule, words):
    raw = unicodedata.normalize("NFKC", text)
    compact = re.sub(r"[\s-]", "", raw)
    if rule == "phone":
        return bool(re.search(r"(?<![0-9])1[3-9][0-9]{9}(?![0-9])", compact))
    if rule == "email":
        return bool(re.search(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", raw.replace(" ", "")))
    return any(unicodedata.normalize("NFKC", k) in raw for k in words if k)


class Text:
    def __init__(self, options, gpu=False):
        self.rule = options.get("rule", "all")
        self.words = options.get("words", [])
        self.det = session("det", gpu)
        if self.rule != "all":
            self.rec = session("rec", gpu)
            self.chars = (
                [""]
                + self.rec.get_modelmeta().custom_metadata_map["character"].splitlines()
                + [" "]
            )

    def read(self, crop):
        h, w = crop.shape[:2]
        rw = max(8, min(1536, round(48 * w / h)))
        x = np.zeros((48, max(rw, 320), 3), np.float32)
        x[:, :rw] = cv.resize(crop, (rw, 48)) / 127.5 - 1
        pred = infer(self.rec, x)[0]
        if pred.shape[1] != len(self.chars):
            raise ValueError("OCR 字典不匹配")
        ids = pred.argmax(1)
        idx = [i for i, k in enumerate(ids) if k and (not i or k != ids[i - 1])]
        return "".join(self.chars[ids[i]] for i in idx), float(
            pred[idx].max(1).mean()
        ) if idx else 0.0

    def __call__(self, img):
        h, w = img.shape[:2]
        scale = min(2, 960 / max(w, h))
        a, b = [max(32, round(k * scale / 32) * 32) for k in (w, h)]
        x = cv.resize(img, (a, b)) / 255.0
        prob = infer(self.det, (x - [0.485, 0.456, 0.406]) / [0.229, 0.224, 0.225])[0, 0]
        contours, _ = cv.findContours(
            np.uint8(prob > 0.3), cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE
        )
        lines = []
        for cnt in contours:
            x, y, r, s = cv.boundingRect(cnt)
            if min(r, s) < 3:
                continue
            d = round(0.44 * min(r, s))
            l, t = max(0, int((x - d) * w / a)), max(0, int((y - d) * h / b))
            right, bottom = (
                min(w, int((x + r + d) * w / a) + 1),
                min(h, int((y + s + d) * h / b) + 1),
            )
            rect = np.float64([[l, t], [right, bottom]])
            if self.rule == "all":
                lines.append((rect, "", 1.0))
            else:
                text, score = self.read(img[t:bottom, l:right])
                lines.append((rect, text, score))
        return select_lines(lines, self.rule, self.words)


def select_lines(lines, rule, words):
    # Group small vertical offsets into reading rows before matching split fields.
    rows = []
    for line in sorted(lines, key=lambda x: x[0][:, 1].mean()):
        rect = line[0]
        center = rect[:, 1].mean()
        if not rows or center - rows[-1][0] > 0.5 * (rect[1, 1] - rect[0, 1]):
            rows.append((center, []))
        rows[-1][1].append(line)
    lines = [line for _, row in rows for line in sorted(row, key=lambda x: x[0][0, 0])]
    keep = set()
    for i, (rect, text, score) in enumerate(lines):
        if rule == "all" or score < 0.75:
            keep.add(i)
        if rule == "all":
            continue
        if match(text, rule, words):
            keep.add(i)
            if rule == "field":
                # Cover the label as well when it shares a box with the value.
                (l, t), (r, b) = rect
                height = max(1, b - t)
                for j, (other, _, _) in enumerate(lines):
                    (x, y), (end, bottom) = other
                    beside = (
                        x >= r - height * 0.25 and abs((y + bottom - t - b) / 2) < 0.55 * height
                    )
                    below = (
                        y >= b - 0.35 * height
                        and y <= b + 1.5 * height
                        and end >= l - height
                        and x <= r + 3 * height
                    )
                    if beside or below:
                        keep.add(j)
            continue
        combined = text
        for j in range(i + 1, min(i + 5, len(lines))):
            if match(lines[j][1], rule, words):
                break
            combined += lines[j][1]
            if match(combined, rule, words):
                keep.update(range(i, j + 1))
                break
    return [
        (r, s if s >= 0.75 and rule != "field" else 0.35)
        for i, (r, _, s) in enumerate(lines)
        if i in keep
    ]
