"""Small, local pose check. Inference is optional and runs only on the review worker."""

import hashlib
from pathlib import Path
from statistics import median

_WEIGHTS = Path(__file__).with_name("pose_data") / "pose_estimation_mediapipe_2023mar.onnx"
_CHECKSUM = "9d89c599319a18fb7d2e28451a883476164543182bafca5f09eb2cf767ed2f3f"


def load_model():
    weights = _WEIGHTS.read_bytes()
    if hashlib.sha256(weights).hexdigest() != _CHECKSUM:
        raise ValueError("Unexpected pose model checksum")
    return cpu_session(weights)


def cpu_session(weights):
    import onnxruntime as rt

    rt.disable_telemetry_events()
    opt = rt.SessionOptions()
    opt.inter_op_num_threads = 1
    opt.intra_op_num_threads = 2
    opt.add_session_config_entry("session.intra_op.allow_spinning", "0")
    opt.log_severity_level = 3
    return rt.InferenceSession(weights, opt, providers=["CPUExecutionProvider"])


def knee_gap(net, image, padding):
    """Estimate horizontal separation in units of shoulder/torso scale."""
    import numpy as np
    from PIL import Image

    w, h = image.size
    scale = max(w, h) * padding / 256
    left, top = w / 2 - 128 * scale, h / 2 - 128 * scale
    square = image.transform((256, 256), Image.Transform.AFFINE,
                             (scale, 0, left, 0, scale, top), Image.Resampling.BILINEAR)
    rgb = np.asarray(square, dtype=np.float32)[None] / 255.0
    points, quality = net.run(["Identity", "Identity_1"], {"input_1": rgb})
    if not np.isfinite(quality).all() or quality.item() < .75:
        return None

    # MediaPipe indices. The last two columns are visibility and presence logits.
    joints = points.reshape(-1, 5)[[11, 12, 23, 24, 25, 26]]
    confidence = 1 / (1 + np.exp(-np.clip(joints[:, 3:], -70, 70)))
    if not np.isfinite(joints).all() or confidence.min() < .55:
        return None
    shoulders, hips, knees = (part[:, :2] for part in np.split(joints, 3))
    xy = knees * scale + (left, top)
    if np.any(xy < 0) or np.any(xy >= (w, h)):
        return None  # The model can also predict joints outside the photo.
    width = np.linalg.norm(shoulders[0] - shoulders[1])
    torso = np.linalg.norm(shoulders.mean(0) - hips.mean(0))
    if width < max(16, .45 * torso) or torso < 16:
        return None  # Tiny subject, strong foreshortening or side view.
    return float(abs(knees[0, 0] - knees[1, 0]) / max(width, .8 * torso))


def consensus(gaps):
    """Require agreement in both unpadded views plus support at a second scale."""
    reliable = [d for d in gaps if d is not None]
    if None in gaps[:2] or len(reliable) < 3:
        return "unknown"
    if max(gaps[:2]) <= .50 and median(reliable) <= .45:
        return "near"
    if min(gaps[:2]) >= .55 and median(reliable) >= .60:
        return "wide"
    return "unknown"


def classify_views(measure):
    """Check a conflict more strictly than a normal or unavailable signal."""
    pair = measure(1.0)
    if None in pair:
        # A clipped or occluded joint cannot carry a positive match. Only use a
        # small border to corroborate a visible conflict, in both orientations.
        visible = [gap for gap in pair if gap is not None]
        if not visible or visible[0] < .55:
            return "unknown"
        pair = measure(1.05)
        if None in pair or min(pair) < .55:
            return "unknown"
    if min(pair) < .55 and max(pair) > .50:
        return "unknown"
    answer = consensus(pair + measure(1.1))
    if answer == "wide":
        # Before displacing a winner, require support in a wider field too.
        # A tightly cropped person can produce a false separation at one scale.
        wider = measure(1.2)
        if None in wider or median(wider) < .60:
            return "unknown"
    return answer


def without_frame(image):
    """Ignore a thin, solid and symmetric frame, never crop visible pixels."""
    from PIL import ImageOps

    w, h = image.size
    corner = image.getpixel((0, 0))
    if (corner not in ((0, 0, 0), (255, 255, 255))
            or any(image.getpixel(p) != corner for p in ((0, h-1), (w-1, 0), (w-1, h-1)))):
        return image
    if w * h > 4_000_000:  # Bound extra memory even for very large guides.
        return image
    area = (image if corner == (0, 0, 0) else ImageOps.invert(image)).getbbox()
    if area is not None:
        borders = (area[0], area[1], w - area[2], h - area[3])
        thickness = min(borders)
        if 2 <= thickness <= min(w, h) * .12 and max(borders) - thickness <= 1:
            return image.crop((thickness, thickness, w-thickness, h-thickness))
    return image


def classify(net, path):
    from PIL import Image, ImageOps

    with Image.open(path) as source:
        image = ImageOps.exif_transpose(source).convert("RGB")
    image = without_frame(image)
    image.thumbnail((768, 768), Image.Resampling.BILINEAR)
    views = (image, ImageOps.mirror(image))
    return classify_views(lambda pad: [knee_gap(net, view, pad) for view in views])
