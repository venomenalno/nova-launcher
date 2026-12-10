"""Pillow renderer for the WebView UI.

The old Tk renderer mixed up the left/right faces of the cuboids and placed
the arms on top of the torso.  This module builds every cuboid from the
official skin UV layout, keeps the texture orientation of each face and
inflates the second layer by exactly half a pixel on every side.  The result
is a correct isometric preview for both 64x64 and normalised 64x32 skins.

Renders are cached as PNG files on disk so the catalog can be scrolled
without doing any pixel work in the WebView.
"""

from __future__ import annotations

import base64
import hashlib
import io
import math
import os
import threading
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter

from .config import EXE_DIR, resource_path

RENDER_VERSION = "v3"
RENDER_SIZE = (160, 216)
CACHE_DIR = EXE_DIR / "skins_cache" / "renders"

_LOCK = threading.Lock()

# shade per face: a soft studio light from the front/top-left
_SHADE = {
    "front": 1.0,
    "back": 0.82,
    "right": 0.84,
    "left": 0.92,
    "top": 1.07,
    "bottom": 0.66,
}

# face corners in texture orientation (TL, TR, BR, BL), relative to centre
_FACE_CORNERS = {
    "front": ((0, 1, 1), (1, 1, 1), (1, -1, 1), (0, -1, 1)),
    "back": ((1, 1, 0), (0, 1, 0), (0, -1, 0), (1, -1, 0)),
    "right": ((0, 1, 0), (0, 1, 1), (0, -1, 1), (0, -1, 0)),
    "left": ((1, 1, 1), (1, 1, 0), (1, -1, 0), (1, -1, 1)),
    "top": ((0, 1, 0), (1, 1, 0), (1, 1, 1), (0, 1, 1)),
    "bottom": ((0, -1, 1), (1, -1, 1), (1, -1, 0), (0, -1, 0)),
}

_FACE_NORMAL = {
    "front": (0, 0, 1),
    "back": (0, 0, -1),
    "right": (-1, 0, 0),
    "left": (1, 0, 0),
    "top": (0, 1, 0),
    "bottom": (0, -1, 0),
}


def _uv_faces(u: int, v: int, w: int, h: int, d: int) -> dict[str, tuple[int, int, int, int]]:
    """Return the six UV rectangles for a box of width w, height h, depth d."""
    return {
        "top": (u + d, v, w, d),
        "bottom": (u + d + w, v, w, d),
        "right": (u, v + d, d, h),
        "front": (u + d, v + d, w, h),
        "left": (u + d + w, v + d, d, h),
        "back": (u + d + w + d, v + d, w, h),
    }


def _part(
    center: tuple[float, float, float],
    size: tuple[float, float, float],
    u: int,
    v: int,
    inflate: float = 0.0,
) -> list[dict]:
    cx, cy, cz = center
    w, h, d = size
    if inflate:
        w += inflate * 2
        h += inflate * 2
        d += inflate * 2
    faces = _uv_faces(u, v, int(round(size[0])), int(round(size[1])), int(round(size[2])))
    result = []
    for name, corners in _FACE_CORNERS.items():
        points = []
        for sx, sy, sz in corners:
            points.append(
                (
                    cx + (sx * 2 - 1) * w / 2,
                    cy + (sy * 2 - 1) * h / 2,
                    cz + (sz * 2 - 1) * d / 2,
                )
            )
        result.append(
            {
                "name": name,
                "points": points,
                "uv": faces[name],
                "normal": _FACE_NORMAL[name],
                "shade": _SHADE[name],
            }
        )
    return result


def _build_parts(model: str) -> list[dict]:
    arm = 3 if model == "slim" else 4
    arm_x = 4 + arm / 2
    parts = [
        # head
        *_part((0, 28, 0), (8, 8, 8), 0, 0),
        *_part((0, 28, 0), (8, 8, 8), 32, 0, 0.5),
        # torso
        *_part((0, 18, 0), (8, 12, 4), 16, 16),
        *_part((0, 18, 0), (8, 12, 4), 16, 32, 0.5),
        # right arm (character's right = negative x)
        *_part((-arm_x, 18, 0), (arm, 12, 4), 40, 16),
        *_part((-arm_x, 18, 0), (arm, 12, 4), 40, 32, 0.5),
        # left arm
        *_part((arm_x, 18, 0), (arm, 12, 4), 32, 48),
        *_part((arm_x, 18, 0), (arm, 12, 4), 48, 48, 0.5),
        # right leg
        *_part((-2, 6, 0), (4, 12, 4), 0, 16),
        *_part((-2, 6, 0), (4, 12, 4), 0, 32, 0.5),
        # left leg
        *_part((2, 6, 0), (4, 12, 4), 16, 48),
        *_part((2, 6, 0), (4, 12, 4), 0, 48, 0.5),
    ]
    return parts


def _rotate(point: tuple[float, float, float], yaw: float, pitch: float) -> tuple[float, float, float]:
    x, y, z = point
    cy, sy = math.cos(yaw), math.sin(yaw)
    x1 = x * cy + z * sy
    z1 = -x * sy + z * cy
    cp, sp = math.cos(pitch), math.sin(pitch)
    y1 = y * cp - z1 * sp
    z2 = y * sp + z1 * cp
    return x1, y1, z2


def _affine_face(
    skin: Image.Image,
    quad: list[tuple[float, float]],
    uv: tuple[int, int, int, int],
) -> tuple[Image.Image, tuple[int, int], Image.Image]:
    """Map a texture rectangle onto a screen parallelogram."""
    x0, y0 = quad[0]
    x1, y1 = quad[1]
    x3, y3 = quad[3]
    u, v, tw, th = uv

    ax, ay = (x1 - x0) / tw, (y1 - y0) / tw
    bx, by = (x3 - x0) / th, (y3 - y0) / th
    det = ax * by - ay * bx
    if abs(det) < 1e-9:
        return Image.new("RGBA", (1, 1), (0, 0, 0, 0)), (0, 0), Image.new("L", (1, 1), 0)

    xs = [p[0] for p in quad]
    ys = [p[1] for p in quad]
    left = int(math.floor(min(xs))) - 1
    top = int(math.floor(min(ys))) - 1
    right = int(math.ceil(max(xs))) + 1
    bottom = int(math.ceil(max(ys))) + 1
    bw, bh = max(1, right - left), max(1, bottom - top)

    # output (x, y) -> texture (u + sx, v + sy)
    a = by / det
    b = -bx / det
    d = -ay / det
    e = ax / det
    c = (by * (left - x0) - bx * (top - y0)) / det + u
    f = (-ay * (left - x0) + ax * (top - y0)) / det + v

    face = skin.transform(
        (bw, bh),
        Image.AFFINE,
        (a, b, c, d, e, f),
        resample=Image.NEAREST,
        fillcolor=(0, 0, 0, 0),
    )
    mask = Image.new("L", (bw, bh), 0)
    ImageDraw.Draw(mask).polygon(
        [(px - left, py - top) for px, py in quad],
        fill=255,
    )
    return face, (left, top), mask


def render_skin(
    png: bytes,
    model: str = "classic",
    width: int = 320,
    height: int = 430,
    yaw: float = -0.48,
    pitch: float = 0.10,
    supersample: int = 3,
) -> Image.Image:
    """Render a skin into a transparent RGBA image."""
    try:
        skin = Image.open(io.BytesIO(png)).convert("RGBA")
    except Exception:
        skin = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    if skin.size != (64, 64):
        modern = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        modern.paste(skin.crop((0, 0, min(64, skin.width), min(64, skin.height))), (0, 0))
        skin = modern

    ss = max(1, int(supersample))
    canvas = Image.new("RGBA", (width * ss, height * ss), (0, 0, 0, 0))
    scale = min(canvas.width * 0.78 / 19.0, canvas.height * 0.84 / 34.0)
    cx = canvas.width / 2
    cy = canvas.height / 2 + canvas.height * 0.035

    # soft contact shadow
    shadow_w = max(8, int(10.5 * scale))
    shadow_h = max(3, int(2.3 * scale))
    shadow = Image.new("RGBA", (shadow_w * 3, shadow_h * 3), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).ellipse(
        (shadow_w, shadow_h, shadow_w * 2, shadow_h * 2),
        fill=(0, 0, 0, 105),
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(max(1, shadow_h // 2)))
    canvas.alpha_composite(
        shadow,
        (int(cx - shadow.width / 2), int(cy + 16 * scale - shadow.height / 2)),
    )

    faces = []
    for part in _build_parts(model):
        points = [_rotate(p, yaw, pitch) for p in part["points"]]
        normal = _rotate(part["normal"], yaw, pitch)
        if normal[2] <= 0.001:
            continue
        projected = [(cx + p[0] * scale, cy - p[1] * scale) for p in points]
        depth = sum(p[2] for p in points) / 4
        faces.append((depth, projected, part["uv"], part["shade"]))
    faces.sort(key=lambda item: item[0])

    for _depth, quad, uv, shade in faces:
        face, position, mask = _affine_face(skin, quad, uv)
        if shade != 1.0:
            face = ImageEnhance.Brightness(face).enhance(shade)
        alpha = face.getchannel("A")
        combined = ImageChops.multiply(alpha, mask)
        canvas.paste(face, position, combined)

    if ss > 1:
        canvas = canvas.resize((width, height), Image.LANCZOS)
    return canvas


def _safe_key(value: str) -> str:
    digest = hashlib.sha1(value.encode("utf-8", "replace")).hexdigest()[:12]
    cleaned = "".join(ch for ch in value.lower() if ch.isalnum() or ch in "_-")[:24]
    return f"{cleaned}-{digest}" if cleaned else digest


def cache_path(skin_id: str, model: str) -> Path:
    return CACHE_DIR / f"{RENDER_VERSION}_{_safe_key(skin_id)}_{model}.png"


def bundled_path(skin_id: str, model: str) -> Path:
    return resource_path(
        f"assets/catalog_renders/{RENDER_VERSION}_{_safe_key(skin_id)}_{model}.png"
    )


def ensure_render(png: bytes, skin_id: str, model: str = "classic") -> Path:
    """Return a cached PNG path, generating it when missing."""
    model = "slim" if model == "slim" else "classic"
    target = cache_path(skin_id, model)
    if target.is_file() and target.stat().st_size > 0:
        return target
    bundled = bundled_path(skin_id, model)
    if bundled.is_file() and bundled.stat().st_size > 0:
        return bundled
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    image = render_skin(png, model, RENDER_SIZE[0], RENDER_SIZE[1])
    tmp = target.with_suffix(f".{os.getpid()}.tmp.png")
    with _LOCK:
        try:
            image.save(tmp, format="PNG", optimize=True)
            os.replace(tmp, target)
        except OSError:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            return target
    return target


def render_data_url(png: bytes, skin_id: str, model: str = "classic") -> str:
    try:
        path = ensure_render(png, skin_id, model)
        return data_url(path.read_bytes())
    except Exception:
        return ""


def data_url(png: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def head_png(png: bytes, size: int = 64) -> bytes:
    """Front head with the hat overlay, for the profile card."""
    try:
        skin = Image.open(io.BytesIO(png)).convert("RGBA")
    except Exception:
        skin = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    if skin.size != (64, 64):
        modern = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        modern.paste(skin.crop((0, 0, min(64, skin.width), min(64, skin.height))), (0, 0))
        skin = modern
    head = skin.crop((8, 8, 16, 16))
    hat = skin.crop((40, 8, 48, 16))
    head.alpha_composite(hat)
    head = head.resize((size, size), Image.NEAREST)
    out = io.BytesIO()
    head.save(out, format="PNG")
    return out.getvalue()


def head_data_url(png: bytes, size: int = 64) -> str:
    try:
        return data_url(head_png(png, size))
    except Exception:
        return ""
