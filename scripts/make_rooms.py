"""Turns the photos in photos-src into a neutral room picture plus a mask of its walls.

The page lays a paint color over the picture through the mask with a multiply blend, so shadows and
moldings stay visible. Coordinates are percentages of the photo. Run: python scripts/make_rooms.py [room ...]
"""
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "static" / "rooms"


def box(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


# wall: painted area. hard: never painted. soft: plants and fine objects, separated from the wall by color.
ROOMS = {
    "bedroom": dict(src="bedroom2", wall=[[(0, 0), (88.6, 0), (88.8, 36), (88.8, 46.2), (86.8, 46), (81.8, 46.4), (81.6, 60.8), (77, 57.3), (72, 58.5), (24.5, 62.8), (7, 64.3), (0, 65.2)]],
        hard=[[(24.3, 64.5), (24.6, 60), (24.2, 57.3), (25.2, 54.8), (27, 54.1), (28.7, 54.3), (27.2, 51.5), (26.8, 48.2), (27.5, 47.8), (33, 48.2), (34.9, 48.6), (34, 46.3), (34.3, 45.6), (36, 45.9), (41.4, 46.3), (41.1, 42), (41.5, 41), (44.2, 42.6), (47.8, 44.3), (48.6, 46), (50, 46.3), (52.5, 47.3), (54.3, 49.3), (55.2, 52.2), (57, 53), (60, 54), (67, 55.6), (69, 56.8), (72, 57.4), (76, 58), (78.5, 59.3), (80.3, 62), (81, 80), (24, 80)],
              [(6.8, 54.8), (16, 52.9), (21.5, 53), (21.7, 55.2), (22.3, 58), (22.3, 69), (6.8, 69)], [(13.3, 36.8), (17.4, 37), (17.1, 43.3), (13.9, 43)],
              [(58, 42.2), (60.2, 41.8), (63.6, 42), (63.6, 50.4), (58, 50.4)], [(57, 50.6), (58, 49.8), (64.5, 49.8), (65.5, 50.8), (64.5, 51.6), (58, 51.6)], box(86.8, 41.8, 100, 50)],
        hole=[[(8.9, 57.4), (10.6, 57.1), (10.6, 63.9), (8.9, 64.1)]],
        pale=[box(13.7, 43.3, 25, 52.5), box(18.5, 30, 25, 44)],
        soft=[box(5, 7, 25.5, 52.5), box(59.5, 35, 66, 53), box(84.3, 30, 89, 44)]),
    "living": dict(src="living", wall=[[(0, 4.6), (40.4, 13), (60, 6.7), (80, 0), (96.5, 0), (60.3, 9), (60, 67.8), (43.5, 62.3), (9, 70.2), (0, 72.5)], [(98.7, 0), (100, 0), (100, 81), (96.9, 80.6), (97.7, 58)]],
        hard=[[(8.1, 55.7), (9.2, 55.2), (34.5, 50.1), (35.2, 50.3), (36.6, 54.1), (38, 55.7), (40, 56.3), (40.3, 57.2), (40.3, 61.4), (43.9, 62.2), (43.9, 66), (43, 80), (9, 80)], [(41.6, 59.8), (43, 59.2), (46.6, 59.2), (47.8, 59.9), (47.6, 61.2), (46, 61.8), (43, 61.8), (41.7, 61.1)]],
        soft=[box(24, 0, 41.8, 33.6), box(41, 61, 48, 71)]),
    "sitting": dict(src="sitting", wall=[[(0, 0), (98.2, 0), (97.9, 28), (97.3, 56.3), (94, 56.3), (0, 57.2)]],
        hard=[[(10.3, 28.6), (11.6, 27.2), (42.9, 27.2), (43.4, 28.2), (43.4, 29.8), (41.8, 30), (41.7, 32.3), (41.3, 34.3), (41.1, 55.5), (41.9, 58), (42.7, 59.5), (43, 64.5), (11, 64.5), (11.5, 60), (13.1, 58), (13.6, 55.5), (13.4, 34.5), (12.9, 32), (12.5, 29.9), (10.3, 29.7)],
              [(13, 23.5), (14.9, 23.3), (15, 28), (13, 28)], [(15.4, 24.2), (17.2, 24.1), (17.2, 27.8), (15.5, 27.8)], [(33.8, 20), (40.8, 20), (40, 23), (38.4, 24.8), (39.8, 27), (40, 28.3), (35.3, 28.3), (35.6, 27), (37, 24.8), (35, 23)],
              [(41.6, 45.5), (41.6, 43), (43, 41.4), (45, 41.2), (50, 41.6), (51.4, 42.8), (51.2, 40.5), (50.5, 39.6), (51.1, 39), (50.9, 37), (51.1, 35.6), (52.5, 34.7), (54, 34.3), (55, 34.7), (57.8, 33.6), (60, 34), (62, 33.3), (65, 31.8), (68, 31.5), (70, 32.4), (71.3, 31.4), (72, 30.8), (73.4, 30), (74.6, 30.1), (75.5, 31.2), (77.2, 32.6), (79.6, 32.5), (82, 33.1), (85, 34.8), (88, 36.5), (90, 36.2), (92.4, 37.6), (95, 38.3), (95.8, 40), (95.7, 43.5), (95.3, 45.8), (94.8, 46.7), (96.3, 48), (96.9, 50), (96.5, 52.3), (94.8, 53.9), (94.4, 56), (94, 70), (42, 70), (42.8, 60), (42.6, 54), (42.8, 50), (42.2, 47)]],
        soft=[box(29.8, 12.4, 44.4, 23.5)]),
    "kitchen": dict(src="kitchen", wall=[[(6.4, 0), (88, 0), (87.2, 33), (86.6, 45.4), (22, 45.8), (22, 64), (8.2, 64.5), (7.4, 40)]],
        hard=[[(10.9, 37), (11.6, 35.2), (13, 34.8), (20, 34.9), (23.4, 35.3), (24.1, 37), (24.1, 46), (22.4, 47), (22.4, 67), (11.6, 67)], [(22.4, 12.1), (38, 12.1), (38, 32.1), (23.6, 32.1)], [(53, 12.6), (57.7, 12.6), (57.8, 22.5), (59.8, 28), (60, 30), (50.7, 30), (51, 27.5), (53.8, 22.7)],
              box(72.6, 11.2, 88, 12), box(65.5, 20.9, 80.5, 21.9), box(72, 30.1, 87.7, 31), box(71, 16.6, 73.5, 21.5), [(37.2, 50), (37.5, 44.5), (39, 43.4), (42.5, 43.4), (44, 48)], [(50, 48), (50.5, 44), (52, 43.3), (56, 43.3), (57.2, 47)], box(25.4, 41.4, 27.6, 46), box(76.3, 18.4, 78, 21.2), [(81, 42.3), (83.7, 42.3), (83.4, 46), (81.3, 46)]],
        soft=[box(72, 5, 88, 31), box(24, 36, 88, 46), box(38, 33, 49, 44)]),
    "office": dict(src="office", wall=[[(0, 0), (100, 0), (100, 65), (60.7, 56.7), (0, 64.8)]],
        hard=[[(3.6, 53.1), (44, 49.8), (53.4, 51.3), (53.4, 61.6), (42.3, 58.7), (42.3, 54.3), (13.3, 57.7), (13.3, 67.6), (4.2, 64)], [(16.8, 57.3), (26, 56.7), (29.8, 58.5), (29.8, 65), (17, 65)], [(16.7, 48.2), (20.5, 48.2), (20.9, 52.9), (16.9, 52.9)], [(38.2, 45.4), (44.6, 45.4), (44.5, 50.8), (37.5, 50.4)],
              [(53.3, 53.6), (59.6, 53.7), (59, 58), (57.5, 60), (54.2, 60), (53.4, 57)], [(60.8, 46.6), (71.5, 45.2), (72, 42.8), (92, 44.5), (93, 44.1), (100, 44.9), (100, 66), (60.5, 60)], [(0, 56.4), (2.2, 57.4), (2, 66), (0, 66)]],
        soft=[box(8.5, 26, 31, 50), box(6, 45.5, 13, 54), box(51.5, 24, 60, 55), box(68.5, 26.5, 79, 47)]),
    "corner": dict(src="corner", wall=[[(0, 20.9), (50.6, 31.6), (50.6, 70.6), (46.8, 71.2), (46.8, 33), (10.8, 26.3), (10.6, 78), (0, 79.8)], [(50.6, 31), (100, 27.4), (100, 71.6), (87, 70), (50.6, 70.6)]],
        hard=[[(50.2, 28.6), (54.2, 28.6), (53.9, 31.8), (51.4, 32.1)], [(48.8, 68.5), (49.4, 66.7), (52, 66), (56, 64.9), (62, 64), (70, 63.5), (76, 63.1), (80, 62.8), (84, 62.5), (86.5, 63.2), (87.9, 64.7), (88.1, 66), (87.7, 75), (70, 75), (49, 72)]], soft=[]),
}


def polygons(shape, polys):
    mask = np.zeros(shape, np.uint8)
    h, w = shape
    for p in polys:
        cv2.fillPoly(mask, [np.round(np.array(p) * [w, h] / 100 * 16).astype(np.int32)], 255, cv2.LINE_AA, 4)
    return mask.astype(np.float32) / 255


def blur(a, r):
    return cv2.boxFilter(a, -1, (2 * r + 1, 2 * r + 1), borderType=cv2.BORDER_REFLECT)


def snap(guide, mask, r=5, eps=2e-4):
    """Guided filter: pulls the traced edge onto the edge in the photo."""
    mi, mp = blur(guide, r), blur(mask, r)
    a = (blur(guide * mask, r) - mi * mp) / (blur(guide * guide, r) - mi * mi + eps)
    return np.clip(blur(a, r) * guide + blur(mp - a * mi, r), 0, 1)


def make(name, spec):
    photo = cv2.imread(str(ROOT / "photos-src" / f"{spec['src']}.jpg"))
    scale = 2000 / max(photo.shape[:2])
    photo = cv2.resize(photo, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    shape = photo.shape[:2]
    lab = cv2.cvtColor(photo.astype(np.float32) / 255, cv2.COLOR_BGR2LAB)
    light = lab[..., 0] / 100

    mask = np.clip(polygons(shape, spec["wall"]) - polygons(shape, spec["hard"]) + polygons(shape, spec.get("hole", [])), 0, 1)
    if spec["soft"]:
        zone = polygons(shape, spec["soft"]) > 0.5
        # Local wall color: average of wall pixels that are nearly gray, spread with a wide blur.
        calm = ((mask > 0.5) & (np.hypot(lab[..., 1] - np.median(lab[mask > .9][:, 1]), lab[..., 2] - np.median(lab[mask > .9][:, 2])) < 5)
                & (np.abs(light - cv2.medianBlur((light * 255).astype(np.uint8), 5).astype(np.float32) / 255) < .02) & (light > .42)).astype(np.float32)
        r = 60
        wall = np.dstack([blur(blur(lab[..., c] * calm, r), r) / (blur(blur(calm, r), r) + 1e-4) for c in range(3)])
        gap = np.sqrt(((lab[..., 0] - wall[..., 0]) * .55) ** 2 + (lab[..., 1] - wall[..., 1]) ** 2 * 3 + (lab[..., 2] - wall[..., 2]) ** 2 * 2)
        # Leaf edges are darker than the wall and can take paint unnoticed, so only clear differences are kept.
        # Pale things such as cotton flowers are listed as "pale" and need a finer threshold.
        pale = polygons(shape, spec.get("pale", [])) > .5
        keep = 1 - np.clip(np.where(pale, (gap - 5) / 6, (gap - 13) / 12), 0, 1)
        mask = np.where(zone, np.minimum(mask, keep), mask).astype(np.float32)
    mask = np.where(polygons(shape, spec["soft"]) > .5, mask, np.clip((snap(light, mask) - .18) / .5, 0, 1)).astype(np.float32)
    mask[mask < .04] = 0

    # Neutral wall: drop its color cast and lift it, so that multiplying by a paint color gives about that color.
    gray = cv2.cvtColor(photo, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255
    level = np.percentile(gray[mask > .95], 72)
    white = np.clip(gray / level * .93, 0, None)
    white = np.where(white > .93, .93 + (1 - np.exp(-(white - .93) * 6)) * .07, white)
    # The photos are a little dark. Lift everything else gently so the room matches its brighter walls.
    rest = np.clip(photo.astype(np.float32) / 255, 0, 1) ** .84
    m = mask[..., None]
    base = (rest * (1 - m) + np.dstack([white] * 3) * m) * 255

    OUT.mkdir(parents=True, exist_ok=True)
    for width in (2000, 1000) if shape[1] > shape[0] else (1300, 700):
        k = width / shape[1]
        b = cv2.resize(base, None, fx=k, fy=k, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC)
        a = cv2.resize(mask, None, fx=k, fy=k, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_LINEAR)
        size = "l" if width in (2000, 1300) else "s"
        cv2.imwrite(str(OUT / f"{name}-{size}.webp"), np.clip(b, 0, 255).astype(np.uint8), [cv2.IMWRITE_WEBP_QUALITY, 80])
        rgba = np.zeros((*a.shape, 4), np.uint8)
        rgba[..., 3] = np.round(a * 255)
        cv2.imwrite(str(OUT / f"{name}-mask-{size}.webp"), rgba, [cv2.IMWRITE_WEBP_QUALITY, 70])
    return base, mask


if __name__ == "__main__":
    for key in sys.argv[1:] or ROOMS:
        make(key, ROOMS[key])
        print(key, [f"{p.name} {p.stat().st_size // 1024}KB" for p in sorted(OUT.glob(f"{key}-*"))])
