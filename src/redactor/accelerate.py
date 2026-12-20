"""OpenCV's OpenCL context belongs to the calling thread."""

from time import perf_counter
import cv2 as cv
import numpy as np


def device():
    try:
        if not cv.ocl.haveOpenCL() or not cv.ocl.useOpenCL():
            return ""
        dev = cv.ocl.Device.getDefault()
        if dev.type() & cv.ocl.Device_TYPE_GPU:
            probe = cv.UMat(np.full((32, 32), 7, np.uint8))
            if cv.add(probe, probe).get().min() == 14:
                return dev.name()
    except (cv.error, RuntimeError):
        pass
    return ""


def faster_on_gpu(operation):
    def measure(gpu):
        operation(gpu)
        start = perf_counter()
        for _ in range(3):
            operation(gpu)
        return perf_counter() - start

    try:
        return measure(True) < measure(False)
    except (cv.error, RuntimeError):
        return False


def preview_gpu():
    roi = np.full((240, 400, 3), 128, np.uint8)
    alpha = np.full(roi.shape[:2], 0.4, np.float32)

    def blend(gpu):
        if gpu:
            return cv.blendLinear(
                cv.UMat(roi), cv.UMat(roi), cv.UMat(alpha), cv.UMat(1 - alpha)
            ).get()
        return cv.blendLinear(roi, roi, alpha, 1 - alpha)

    return faster_on_gpu(blend)
