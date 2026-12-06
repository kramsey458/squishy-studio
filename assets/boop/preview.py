"""Pure-CPU software renderer for Boop preview PNGs.

Uses only NumPy and Pillow (no GPU / WebGL / matplotlib) to render clean,
anti-aliased shaded views of Boop's surface mesh from front, side,
three-quarter, and top angles, including a subtle ground grid at y = 0 and
markers at the facial anchor positions.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any
import numpy as np
from PIL import Image


# Friendly pastel palette per body part (R, G, B in [0, 1]) so proportions and
# part boundaries read clearly while Boop still looks adorable and cohesive.
PART_COLORS: dict[str, tuple[float, float, float]] = {
    "head": (0.98, 0.56, 0.52),    # warm coral-peach
    "torso": (0.97, 0.52, 0.48),   # matching warm coral
    "pelvis": (0.94, 0.47, 0.44),  # slightly deeper coral
    "arm_l": (0.99, 0.62, 0.56),   # soft coral-pink
    "arm_r": (0.99, 0.62, 0.56),
    "leg_l": (0.93, 0.46, 0.44),
    "leg_r": (0.93, 0.46, 0.44),
}


def _look_at(eye: np.ndarray, target: np.ndarray, up: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    fwd = target - eye
    fwd = fwd / np.linalg.norm(fwd)
    right = np.cross(fwd, up)
    if np.linalg.norm(right) < 1e-6:
        # Top view fallback
        right = np.array([1.0, 0.0, 0.0], dtype=np.float64)
    else:
        right = right / np.linalg.norm(right)
    cam_up = np.cross(right, fwd)
    return right, cam_up, fwd


def _render_view(
    verts: np.ndarray,
    surf_tris: np.ndarray,
    tri_part: np.ndarray,
    part_names: list[str],
    face_anchors: dict[str, Any],
    eye: tuple[float, float, float],
    target: tuple[float, float, float],
    up: tuple[float, float, float],
    ortho_half_height: float = 0.25,
    width: int = 560,
    height: int = 560,
    ssaa: int = 2,
) -> Image.Image:
    """Orthographic z-buffer renderer with smooth vertex normals, studio lighting,
    subtle wireframe tint, floor grid at y = 0, and face anchor eyes/mouth."""
    w = width * ssaa
    h = height * ssaa

    eye_v = np.asarray(eye, dtype=np.float64)
    tgt_v = np.asarray(target, dtype=np.float64)
    up_v = np.asarray(up, dtype=np.float64)
    right, cam_up, fwd = _look_at(eye_v, tgt_v, up_v)

    aspect = w / float(h)
    half_h = ortho_half_height
    half_w = half_h * aspect

    # Background vertical studio gradient (soft warm cream-slate)
    yy = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None, None]
    bg_top = np.array([0.93, 0.95, 0.98], dtype=np.float32)
    bg_bot = np.array([0.84, 0.87, 0.91], dtype=np.float32)
    color_buf = (bg_top * (1.0 - yy) + bg_bot * yy) * np.ones((1, w, 1), dtype=np.float32)
    z_buf = np.full((h, w), np.inf, dtype=np.float32)

    # Render subtle ground plane grid at y = 0 when camera looks down at it
    if abs(fwd[1]) > 0.08:
        px = (np.arange(w, dtype=np.float64) + 0.5) / w * 2.0 - 1.0
        py = 1.0 - (np.arange(h, dtype=np.float64) + 0.5) / h * 2.0
        gx, gy = np.meshgrid(px * half_w, py * half_h)
        # Ray origin for each pixel: eye + gx*right + gy*cam_up, direction: fwd
        oy = eye_v[1] + gx * right[1] + gy * cam_up[1]
        t_plane = -oy / fwd[1]
        hit = t_plane > 0.0
        wx = eye_v[0] + gx * right[0] + gy * cam_up[0] + t_plane * fwd[0]
        wz = eye_v[2] + gx * right[2] + gy * cam_up[2] + t_plane * fwd[2]
        in_pad = hit & (np.abs(wx) <= 0.30) & (np.abs(wz) <= 0.30)
        if np.any(in_pad):
            # 5 cm grid lines
            grid_x = np.abs(((wx + 0.025) % 0.05) - 0.025) < 0.0012
            grid_z = np.abs(((wz + 0.025) % 0.05) - 0.025) < 0.0012
            axis_line = (np.abs(wx) < 0.0016) | (np.abs(wz) < 0.0016)
            # Soft contact shadow under Boop's feet
            r_shadow = np.sqrt((np.abs(wx) - 0.074) ** 2 + (wz - 0.008) ** 2)
            shadow = np.clip((r_shadow - 0.028) / 0.055, 0.0, 1.0)
            floor_col = np.array([0.89, 0.90, 0.92], dtype=np.float32)
            grid_col = np.array([0.75, 0.78, 0.82], dtype=np.float32)
            axis_col = np.array([0.64, 0.68, 0.74], dtype=np.float32)

            fc = np.broadcast_to(floor_col, (h, w, 3)).copy()
            fc[grid_x | grid_z] = grid_col
            fc[axis_line] = axis_col
            fc = fc * (0.78 + 0.22 * shadow[:, :, None].astype(np.float32))

            # Radial fade at edge of floor pad
            rad = np.sqrt(wx * wx + wz * wz)
            fade = np.clip(1.0 - (rad - 0.22) / 0.08, 0.0, 1.0).astype(np.float32)
            mask = in_pad & (fade > 0.0)
            color_buf[mask] = color_buf[mask] * (1.0 - fade[mask, None]) + fc[mask] * fade[mask, None]
            z_buf[mask] = t_plane[mask].astype(np.float32)

    # Compute smooth area-weighted vertex normals
    v0 = verts[surf_tris[:, 0]]
    v1 = verts[surf_tris[:, 1]]
    v2 = verts[surf_tris[:, 2]]
    fn = np.cross(v1 - v0, v2 - v0)
    v_normals = np.zeros_like(verts, dtype=np.float64)
    np.add.at(v_normals, surf_tris[:, 0], fn)
    np.add.at(v_normals, surf_tris[:, 1], fn)
    np.add.at(v_normals, surf_tris[:, 2], fn)
    vn_len = np.linalg.norm(v_normals, axis=1, keepdims=True)
    v_normals = v_normals / np.maximum(vn_len, 1e-12)

    # Project all vertices into camera orthographic space
    rel = verts - eye_v[None, :]
    cx = rel @ right
    cy = rel @ cam_up
    cz = rel @ fwd

    sx = (cx / half_w * 0.5 + 0.5) * w
    sy = (0.5 - cy / half_h * 0.5) * h

    # Lighting directions in world space
    key_dir = np.array([0.45, 0.75, 0.48], dtype=np.float64)
    key_dir /= np.linalg.norm(key_dir)
    fill_dir = np.array([-0.65, 0.25, 0.72], dtype=np.float64)
    fill_dir /= np.linalg.norm(fill_dir)
    rim_dir = np.array([0.0, 0.45, -0.89], dtype=np.float64)
    rim_dir /= np.linalg.norm(rim_dir)
    view_dir = -fwd

    # Precompute part RGB table
    part_rgb = np.array([PART_COLORS.get(name, (0.95, 0.55, 0.50)) for name in part_names], dtype=np.float64)

    # Rasterize surface triangles
    for ti in range(len(surf_tris)):
        i0, i1, i2 = int(surf_tris[ti, 0]), int(surf_tris[ti, 1]), int(surf_tris[ti, 2])
        # Backface cull in world space
        if float(np.dot(fn[ti], fwd)) > 0.0:
            continue

        x0, y0, z0 = sx[i0], sy[i0], cz[i0]
        x1, y1, z1 = sx[i1], sy[i1], cz[i1]
        x2, y2, z2 = sx[i2], sy[i2], cz[i2]

        min_x = max(0, int(np.floor(min(x0, x1, x2))))
        max_x = min(w - 1, int(np.ceil(max(x0, x1, x2))))
        min_y = max(0, int(np.floor(min(y0, y1, y2))))
        max_y = min(h - 1, int(np.ceil(max(y0, y1, y2))))
        if min_x > max_x or min_y > max_y:
            continue

        denom = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
        if abs(denom) < 1e-8:
            continue
        inv_d = 1.0 / denom

        xs = np.arange(min_x, max_x + 1, dtype=np.float64) + 0.5
        ys = np.arange(min_y, max_y + 1, dtype=np.float64) + 0.5
        px_g, py_g = np.meshgrid(xs, ys)

        w0 = ((y1 - y2) * (px_g - x2) + (x2 - x1) * (py_g - y2)) * inv_d
        w1 = ((y2 - y0) * (px_g - x2) + (x0 - x2) * (py_g - y2)) * inv_d
        w2 = 1.0 - w0 - w1

        inside = (w0 >= -1e-5) & (w1 >= -1e-5) & (w2 >= -1e-5)
        if not np.any(inside):
            continue

        z_interp = (w0 * z0 + w1 * z1 + w2 * z2).astype(np.float32)
        sub_z = z_buf[min_y : max_y + 1, min_x : max_x + 1]
        vis = inside & (z_interp < sub_z)
        if not np.any(vis):
            continue

        # Interpolated normal
        n0, n1, n2 = v_normals[i0], v_normals[i1], v_normals[i2]
        nx = w0[vis] * n0[0] + w1[vis] * n1[0] + w2[vis] * n2[0]
        ny = w0[vis] * n0[1] + w1[vis] * n1[1] + w2[vis] * n2[1]
        nz = w0[vis] * n0[2] + w1[vis] * n1[2] + w2[vis] * n2[2]
        nlen = np.sqrt(nx * nx + ny * ny + nz * nz)
        nlen = np.maximum(nlen, 1e-12)
        nx /= nlen
        ny /= nlen
        nz /= nlen

        # Soft subsurface-style studio shading (key + fill + hemisphere + Fresnel rim)
        nd_key = np.clip(nx * key_dir[0] + ny * key_dir[1] + nz * key_dir[2], 0.0, 1.0)
        nd_fill = np.clip(nx * fill_dir[0] + ny * fill_dir[1] + nz * fill_dir[2], 0.0, 1.0)
        nd_rim = np.clip(nx * rim_dir[0] + ny * rim_dir[1] + nz * rim_dir[2], 0.0, 1.0)
        nd_view = np.clip(nx * view_dir[0] + ny * view_dir[1] + nz * view_dir[2], 0.0, 1.0)
        fresnel = (1.0 - nd_view) ** 2.6

        # Specular highlight (gummy/vinyl sheen)
        half_v = key_dir + view_dir
        half_v /= np.linalg.norm(half_v)
        spec = np.clip(nx * half_v[0] + ny * half_v[1] + nz * half_v[2], 0.0, 1.0) ** 24.0

        hemi = 0.24 + 0.16 * (0.5 * ny + 0.5)
        diff = hemi + 0.58 * nd_key + 0.20 * nd_fill
        base = part_rgb[int(tri_part[ti])]

        # Subtle mesh edge outline to inspect triangulation uniformity
        min_bary = np.minimum(np.minimum(w0[vis], w1[vis]), w2[vis])
        wire = np.clip(min_bary / 0.055, 0.0, 1.0)
        wire_tint = 0.86 + 0.14 * wire

        rgb = (
            base[None, :] * diff[:, None] * wire_tint[:, None]
            + np.array([1.0, 0.96, 0.94]) * (0.20 * spec[:, None] + 0.16 * fresnel[:, None] * (0.4 + 0.6 * nd_rim[:, None]))
        )
        rgb = np.clip(rgb, 0.0, 1.0).astype(np.float32)

        sub_z[vis] = z_interp[vis]
        sub_c = color_buf[min_y : max_y + 1, min_x : max_x + 1]
        sub_c[vis] = rgb

    # Overlay cute expressive eyes and smile at exact face anchor positions (if visible)
    def draw_sphere_badge(
        pos: np.ndarray,
        radius_m: float,
        col: tuple[float, float, float],
        highlight: bool = False,
    ) -> None:
        r_vec = pos - eye_v
        cx_p = float(r_vec @ right)
        cy_p = float(r_vec @ cam_up)
        cz_p = float(r_vec @ fwd)
        sx_p = (cx_p / half_w * 0.5 + 0.5) * w
        sy_p = (0.5 - cy_p / half_h * 0.5) * h
        rad_px = radius_m / half_h * (0.5 * h)
        x_lo = max(0, int(np.floor(sx_p - rad_px - 1)))
        x_hi = min(w - 1, int(np.ceil(sx_p + rad_px + 1)))
        y_lo = max(0, int(np.floor(sy_p - rad_px - 1)))
        y_hi = min(h - 1, int(np.ceil(sy_p + rad_px + 1)))
        if x_lo > x_hi or y_lo > y_hi:
            return
        xs = np.arange(x_lo, x_hi + 1, dtype=np.float64) + 0.5
        ys = np.arange(y_lo, y_hi + 1, dtype=np.float64) + 0.5
        gx, gy = np.meshgrid(xs - sx_p, ys - sy_p)
        r2 = (gx * gx + gy * gy) / max(rad_px * rad_px, 1e-6)
        inside = r2 <= 1.0
        z_sphere = (cz_p - radius_m * np.sqrt(np.maximum(0.0, 1.0 - r2))).astype(np.float32)
        sub_z = z_buf[y_lo : y_hi + 1, x_lo : x_hi + 1]
        vis = inside & (z_sphere < sub_z + 0.005)
        if not np.any(vis):
            return
        sub_c = color_buf[y_lo : y_hi + 1, x_lo : x_hi + 1]
        c_arr = np.broadcast_to(np.array(col, dtype=np.float32), sub_c.shape).copy()
        if highlight:
            # Cute glossy eye catchlight
            hl = ((gx + 0.30 * rad_px) ** 2 + (gy + 0.32 * rad_px) ** 2) < (0.28 * rad_px) ** 2
            c_arr[hl] = np.array([1.0, 1.0, 1.0], dtype=np.float32)
        sub_c[vis] = c_arr[vis]
        sub_z[vis] = np.minimum(sub_z[vis], z_sphere[vis])

    for eye_key in ("eye_l", "eye_r"):
        if eye_key in face_anchors:
            p_eye = np.asarray(face_anchors[eye_key]["rest_pos"], dtype=np.float64)
            # Tuck sphere center slightly inward so eyes look smoothly embedded in profile view
            p_eye_draw = p_eye - np.array([0.0, 0.0, 0.0042], dtype=np.float64)
            draw_sphere_badge(p_eye_draw, 0.0105, (0.12, 0.11, 0.14), highlight=True)

    if "mouth" in face_anchors and "mouth_right" in face_anchors and "mouth_up" in face_anchors:
        pm = np.asarray(face_anchors["mouth"]["rest_pos"], dtype=np.float64)
        pr = np.asarray(face_anchors["mouth_right"]["rest_pos"], dtype=np.float64)
        pu = np.asarray(face_anchors["mouth_up"]["rest_pos"], dtype=np.float64)
        r_hat = pr - pm
        r_hat /= max(float(np.linalg.norm(r_hat)), 1e-9)
        u_hat = pu - pm
        u_hat /= max(float(np.linalg.norm(u_hat)), 1e-9)
        # Draw a friendly curved smile arc out of small dots
        for s_t in np.linspace(-1.0, 1.0, 9):
            arc_p = pm + r_hat * (0.015 * s_t) + u_hat * (0.0045 * (s_t * s_t - 0.5))
            draw_sphere_badge(arc_p, 0.0036, (0.22, 0.12, 0.14), highlight=False)

    # Downsample SSAA and gamma-encode
    img_arr = color_buf.reshape(height, ssaa, width, ssaa, 3).mean(axis=(1, 3))
    img_arr = np.clip(img_arr, 0.0, 1.0) ** (1.0 / 2.2)
    img_u8 = np.round(img_arr * 255.0).astype(np.uint8)
    return Image.fromarray(img_u8, mode="RGB")


def render_boop_previews(
    verts: np.ndarray,
    surf_tris: np.ndarray,
    tri_part: np.ndarray,
    part_names: list[str],
    face_anchors: dict[str, Any],
    out_dir: str | Path,
) -> list[Path]:
    """Render front, side, three_quarter, and top preview PNGs (< 200 KB each)."""
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    center = (0.0, 0.20, 0.0)

    views = {
        "front.png": ((0.0, 0.21, 1.2), center, (0.0, 1.0, 0.0), 0.245),
        "side.png": ((1.2, 0.21, 0.0), center, (0.0, 1.0, 0.0), 0.245),
        "three_quarter.png": ((0.82, 0.34, 0.92), center, (0.0, 1.0, 0.0), 0.255),
        "top.png": ((0.0, 1.4, 0.001), (0.0, 0.20, 0.0), (0.0, 0.0, -1.0), 0.23),
    }

    written: list[Path] = []
    for filename, (eye, tgt, up, half_h) in views.items():
        img = _render_view(
            verts=verts,
            surf_tris=surf_tris,
            tri_part=tri_part,
            part_names=part_names,
            face_anchors=face_anchors,
            eye=eye,
            target=tgt,
            up=up,
            ortho_half_height=half_h,
            width=480,
            height=480,
            ssaa=2,
        )
        p = out_path / filename
        img.save(p, format="PNG", optimize=True, compress_level=9)
        written.append(p)
    return written
