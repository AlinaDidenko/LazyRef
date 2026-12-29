"""Visible body landmarks, in the coordinates of the original photo.

The MediaPipe detector supplies a centre and orientation for RTMPose. Map each
prediction back to the photo before comparing it. Alignment for the network
must not make a person lying down equivalent to somebody standing upright.
No raw landmarks leave the review worker.
"""

from dataclasses import dataclass
import hashlib
from pathlib import Path

from . import pose_geometry, pose_people

_DETECTOR = Path(__file__).with_name("pose_data") / "person_detection_mediapipe_2023mar.onnx"
_CHECKSUM = "47fd5599d6fa17608f03e0eb0ae230baa6e597d7e8a2c8199fe00abea55a701f"
# Nose, ears, shoulders, elbows, wrists, hips, knees, ankles, eyes.
# Pairs appear in anatomical left, right order. No facial recognition.
_IDS = (0, 3, 4, *range(5, 17), 1, 2)  # COCO keypoints, regrouped into adjacent pairs
_LANDMARKS = _DETECTOR.with_name("rtmpose-s_body7_256x192.onnx")
_LANDMARKS_CHECKSUM = "9aeb635b83f86aea45cf45d85798f7eba1a162de8e0d721c44e54fe5eebaf47d"
MIRROR = (0, 2, 1, 4, 3, 6, 5, 8, 7, 10, 9, 12, 11, 14, 13, 16, 15)


@dataclass(frozen=True)
class Region:
    cx: float
    cy: float
    size: float
    # Unit vector pointing down along the *detected* body axis.
    dx: float = 0.
    dy: float = 1.


def load_detector():
    data = _DETECTOR.read_bytes()
    if hashlib.sha256(data).hexdigest() != _CHECKSUM:
        raise ValueError("Unexpected person detector checksum")
    return pose_geometry.cpu_session(data)


def load_landmarks():
    data = _LANDMARKS.read_bytes()
    if hashlib.sha256(data).hexdigest() != _LANDMARKS_CHECKSUM:
        raise ValueError("Unexpected pose estimator checksum")
    return pose_geometry.cpu_session(data)


def _anchor(index):
    # The 224 px BlazePose detector has 2,254 SSD anchors on three grids.
    for grid, repeats in ((28, 2), (14, 2), (7, 6)):
        count = grid * grid * repeats
        if index < count:
            y, x = divmod(int(index) // repeats, grid)
            return ((x + .5) / grid, (y + .5) / grid)
        index -= count
    raise ValueError("Invalid detection index")


def _same_person(a, b):
    # The detector produces several overlapping face/upper-body boxes.
    w, h = (min(a[i+2], b[i+2]) - max(a[i], b[i]) for i in (0, 1))
    inter = max(0, w) * max(0, h)
    areas = sum((x[2]-x[0]) * (x[3]-x[1]) for x in (a, b))
    return inter > .25 * (areas - inter)


def locate(detector, image):
    """Return one oriented region, 'group' for ambiguity or None for no proposal."""
    import numpy as np
    from PIL import Image

    w, h = image.size
    side = max(w, h)
    s = side / 224
    dx, dy = (w-side)/2, (h-side)/2
    square = image.transform((224, 224), Image.Transform.AFFINE,
                             (s, 0, dx, 0, s, dy), Image.Resampling.BILINEAR,
                             fillcolor=(127, 127, 127))
    rgb = np.asarray(square, dtype=np.float32) / 127.5 - 1
    logits, offsets = detector.run(["Identity_1:0", "Identity:0"],
                                   {"input_1:0": rgb.transpose(2, 0, 1)[None]})
    scores = logits[0, :, 0]
    indices = np.flatnonzero(scores > 0)  # p > 0.5
    main = box = None
    for i in indices[np.argsort(-scores[indices])[:48]]:
        row = offsets[0, i]
        if not np.isfinite(row).all() or min(row[2:4]) <= 0:
            continue
        origin = np.asarray(_anchor(i)) * side + (dx, dy)
        xy = row[:2] * s + origin
        extent = row[2:4] * (s / 2)
        current = (*(xy-extent), *(xy+extent))
        if box is not None:
            if not _same_person(box, current):
                return "group"
            continue
        center, top = row[4:8].reshape(2, 2) * s + origin
        vector = center - top
        radius = float(np.linalg.norm(vector))
        if .09 * side < radius < 3 * side:
            box = current
            main = Region(*map(float, center), 2 * radius, *map(float, vector / radius))
    return main


def _estimate(net, image, region, flip):
    import numpy as np
    from PIL import Image

    # SimCC uses two positions per input pixel, with COCO indexing.
    # The affine transform also restores the original angle and reflection.
    r = region
    scale = r.size / 256
    matrix = np.array(((r.dy, r.dx), (-r.dx, r.dy))) * scale
    if flip:
        matrix[:, 0] *= -1
    origin = np.array((r.cx, r.cy)) - matrix @ (96, 128)
    affine = tuple(np.column_stack((matrix, origin)).ravel())
    square = image.transform((192, 256), Image.Transform.AFFINE, affine, Image.Resampling.BILINEAR)
    rgb = np.array(square, dtype=np.float32)
    rgb -= np.asarray((123.675, 116.28, 103.53), dtype=np.float32)
    rgb /= np.asarray((58.395, 57.12, 57.375), dtype=np.float32)
    sx, sy = net.run(None, {net.get_inputs()[0].name: rgb.transpose(2, 0, 1)[None]})
    if not (np.isfinite(sx).all() and np.isfinite(sy).all()):
        return None
    sx, sy = sx[0, list(_IDS)], sy[0, list(_IDS)]
    c = np.minimum(sx.max(axis=1), sy.max(axis=1))
    xy = np.column_stack((sx.argmax(axis=1), sy.argmax(axis=1))) / 2
    xy = xy @ matrix.T + origin
    c[(xy < 0).any(axis=1) | (xy >= image.size).any(axis=1)] = 0
    if flip:
        idx = list(MIRROR)
        xy, c = xy[idx], c[idx]
    return xy, c


def _stable(a, b, region, minimum=.32):
    """Use only visible joints confirmed in two independent orientations."""
    import numpy as np

    if a is None or b is None:
        return None
    xy = (a[0] + b[0]) / 2
    spread = np.linalg.norm(a[0] - b[0], axis=1)
    conf = np.minimum(a[1], b[1])
    keep = (conf >= minimum) & (spread <= region.size * .059)
    if keep[:15].sum() < 4:
        return None
    return tuple((float(x), float(y)) if k else None for (x, y), k in zip(xy, keep))


def _support(points):
    if not points:
        return 0
    chains = ((3, 5, 7), (4, 6, 8), (9, 11, 13), (10, 12, 14))
    return (3 * sum(all(points[i] is not None for i in chain) for chain in chains)
            + sum(p is not None for p in points[:15]))


def _regions(region, w, h, person=None):
    if person is not None:
        x1, y1, x2, y2, _ = person
        side = max(y2-y1, (x2-x1)/.75)*1.23
        yield Region((x1+x2)/2, (y1+y2)/2, side)
    # A hip-centred square can truncate an arm or a horizontal subject. Leave
    # room across the narrow axis of the 192 by 256 input. Check the upright
    # view first and then an aligned crop for a tilted or inverted person.
    if region is not None:
        size = region.size * 1.35
        yield Region(region.cx, region.cy, size)
        if abs(region.dx) > .035 or region.dy < 0:
            yield Region(region.cx, region.cy, size, region.dx, region.dy)
    else:
        yield Region(w/2, h/2, max(w/.75, h)*1.12)


def observe(net, detector, image, people_model=None):
    person = None
    if people_model is not None:
        person = pose_people.prominent(pose_people.people(people_model, image))
        if person == "group":
            return "group"
    region = locate(detector, image)
    if region == "group":
        return "group"
    best = None
    for roi in _regions(region, *image.size, person):
        if roi.size < 64:
            continue
        a = _estimate(net, image, roi, False)
        if a is None:
            continue
        b = _estimate(net, image, roi, True)
        points = _stable(a, b, roi, minimum=.32 if (region or person) else .5)
        # Keep a single consistent skeleton. Never splice joints across frames.
        if _support(points) > _support(best):
            best = points
        if _support(best) == 27:
            break
    if not (region or person) and _support(best) < 14:
        return None
    return best


class BodyEstimator:
    """One local CPU bundle per worker. No state is written to disk."""
    def __init__(self):
        self.detector = load_detector()
        self.landmarks = load_landmarks()
        self.people = pose_people.load()

    def measure(self, path, *, for_display=False):
        from PIL import Image, ImageOps

        self.overlay = None
        with Image.open(path) as src:
            if src.width * src.height > 40_000_000:
                return None
            image = ImageOps.exif_transpose(src).convert("RGB")
        width, height = image.size
        if not for_display:
            image = pose_geometry.without_frame(image)
        # without_frame removes equal margins. Map back to the full guide
        # shown by Qt, including any border, without a second inference.
        left = (width - image.width) / 2
        top = (height - image.height) / 2
        inner_w, inner_h = image.size
        image.thumbnail((768, 768), Image.Resampling.BILINEAR)
        points = observe(self.landmarks, self.detector, image, self.people)
        if isinstance(points, tuple):
            self.overlay = tuple(
                ((left + pt[0]*inner_w/image.width)/width, (top + pt[1]*inner_h/image.height)/height)
                if pt is not None else None for pt in points)
            if for_display:
                return self.overlay
        return points
