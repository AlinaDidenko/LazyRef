"""Locate people in local previews with the OpenCV Zoo NanoDet-Plus model."""

from pathlib import Path
import hashlib

from . import pose_geometry

_MODEL = Path(__file__).with_name("pose_data") / "object_detection_nanodet_2022nov.onnx"
_CHECKSUM = "4b82da9944b88577175ee23a459dce2e26e6e4be573def65b1055dc2d9720186"


def load():
    raw = _MODEL.read_bytes()
    if hashlib.sha256(raw).hexdigest() != _CHECKSUM:
        raise ValueError("Unexpected NanoDet checksum")
    return pose_geometry.cpu_session(raw)


def _overlap(a, b):
    x = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    y = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    area = sum((p[2]-p[0])*(p[3]-p[1]) for p in (a, b))
    return x*y / max(.1, area - x*y)


def people(model, image, threshold=.36):
    """Return one box per person in full-image coordinates. Keep class 0 only."""
    from PIL import Image
    import numpy as np

    w, h = image.size
    side = max(w, h)
    scale = side / 416
    offset = np.array((w-side, h-side), dtype=np.float32) / 2
    view = image.transform((416, 416), Image.Transform.AFFINE,
                           (scale, 0, offset[0], 0, scale, offset[1]), Image.Resampling.BILINEAR)
    rgb = np.array(view, dtype=np.float32)
    rgb -= (123.675, 116.28, 103.53)
    rgb /= (58.395, 57.12, 57.375)
    inputs = rgb[:, :, ::-1].transpose(2, 0, 1)[None]
    outputs = model.run(None, {"input.1": inputs})
    boxes = []
    for stride, scores, bounds in zip((8, 16, 32), outputs[:3], outputs[3:]):
        prob = scores[0, :, 0]
        ids = np.flatnonzero(prob >= threshold)
        if not ids.size:
            continue
        ids = ids[np.argsort(-prob[ids])[:64]]
        raw = bounds[0, ids].reshape(-1, 4, 8)
        weights = np.exp(raw - raw.max(axis=2, keepdims=True))
        distance = (weights @ np.arange(8, dtype=np.float32)) / weights.sum(axis=2)
        row, col = np.divmod(ids, 416 // stride)
        origin = np.stack((col, row), axis=1)*stride + (stride-1)/2
        a = (origin - stride*distance[:, :2])*scale + offset
        b = (origin + stride*distance[:, 2:])*scale + offset
        coords = np.hstack((a, b)).clip(0, (w, h, w, h))
        for index, box in zip(ids, coords):
            x1, y1, x2, y2 = box
            if (x2-x1)*(y2-y1) >= .015*w*h and max(x2-x1, y2-y1) >= side*.12:
                boxes.append((float(prob[index]), *map(float, box)))
    accepted = []
    for score, *xy in sorted(boxes, reverse=True):
        if all(_overlap(xy, other[:4]) < .35 for other in accepted):
            accepted.append((*xy, score))
    return accepted


def prominent(boxes):
    """Avoid confusing small bystanders with subjects of a group portrait."""
    def area(b):
        return (b[2]-b[0])*(b[3]-b[1])
    if not boxes:
        return None
    main = max(boxes, key=area)
    if any(b is not main and area(b) > .22*area(main) for b in boxes):
        return "group"
    return main
