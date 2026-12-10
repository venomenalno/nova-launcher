from __future__ import annotations

import io
import math

from PIL import Image, ImageChops, ImageDraw, ImageEnhance


# UV rectangles (x, y, w, h) on a 64x64 skin, per box face.
_HEAD = {"top": (8, 0, 8, 8), "bottom": (16, 0, 8, 8), "right": (0, 8, 8, 8),
         "front": (8, 8, 8, 8), "left": (16, 8, 8, 8), "back": (24, 8, 8, 8)}
_BODY = {"top": (20, 16, 8, 4), "bottom": (28, 16, 8, 4), "right": (16, 20, 4, 12),
         "front": (20, 20, 8, 12), "left": (28, 20, 4, 12), "back": (32, 20, 8, 12)}
_RARM = {"top": (44, 16, 4, 4), "bottom": (48, 16, 4, 4), "right": (40, 20, 4, 12),
         "front": (44, 20, 4, 12), "left": (48, 20, 4, 12), "back": (52, 20, 4, 12)}
_LARM = {"top": (36, 48, 4, 4), "bottom": (40, 48, 4, 4), "right": (32, 52, 4, 12),
         "front": (36, 52, 4, 12), "left": (40, 52, 4, 12), "back": (44, 52, 4, 12)}
_RLEG = {"top": (4, 16, 4, 4), "bottom": (8, 16, 4, 4), "right": (0, 20, 4, 12),
         "front": (4, 20, 4, 12), "left": (8, 20, 4, 12), "back": (12, 20, 4, 12)}
_LLEG = {"top": (20, 48, 4, 4), "bottom": (24, 48, 4, 4), "right": (16, 52, 4, 12),
         "front": (20, 52, 4, 12), "left": (24, 52, 4, 12), "back": (28, 52, 4, 12)}
# Второй слой скина: hat, jacket, left/right sleeve, left/right pants.
_H_HEAD = {"top": (40, 0, 8, 8), "bottom": (48, 0, 8, 8), "right": (32, 8, 8, 8),
           "front": (40, 8, 8, 8), "left": (48, 8, 8, 8), "back": (56, 8, 8, 8)}
_H_BODY = {"top": (20, 32, 8, 4), "bottom": (28, 32, 8, 4), "right": (16, 36, 4, 12),
           "front": (20, 36, 8, 12), "left": (28, 36, 4, 12), "back": (32, 36, 8, 12)}
_H_RARM = {"top": (44, 32, 4, 4), "bottom": (48, 32, 4, 4), "right": (40, 36, 4, 12),
           "front": (44, 36, 4, 12), "left": (48, 36, 4, 12), "back": (52, 36, 4, 12)}
_H_LARM = {"top": (52, 48, 4, 4), "bottom": (56, 48, 4, 4), "right": (48, 52, 4, 12),
           "front": (52, 52, 4, 12), "left": (56, 52, 4, 12), "back": (60, 52, 4, 12)}
_H_RLEG = {"top": (4, 32, 4, 4), "bottom": (8, 32, 4, 4), "right": (0, 36, 4, 12),
           "front": (4, 36, 4, 12), "left": (8, 36, 4, 12), "back": (12, 36, 4, 12)}
_H_LLEG = {"top": (4, 48, 4, 4), "bottom": (8, 48, 4, 4), "right": (0, 52, 4, 12),
           "front": (4, 52, 4, 12), "left": (8, 52, 4, 12), "back": (12, 52, 4, 12)}


def _base_parts(model: str):
    arm = 3 if model == "slim" else 4
    return [
        ((0, 28, 0), (8, 8, 8), _HEAD),
        ((0, 18, 0), (8, 12, 4), _BODY),
        ((-(4 + arm) / 2, 18, 0), (arm, 12, 4), _RARM),
        (((4 + arm) / 2, 18, 0), (arm, 12, 4), _LARM),
        ((-2, 6, 0), (4, 12, 4), _RLEG),
        ((2, 6, 0), (4, 12, 4), _LLEG),
    ]


def _overlay_parts(model: str, grow: float):
    """Тот же набор блоков, на grow пикселей толще со всех сторон."""
    arm = 3 if model == "slim" else 4
    return [
        ((0, 28, 0), (8 + grow, 8 + grow, 8 + grow), _H_HEAD),
        ((0, 18, 0), (8 + grow, 12 + grow, 4 + grow), _H_BODY),
        ((-(4 + arm) / 2, 18, 0), (arm + grow, 12 + grow, 4 + grow), _H_RARM),
        (((4 + arm) / 2, 18, 0), (arm + grow, 12 + grow, 4 + grow), _H_LARM),
        ((-2, 6, 0), (4 + grow, 12 + grow, 4 + grow), _H_RLEG),
        ((2, 6, 0), (4 + grow, 12 + grow, 4 + grow), _H_LLEG),
    ]


def _face_corners(center, size):
    cx, cy, cz = center
    sx, sy, sz = size
    x0, x1 = cx - sx / 2, cx + sx / 2
    y0, y1 = cy - sy / 2, cy + sy / 2
    z0, z1 = cz - sz / 2, cz + sz / 2
    return {
        "front": ([(x0, y1, z1), (x1, y1, z1), (x1, y0, z1), (x0, y0, z1)], (0, 0, 1)),
        "back": ([(x1, y1, z0), (x0, y1, z0), (x0, y0, z0), (x1, y0, z0)], (0, 0, -1)),
        "right": ([(x1, y1, z1), (x1, y1, z0), (x1, y0, z0), (x1, y0, z1)], (1, 0, 0)),
        "left": ([(x0, y1, z0), (x0, y1, z1), (x0, y0, z1), (x0, y0, z0)], (-1, 0, 0)),
        "top": ([(x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)], (0, 1, 0)),
        "bottom": ([(x0, y0, z1), (x1, y0, z1), (x1, y0, z0), (x0, y0, z0)], (0, -1, 0)),
    }


def _rot(p, cos, sin):
    x, y, z = p
    return (x * cos + z * sin, y, -x * sin + z * cos)


def _affine_face(skin: Image.Image, quad, rect, canvas_w: int, canvas_h: int):
    """Наложение грани текстуры на экранный четырёхугольник с NEAREST-выборкой."""
    rx, ry, rw, rh = rect
    if rw <= 0 or rh <= 0:
        return None
    (x0, y0), (x1, y1), (x2, y2), (x3, y3) = quad
    left = max(0, int(math.floor(min(x0, x1, x2, x3))))
    top = max(0, int(math.floor(min(y0, y1, y2, y3))))
    right = min(canvas_w, int(math.ceil(max(x0, x1, x2, x3))) + 1)
    bottom = min(canvas_h, int(math.ceil(max(y0, y1, y2, y3))) + 1)
    bw, bh = right - left, bottom - top
    if bw <= 1 or bh <= 1:
        return None
    ax, ay = (x1 - x0), (x3 - x0)
    bx, by = (y1 - y0), (y3 - y0)
    det = ax * by - bx * ay
    if abs(det) < 1e-9:
        return None
    a = rw * by / det
    b = -rw * bx / det
    c = rx + rw * (by * (left - x0) - bx * (top - y0)) / det
    d = -rh * ay / det
    e = rh * ax / det
    f = ry + rh * (-ay * (left - x0) + ax * (top - y0)) / det
    face = skin.transform(
        (bw, bh), Image.AFFINE, (a, b, c, d, e, f),
        resample=Image.NEAREST, fillcolor=(0, 0, 0, 0),
    )
    mask = Image.new("L", (bw, bh), 0)
    ImageDraw.Draw(mask).polygon([(px - left, py - top) for px, py in quad], fill=255)
    return face, (left, top), mask


def render_skin(png: bytes, model: str = "classic", yaw: float = 0.0,
                width: int = 240, height: int = 340) -> Image.Image:
    try:
        skin = Image.open(io.BytesIO(png)).convert("RGBA")
    except Exception:
        skin = Image.new("RGBA", (64, 64), (120, 120, 120, 255))
    if skin.width < 64 or skin.height < 32:
        skin = skin.resize((max(skin.width, 64), max(skin.height, 32)), Image.NEAREST)
    legacy = skin.height < 64
    if legacy:
        # Legacy 64x32 не имеет второй половины разметки — дополняем пустой
        # областью, чтобы UV второго слоя оставались прозрачными.
        modern = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        modern.paste(skin, (0, 0))
        skin = modern

    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    scale = height / 34.0
    cx, cy = width / 2, height * 0.97
    cos, sin = math.cos(yaw), math.sin(yaw)
    light = (0.35, 0.8, 0.5)
    ln = math.sqrt(sum(c * c for c in light))
    light = tuple(c / ln for c in light)

    if legacy:
        # В 64x32 левые конечности берутся из правых, второго слоя нет.
        parts = [(c, s, _RARM if uv is _LARM else _RLEG if uv is _LLEG else uv, 0)
                 for c, s, uv in _base_parts(model)]
    else:
        parts = [(c, s, uv, 0) for c, s, uv in _base_parts(model)]
        parts += [(c, s, uv, 1) for c, s, uv in _overlay_parts(model, 0.8)]

    faces = []
    for center, size, uv, layer in parts:
        for face_name, (pts, normal) in _face_corners(center, size).items():
            rn = _rot(normal, cos, sin)
            if rn[2] < 0.02 and abs(rn[1]) < 0.9:
                continue
            projected = []
            depths = []
            for p in pts:
                xr, y, zr = _rot(p, cos, sin)
                projected.append((cx + xr * scale, cy - y * scale))
                depths.append(zr)
            bright = 0.55 + 0.45 * max(0.0, sum(rn[i] * light[i] for i in range(3)))
            faces.append((sum(depths) / len(depths), projected, uv[face_name], bright, layer))
    faces.sort(key=lambda f: f[0])

    for _depth, quad, rect, bright, layer in faces:
        result = _affine_face(skin, quad, rect, width, height)
        if not result:
            continue
        face, position, mask = result
        if layer == 1:
            mask = ImageChops.multiply(mask, face.getchannel("A").point(lambda v: 255 if v >= 128 else 0))
        if bright != 1.0:
            rgb = ImageEnhance.Brightness(face.convert("RGB")).enhance(bright)
            face = Image.merge("RGBA", (*rgb.split(), face.getchannel("A")))
        canvas.paste(face, position, ImageChops.multiply(face.getchannel("A"), mask))
    return canvas


def head_avatar(png: bytes, size: int = 38) -> Image.Image:
    try:
        skin = Image.open(io.BytesIO(png)).convert("RGBA")
        face = skin.crop((8, 8, 16, 16))
        # Legacy 64x32 skins have no overlay layer and some providers fill the
        # unused hat area with opaque black.  Do not paint it over the face.
        if skin.height >= 64:
            hat = skin.crop((40, 8, 48, 16))
            face = Image.alpha_composite(face, hat)
    except Exception:
        face = Image.new("RGBA", (8, 8), (120, 120, 120, 255))
    return face.resize((size, size), Image.NEAREST)
