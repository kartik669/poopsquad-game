"""Asset generator for PoopSquad Octagonal Ricochet Arena, weapon, textures & sounds.

Generates:
- .bob (visual) and .cob (ODE trimesh collision) files via bacommontools.meshcompile
- .dds (DXT1 opaque / DXT5 alpha) industrial textures with mipmaps
- .ogg PoopSquad custom sound effects (fire, ricochet, shrink_warn, eliminated)

Automatically mirrors outputs across:
- ballistica/src/assets/ba_data/
- ballistica/ba_data/
- ballistica/build/windows/Debug_x64/ba_data/
"""

from __future__ import annotations

import math
import os
import shutil
import struct
import sys
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = REPO_ROOT / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from bacommontools.meshcompile import compile_collision_mesh, compile_mesh  # noqa: E402

# Single source of truth arena geometry constants (matches Python simulation!).
OUTER_WALL_APOTHEM = 16.0
MIDDLE_OUTER_APOTHEM = 9.8
CENTER_HEX_RADIUS = 5.0
FLOOR_Y = 0.0
FLOOR_THICKNESS = 0.70

MIRROR_ROOTS = [
    REPO_ROOT / "src" / "assets" / "ba_data",
    REPO_ROOT / "ba_data",
    REPO_ROOT / "build" / "windows" / "Debug_x64" / "ba_data",
]


# ---------------------------------------------------------------------------
# Fast NumPy DXT1 / DDS Writer (with full mipmap chain for dds.cc compliance)
# ---------------------------------------------------------------------------

def _rgb_to_565(rgb: np.ndarray) -> np.ndarray:
    """Convert uint8 RGB [..., 3] to uint16 RGB565."""
    r = (rgb[..., 0].astype(np.uint16) >> 3) << 11
    g = (rgb[..., 1].astype(np.uint16) >> 2) << 5
    b = (rgb[..., 2].astype(np.uint16) >> 3)
    return r | g | b


def _encode_dxt1_mip(img_rgb: np.ndarray) -> bytes:
    """Encode an HxW uint8 RGB array (H, W powers of 2, >=1) into DXT1 blocks."""
    h, w, _ = img_rgb.shape
    pad_h = max(4, h)
    pad_w = max(4, w)
    if h < 4 or w < 4:
        padded = np.zeros((pad_h, pad_w, 3), dtype=np.uint8)
        for py in range(pad_h):
            for px in range(pad_w):
                padded[py, px] = img_rgb[py % h, px % w]
        img_rgb = padded
        h, w = pad_h, pad_w

    bh, bw = h // 4, w // 4
    # Reshape into blocks [bh, bw, 16, 3]
    blocks = (
        img_rgb.reshape(bh, 4, bw, 4, 3)
        .transpose(0, 2, 1, 3, 4)
        .reshape(bh * bw, 16, 3)
    )
    bf = blocks.astype(np.float32)

    # Luminance endpoints via min/max along luma axis inside each 4x4 block.
    luma = 0.299 * bf[:, :, 0] + 0.587 * bf[:, :, 1] + 0.114 * bf[:, :, 2]
    idx_max = np.argmax(luma, axis=1)
    idx_min = np.argmin(luma, axis=1)
    nblk = blocks.shape[0]
    ar = np.arange(nblk)
    c0_rgb = blocks[ar, idx_max]  # [N, 3]
    c1_rgb = blocks[ar, idx_min]  # [N, 3]

    c0 = _rgb_to_565(c0_rgb)
    c1 = _rgb_to_565(c1_rgb)

    # Ensure 4-color DXT1 mode (c0 > c1); handle flat blocks safely.
    swap = c0 < c1
    c0_f = np.where(swap, c1, c0)
    c1_f = np.where(swap, c0, c1)
    c0_rgb_f = np.where(swap[:, None], c1_rgb, c0_rgb).astype(np.float32)
    c1_rgb_f = np.where(swap[:, None], c0_rgb, c1_rgb).astype(np.float32)

    same = c0_f == c1_f
    # Decode quantized 565 palette for exact distance matching.
    def unpack_565(val: np.ndarray) -> np.ndarray:
        r = ((val >> 11) & 31) * (255.0 / 31.0)
        g = ((val >> 5) & 63) * (255.0 / 63.0)
        b = (val & 31) * (255.0 / 31.0)
        return np.stack([r, g, b], axis=-1)

    p0 = unpack_565(c0_f)
    p1 = unpack_565(c1_f)
    p2 = (2.0 * p0 + p1) / 3.0
    p3 = (p0 + 2.0 * p1) / 3.0

    # When c0 == c1, DXT1 uses 3-color mode where index 2 = avg, index 3 = black.
    # For flat blocks all pixels match index 0 anyway!
    palette = np.stack([p0, p1, p2, p3], axis=1)  # [N, 4, 3]
    diff = bf[:, :, None, :] - palette[:, None, :, :]  # [N, 16, 4, 3]
    dist2 = np.sum(diff * diff, axis=-1)  # [N, 16, 4]
    best = np.argmin(dist2, axis=-1).astype(np.uint32)  # [N, 16]
    best = np.where(same[:, None], np.uint32(0), best)

    # Pack 16 2-bit indices little-endian into uint32.
    shifts = (np.arange(16, dtype=np.uint32) * 2)[None, :]
    bits = np.bitwise_or.reduce(best << shifts, axis=1)

    out = np.empty(nblk, dtype=np.dtype([("c0", "<u2"), ("c1", "<u2"), ("idx", "<u4")]))
    out["c0"] = c0_f
    out["c1"] = c1_f
    out["idx"] = bits
    return out.tobytes()


def write_dds_dxt1(path: Path, img_rgb: np.ndarray) -> None:
    """Write an uncompressed->DXT1 DDS file with full mipmap chain."""
    h, w, _ = img_rgb.shape
    assert (h & (h - 1)) == 0 and (w & (w - 1)) == 0

    mips = []
    cur = img_rgb
    cw, ch = w, h
    while True:
        mips.append(_encode_dxt1_mip(cur))
        if cw == 1 and ch == 1:
            break
        nw = max(1, cw // 2)
        nh = max(1, ch // 2)
        if cw > 1 and ch > 1:
            cur = (
                cur.reshape(nh, 2, nw, 2, 3)
                .astype(np.float32)
                .mean(axis=(1, 3))
                .round()
                .clip(0, 255)
                .astype(np.uint8)
            )
        elif cw > 1:
            cur = cur.reshape(ch, nw, 2, 3).astype(np.float32).mean(axis=2).astype(np.uint8)
        else:
            cur = cur.reshape(nh, 2, cw, 3).astype(np.float32).mean(axis=1).astype(np.uint8)
        cw, ch = nw, nh

    mip_count = len(mips)
    linear_size = len(mips[0])
    # DDS header = 128 bytes total (dwMagic 4 + DDS_HEADER 124).
    # Caps/flags matching dds.cc: DDSD_CAPS(1)|HEIGHT(2)|WIDTH(4)|PIXELFORMAT(0x1000)|MIPMAPCOUNT(0x20000)|LINEARSIZE(0x80000)
    dw_flags = 0x1 | 0x2 | 0x4 | 0x1000 | 0x20000 | 0x80000
    caps1 = 0x1000 | 0x8 | 0x400000  # TEXTURE | COMPLEX | MIPMAP
    header = struct.pack(
        "<4s7I11I8I5I",
        b"DDS ",
        124,           # dwSize
        dw_flags,
        h,
        w,
        linear_size,
        0,             # dwDepth
        mip_count,
        *([0] * 11),   # dwReserved1
        32,            # ddspf.dwSize
        0x4,           # DDPF_FOURCC
        int.from_bytes(b"DXT1", "little"),
        0, 0, 0, 0, 0,
        caps1,
        0, 0, 0, 0,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.write(header)
        for m in mips:
            f.write(m)


# ---------------------------------------------------------------------------
# Procedural High-Contrast Industrial / PoopSquad Textures
# ---------------------------------------------------------------------------

def _make_textures(tex_dir: Path) -> None:
    size = 512
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    u = xx / size
    v = yy / size

    # 1. Outer Floor Ring: Industrial dark steel perforated hex plates + green neon grid seams
    def build_outer_floor() -> np.ndarray:
        img = np.zeros((size, size, 3), dtype=np.float32)
        # Base dark slate gunmetal
        img[:, :, 0] = 44.0
        img[:, :, 1] = 52.0
        img[:, :, 2] = 58.0

        # Subtle metallic micro-grain
        rng = np.random.default_rng(101)
        grain = rng.normal(0.0, 4.5, (size, size))
        for c in range(3):
            img[:, :, c] += grain

        # Hexagonal perforation dot matrix (24x24 cells)
        scale_x = 18.0
        scale_y = scale_x / math.sqrt(3.0)
        gx = (u * scale_x) % 1.0 - 0.5
        gy = (v * scale_y) % 1.0 - 0.5
        # Offset alternating rows
        row = np.floor(v * scale_y)
        gx2 = ((u * scale_x + 0.5 * (row % 2)) % 1.0) - 0.5
        r_dot = np.sqrt(gx2 * gx2 + (gy * 1.15) ** 2)
        hole = np.clip((0.23 - r_dot) * 18.0, 0.0, 1.0)
        rim = np.clip(1.0 - np.abs(r_dot - 0.25) * 26.0, 0.0, 1.0)
        # Dark perforated holes + bright metallic rim
        img *= (1.0 - 0.68 * hole)[:, :, None]
        img += rim[:, :, None] * np.array([18.0, 22.0, 24.0])

        # Plate seam lines & PoopSquad glowing green accents along radial UV edges
        tile_u = np.minimum(u * 4 % 1.0, 1.0 - (u * 4 % 1.0))
        tile_v = np.minimum(v * 4 % 1.0, 1.0 - (v * 4 % 1.0))
        seam = np.clip(1.0 - np.minimum(tile_u, tile_v) * 45.0, 0.0, 1.0)
        img *= (1.0 - 0.55 * seam)[:, :, None]

        # Green PoopSquad perimeter/radial glow lines (UV v near 0 or 1 = inner/outer ring rim)
        edge_glow = np.clip(1.0 - np.minimum(v, 1.0 - v) * 28.0, 0.0, 1.0)
        img = img * (1.0 - edge_glow[:, :, None]) + edge_glow[:, :, None] * np.array([45.0, 235.0, 75.0])
        return np.clip(img, 0, 255).astype(np.uint8)

    # 2. Middle Floor Ring: Brushed heavy industrial bronze/steel hazard diamond tread
    def build_middle_floor() -> np.ndarray:
        img = np.zeros((size, size, 3), dtype=np.float32)
        img[:, :, 0] = 74.0
        img[:, :, 1] = 78.0
        img[:, :, 2] = 72.0

        # Brushed diagonal tread diamond pattern
        diag1 = np.abs(np.sin((u + v) * math.pi * 16.0))
        diag2 = np.abs(np.sin((u - v) * math.pi * 16.0))
        ridge = np.maximum(np.power(diag1, 8.0), np.power(diag2, 8.0))
        img += ridge[:, :, None] * np.array([40.0, 44.0, 36.0])

        # Subtle industrial grid panels
        seam = np.clip(1.0 - np.minimum(np.minimum(u * 6 % 1, 1 - u * 6 % 1), np.minimum(v * 6 % 1, 1 - v * 6 % 1)) * 42.0, 0.0, 1.0)
        img *= (1.0 - 0.45 * seam)[:, :, None]

        # Amber/Lime warning stripe border along inner & outer ring seam (v edge)
        border = np.clip(1.0 - np.minimum(v, 1.0 - v) * 22.0, 0.0, 1.0)
        hazard = (((u * 20.0 + v * 6.0) % 1.0) < 0.5).astype(np.float32)
        stripe_col = np.where(
            hazard[:, :, None] > 0.5,
            np.array([220.0, 185.0, 35.0]),
            np.array([34.0, 38.0, 34.0]),
        )
        img = img * (1.0 - 0.85 * border[:, :, None]) + 0.85 * border[:, :, None] * stripe_col
        return np.clip(img, 0, 255).astype(np.uint8)

    # 3. Center Hexagonal Platform: High-contrast obsidian steel + vibrant PoopSquad neon green ring & emblem
    def build_center_floor() -> np.ndarray:
        img = np.zeros((size, size, 3), dtype=np.float32)
        img[:, :, 0] = 32.0
        img[:, :, 1] = 44.0
        img[:, :, 2] = 40.0

        du = u - 0.5
        dv = v - 0.5
        dist = np.sqrt(du * du + dv * dv)
        # Isometric hex distance aligned cleanly for 0..1 planar map
        ax = np.abs(du)
        ay = np.abs(dv)
        hex_d = np.maximum(ay, ax * 0.8660254 + ay * 0.5) * 2.0  # ~0 at center, ~1 at hex edge

        # Inner metallic grid lines
        grid = np.clip(1.0 - np.minimum(np.abs(np.sin(u * math.pi * 12)), np.abs(np.sin(v * math.pi * 12))) * 24.0, 0.0, 1.0)
        img += grid[:, :, None] * np.array([14.0, 28.0, 20.0])

        # Center radial highlight
        glow_core = np.clip(1.0 - dist * 3.0, 0.0, 1.0)
        img += (glow_core ** 2)[:, :, None] * np.array([25.0, 95.0, 42.0])

        # Bright emerald-green PoopSquad neon rim near outer hex boundary (0.85..0.98)
        ring1 = np.clip(1.0 - np.abs(hex_d - 0.86) * 28.0, 0.0, 1.0)
        ring2 = np.clip(1.0 - np.abs(hex_d - 0.42) * 32.0, 0.0, 1.0)
        ring = np.maximum(ring1, ring2 * 0.75)
        img = img * (1.0 - ring[:, :, None]) + ring[:, :, None] * np.array([65.0, 250.0, 95.0])
        return np.clip(img, 0, 255).astype(np.uint8)

    # 4. Industrial Fence / Beams Texture: Dark carbon steel & weathered chrome ribs
    def build_fence_tex() -> np.ndarray:
        img = np.zeros((size, size, 3), dtype=np.float32)
        img[:, :, 0] = 52.0
        img[:, :, 1] = 58.0
        img[:, :, 2] = 64.0
        rib = np.abs(np.sin(u * math.pi * 24.0)) * 18.0
        img += rib[:, :, None]
        # Green neon top/mid accent line
        neon = np.clip(1.0 - np.abs(v - 0.5) * 30.0, 0.0, 1.0) * 0.35
        img += neon[:, :, None] * np.array([40.0, 220.0, 80.0])
        return np.clip(img, 0, 255).astype(np.uint8)

    # 5. Blaster Texture: Dark tactical body + glowing toxic-green energy tank accent
    def build_blaster_tex() -> np.ndarray:
        img = np.zeros((size, size, 3), dtype=np.float32)
        # Left half u < 0.5: matte dark gunmetal + brown-gold poop trim
        # Right half u >= 0.5: glowing neon-green plasma core
        gunmetal = np.array([48.0, 54.0, 62.0])
        plasma = np.array([60.0, 245.0, 75.0])
        mask = (u >= 0.5).astype(np.float32)[:, :, None]
        img = gunmetal * (1.0 - mask) + plasma * mask
        stripe = np.clip(1.0 - np.abs(v - 0.25) * 20.0, 0.0, 1.0) * (1.0 - mask[:, :, 0])
        img += stripe[:, :, None] * np.array([150.0, 105.0, 45.0])
        return np.clip(img, 0, 255).astype(np.uint8)

    write_dds_dxt1(tex_dir / "poopsquad_floor_outer.dds", build_outer_floor())
    write_dds_dxt1(tex_dir / "poopsquad_floor_middle.dds", build_middle_floor())
    write_dds_dxt1(tex_dir / "poopsquad_floor_center.dds", build_center_floor())
    write_dds_dxt1(tex_dir / "poopsquad_fence.dds", build_fence_tex())
    write_dds_dxt1(tex_dir / "poopsquad_blaster.dds", build_blaster_tex())


# ---------------------------------------------------------------------------
# 3D Geometry Builder Helpers (guaranteed outward CCW winding)
# ---------------------------------------------------------------------------

class MeshBuilder:
    """Clean OBJ builder enforcing outward normals & valid UVs."""

    def __init__(self) -> None:
        self.verts: list[tuple[float, float, float]] = []
        self.uvs: list[tuple[float, float]] = []
        self.norms: list[tuple[float, float, float]] = []
        self.faces: list[list[tuple[int, int, int]]] = []

    def add_tri(
        self,
        p0: tuple[float, float, float],
        p1: tuple[float, float, float],
        p2: tuple[float, float, float],
        uv0: tuple[float, float],
        uv1: tuple[float, float],
        uv2: tuple[float, float],
        desired_normal: tuple[float, float, float] | None = None,
    ) -> None:
        ax, ay, az = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
        bx, by, bz = p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2]
        cx = ay * bz - az * by
        cy = az * bx - ax * bz
        cz = ax * by - ay * bx
        clen = math.sqrt(cx * cx + cy * cy + cz * cz)
        if clen < 1e-8:
            return
        nx, ny, nz = cx / clen, cy / clen, cz / clen
        if desired_normal is not None:
            dot = nx * desired_normal[0] + ny * desired_normal[1] + nz * desired_normal[2]
            if dot < 0.0:
                p1, p2 = p2, p1
                uv1, uv2 = uv2, uv1
                nx, ny, nz = -nx, -ny, -nz

        v0 = len(self.verts) + 1
        self.verts.extend([p0, p1, p2])
        t0 = len(self.uvs) + 1
        self.uvs.extend([uv0, uv1, uv2])
        n0 = len(self.norms) + 1
        self.norms.append((nx, ny, nz))
        self.faces.append([(v0, t0, n0), (v0 + 1, t0 + 1, n0), (v0 + 2, t0 + 2, n0)])

    def add_quad(
        self,
        p0: tuple[float, float, float],
        p1: tuple[float, float, float],
        p2: tuple[float, float, float],
        p3: tuple[float, float, float],
        uv0: tuple[float, float],
        uv1: tuple[float, float],
        uv2: tuple[float, float],
        uv3: tuple[float, float],
        desired_normal: tuple[float, float, float],
    ) -> None:
        self.add_tri(p0, p1, p2, uv0, uv1, uv2, desired_normal)
        self.add_tri(p0, p2, p3, uv0, uv2, uv3, desired_normal)

    def add_prism_box(
        self,
        center: tuple[float, float, float],
        yaw_rad: float,
        hx: float,
        hy: float,
        hz: float,
        u0: float = 0.0,
        u1: float = 0.45,
        v0: float = 0.0,
        v1: float = 1.0,
    ) -> None:
        """Add an oriented box centered at `center` rotated around Y."""
        cx, cy, cz = center
        c = math.cos(yaw_rad)
        s = math.sin(yaw_rad)

        def xf(lx: float, ly: float, lz: float) -> tuple[float, float, float]:
            return (cx + lx * c - lz * s, cy + ly, cz + lx * s + lz * c)

        def nxf(lx: float, ly: float, lz: float) -> tuple[float, float, float]:
            return (lx * c - lz * s, ly, lx * s + lz * c)

        corners = [
            xf(-hx, -hy, hz),   # 0: +z bottom-left
            xf(hx, -hy, hz),    # 1: +z bottom-right
            xf(hx, hy, hz),     # 2: +z top-right
            xf(-hx, hy, hz),    # 3: +z top-left
            xf(-hx, -hy, -hz),  # 4: -z bottom-left
            xf(hx, -hy, -hz),   # 5: -z bottom-right
            xf(hx, hy, -hz),    # 6: -z top-right
            xf(-hx, hy, -hz),   # 7: -z top-left
        ]
        faces = [
            (0, 1, 2, 3, nxf(0, 0, 1)),
            (5, 4, 7, 6, nxf(0, 0, -1)),
            (3, 2, 6, 7, nxf(0, 1, 0)),
            (4, 5, 1, 0, nxf(0, -1, 0)),
            (1, 5, 6, 2, nxf(1, 0, 0)),
            (4, 0, 3, 7, nxf(-1, 0, 0)),
        ]
        for a, b, d, e, n in faces:
            self.add_quad(
                corners[a], corners[b], corners[d], corners[e],
                (u0, v0), (u1, v0), (u1, v1), (u0, v1), n
            )

    def add_strut(
        self,
        a: tuple[float, float, float],
        b: tuple[float, float, float],
        half_w: float,
        u0: float = 0.0,
        u1: float = 1.0,
    ) -> None:
        """Add a 3D beam/bar segment between a and b with square cross section."""
        dx, dy, dz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        length = math.sqrt(dx * dx + dy * dy + dz * dz)
        if length < 1e-6:
            return
        tx, ty, tz = dx / length, dy / length, dz / length
        # Pick non-collinear up vector
        if abs(ty) < 0.9:
            ux, uy, uz = 0.0, 1.0, 0.0
        else:
            ux, uy, uz = 1.0, 0.0, 0.0
        # side = normalize(t x u)
        sx = ty * uz - tz * uy
        sy = tz * ux - tx * uz
        sz = tx * uy - ty * ux
        slen = math.sqrt(sx * sx + sy * sy + sz * sz)
        sx, sy, sz = sx / slen, sy / slen, sz / slen
        # binorm = s x t
        bx = sy * tz - sz * ty
        by = sz * tx - sx * tz
        bz = sx * ty - sy * tx

        def pt(base: tuple[float, float, float], cs: float, cb: float) -> tuple[float, float, float]:
            return (
                base[0] + sx * cs * half_w + bx * cb * half_w,
                base[1] + sy * cs * half_w + by * cb * half_w,
                base[2] + sz * cs * half_w + bz * cb * half_w,
            )

        offsets = [(-1, -1), (1, -1), (1, 1), (-1, 1)]
        norm_dirs = [(0, -1), (1, 0), (0, 1), (-1, 0)]
        ring_a = [pt(a, ox, oy) for ox, oy in offsets]
        ring_b = [pt(b, ox, oy) for ox, oy in offsets]
        for idx in range(4):
            nxt = (idx + 1) % 4
            nox, noy = norm_dirs[idx]
            dn = (sx * nox + bx * noy, sy * nox + by * noy, sz * nox + bz * noy)
            self.add_quad(
                ring_a[idx], ring_a[nxt], ring_b[nxt], ring_b[idx],
                (u0, 0.0), (u1, 0.0), (u1, 1.0), (u0, 1.0), dn
            )

    def write_obj(self, path: Path) -> None:
        with open(path, "w", encoding="utf-8") as f:
            f.write("# PoopSquad Generated Mesh\n")
            for x, y, z in self.verts:
                f.write(f"v {x:.6f} {y:.6f} {z:.6f}\n")
            for u, v in self.uvs:
                f.write(f"vt {u:.6f} {v:.6f}\n")
            for nx, ny, nz in self.norms:
                f.write(f"vn {nx:.6f} {ny:.6f} {nz:.6f}\n")
            for face in self.faces:
                f.write("f " + " ".join(f"{vi}/{ti}/{ni}" for vi, ti, ni in face) + "\n")


# ---------------------------------------------------------------------------
# Polygon Point Generators (Shared between Visual .bob and Collision .cob)
# ---------------------------------------------------------------------------

def _octagon_point_at_angle(apothem: float, angle: float) -> tuple[float, float]:
    """Intersection of ray at `angle` with flat-sided regular octagon of given apothem."""
    # Each of the 8 faces i=0..7 has outward normal angle i*pi/4 -> dot <= apothem.
    cx, cz = math.cos(angle), math.sin(angle)
    best_t = 1e9
    for k in range(8):
        na = k * (math.pi / 4.0)
        dot = cx * math.cos(na) + cz * math.sin(na)
        if dot > 1e-6:
            t = apothem / dot
            if t < best_t:
                best_t = t
    return (best_t * cx, best_t * cz)


def _hexagon_point_at_angle(radius: float, angle: float) -> tuple[float, float]:
    """Intersection of ray at `angle` with flat-top/bottom regular hexagon (vertex circumradius)."""
    apothem = radius * math.cos(math.pi / 6.0)
    cx, cz = math.cos(angle), math.sin(angle)
    best_t = 1e9
    for k in range(6):
        na = (k + 0.5) * (math.pi / 3.0)
        dot = cx * math.cos(na) + cz * math.sin(na)
        if dot > 1e-6:
            t = apothem / dot
            if t < best_t:
                best_t = t
    return (best_t * cx, best_t * cz)


def _octagon_corners(apothem: float) -> list[tuple[float, float]]:
    r_vert = apothem / math.cos(math.pi / 8.0)
    return [
        (r_vert * math.cos((k - 0.5) * (math.pi / 4.0)), r_vert * math.sin((k - 0.5) * (math.pi / 4.0)))
        for k in range(8)
    ]


def _hexagon_corners(radius: float) -> list[tuple[float, float]]:
    return [
        (radius * math.cos(k * (math.pi / 3.0)), radius * math.sin(k * (math.pi / 3.0)))
        for k in range(6)
    ]


# ---------------------------------------------------------------------------
# Arena Mesh Builders
# ---------------------------------------------------------------------------

def _build_ring_slab(
    outer_fn,
    inner_fn,
    *,
    outer_inset: float = 0.0,
    inner_outset: float = 0.0,
    y_top: float = FLOOR_Y,
    y_bot: float = FLOOR_Y - FLOOR_THICKNESS,
    subdivs: int = 24,
    uv_scale: float = 0.25,
) -> MeshBuilder:
    """Build closed annular ring slab with guaranteed clean UVs and outward normals.

    Notice `subdivs=24` evenly divides BOTH 8 (octagon corners at 22.5 + k*45? Use 48
    segments at exact multiples so both octagon vertices (15deg step = 360/24 -> 48 gives 7.5deg,
    including 22.5deg!) AND hexagon vertices (60deg -> 6*8=48 -> 0, 60, 120!) are hit EXACTLY!
    """
    assert subdivs % 48 == 0
    mb = MeshBuilder()
    angles = [(i * 2.0 * math.pi) / subdivs for i in range(subdivs)]

    # Recompute points on ring cleanly preserving exact corners.
    outer_pts = [outer_fn(a) for a in angles]
    inner_pts = [inner_fn(a) for a in angles]

    # Apply tiny visual gap ONLY when requested (visual slab), zero gap for .cob collider.
    def shrink_radial(pt: tuple[float, float], delta: float) -> tuple[float, float]:
        if delta == 0.0:
            return pt
        r = math.hypot(pt[0], pt[1])
        if r < 1e-6:
            return pt
        s = max(0.05, (r + delta) / r)
        return (pt[0] * s, pt[1] * s)

    outer_pts = [shrink_radial(p, outer_inset) for p in outer_pts]
    inner_pts = [shrink_radial(p, inner_outset) for p in inner_pts]

    for i in range(subdivs):
        ni = (i + 1) % subdivs
        ox0, oz0 = outer_pts[i]
        ox1, oz1 = outer_pts[ni]
        ix0, iz0 = inner_pts[i]
        ix1, iz1 = inner_pts[ni]

        # v = 0 near inner border, v = 1 near outer border -> highlights edge glow stripes!
        # Keep u within [0, 1] per octagonal/hexagonal sector (6 quads per sector for subdivs=48).
        sec_idx = i % 6
        u0 = sec_idx / 6.0
        u1 = (sec_idx + 1) / 6.0

        # Top surface (+Y)
        mb.add_quad(
            (ix0, y_top, iz0),
            (ox0, y_top, oz0),
            (ox1, y_top, oz1),
            (ix1, y_top, iz1),
            (u0, 0.0), (u0, 1.0), (u1, 1.0), (u1, 0.0),
            (0.0, 1.0, 0.0),
        )
        # Bottom surface (-Y)
        mb.add_quad(
            (ix0, y_bot, iz0),
            (ix1, y_bot, iz1),
            (ox1, y_bot, oz1),
            (ox0, y_bot, oz0),
            (0.2, 0.2), (0.8, 0.2), (0.8, 0.8), (0.2, 0.8),
            (0.0, -1.0, 0.0),
        )
        # Outer vertical rim
        dxo, dzo = ox1 - ox0, oz1 - oz0
        lo = math.hypot(dxo, dzo) or 1.0
        no = (dzo / lo, 0.0, -dxo / lo)  # Radial outward candidate; add_quad verifies dot!
        # Compute radial midpoint direction to guarantee true outward normal
        mx, mz = (ox0 + ox1) * 0.5, (oz0 + oz1) * 0.5
        if no[0] * mx + no[2] * mz < 0:
            no = (-no[0], 0.0, -no[2])
        mb.add_quad(
            (ox0, y_bot, oz0),
            (ox1, y_bot, oz1),
            (ox1, y_top, oz1),
            (ox0, y_top, oz0),
            (0.2, 0.2), (0.8, 0.2), (0.8, 0.8), (0.2, 0.8),
            no,
        )
        # Inner vertical rim (faces inward toward origin)
        dxi, dzi = ix1 - ix0, iz1 - iz0
        li = math.hypot(dxi, dzi) or 1.0
        ni_n = (dzi / li, 0.0, -dxi / li)
        mxi, mzi = (ix0 + ix1) * 0.5, (iz0 + iz1) * 0.5
        if ni_n[0] * mxi + ni_n[2] * mzi > 0:
            ni_n = (-ni_n[0], 0.0, -ni_n[2])
        mb.add_quad(
            (ix0, y_bot, iz0),
            (ix0, y_top, iz0),
            (ix1, y_top, iz1),
            (ix1, y_bot, iz1),
            (0.2, 0.2), (0.2, 0.8), (0.8, 0.8), (0.8, 0.2),
            ni_n,
        )

    return mb


def _build_center_hex_slab(
    radius: float,
    *,
    y_top: float = FLOOR_Y,
    y_bot: float = FLOOR_Y - FLOOR_THICKNESS,
) -> MeshBuilder:
    mb = MeshBuilder()
    pts = _hexagon_corners(radius)

    def to_uv(x: float, z: float) -> tuple[float, float]:
        return (0.5 + x / (radius * 2.05), 0.5 + z / (radius * 2.05))

    for i in range(6):
        ni = (i + 1) % 6
        x0, z0 = pts[i]
        x1, z1 = pts[ni]
        # Top triangle fan from center
        mb.add_tri(
            (0.0, y_top, 0.0),
            (x0, y_top, z0),
            (x1, y_top, z1),
            (0.5, 0.5),
            to_uv(x0, z0),
            to_uv(x1, z1),
            (0.0, 1.0, 0.0),
        )
        # Bottom triangle fan
        mb.add_tri(
            (0.0, y_bot, 0.0),
            (x1, y_bot, z1),
            (x0, y_bot, z0),
            (0.5, 0.5),
            to_uv(x1, z1),
            to_uv(x0, z0),
            (0.0, -1.0, 0.0),
        )
        # Side skirt
        mx, mz = (x0 + x1) * 0.5, (z0 + z1) * 0.5
        ml = math.hypot(mx, mz) or 1.0
        nout = (mx / ml, 0.0, mz / ml)
        mb.add_quad(
            (x0, y_bot, z0),
            (x1, y_bot, z1),
            (x1, y_top, z1),
            (x0, y_top, z0),
            (0.1, 0.1), (0.9, 0.1), (0.9, 0.9), (0.1, 0.9),
            nout,
        )
    return mb


def _build_fence_visual() -> MeshBuilder:
    """Build industrial octagonal enclosure fence:
    - Outer heavy perimeter steel sill & girders (does NOT overlap floor surface)
    - 8 robust corner structural pillars with PoopSquad green top lights
    - 8 industrial top & lower beams
    - 3D diagonal chain-link diamond lattice wire between rails
    """
    mb = MeshBuilder()
    corners_in = _octagon_corners(OUTER_WALL_APOTHEM)
    corners_mid = _octagon_corners(OUTER_WALL_APOTHEM + 0.35)
    corners_out = _octagon_corners(OUTER_WALL_APOTHEM + 0.95)

    # Corner support pillars (large dark industrial towers)
    for k, (cx, cz) in enumerate(corners_mid):
        yaw = (k - 0.5) * (math.pi / 4.0)
        # Main column
        mb.add_prism_box((cx, 1.05, cz), yaw, 0.42, 2.25, 0.42, u0=0.05, u1=0.35, v0=0.0, v1=0.4)
        # Base footing block
        mb.add_prism_box((cx, -0.45, cz), yaw, 0.54, 0.55, 0.54, u0=0.05, u1=0.35, v0=0.0, v1=0.4)
        # Glowing green PoopSquad beacon cap on top (UV around v=0.5 catches neon stripe!)
        mb.add_prism_box((cx, 3.38, cz), yaw, 0.32, 0.16, 0.32, u0=0.4, u1=0.6, v0=0.48, v1=0.52)

    # 8 fence edges
    for k in range(8):
        p0 = corners_in[k]
        p1 = corners_in[(k + 1) % 8]
        q0 = corners_out[k]
        q1 = corners_out[(k + 1) % 8]
        pm = ((p0[0] + p1[0]) * 0.5, (p0[1] + p1[1]) * 0.5)
        qm = ((q0[0] + q1[0]) * 0.5, (q0[1] + q1[1]) * 0.5)

        ex, ez = p1[0] - p0[0], p1[1] - p0[1]
        elen = math.hypot(ex, ez)
        tx, tz = ex / elen, ez / elen

        # Edge center slightly outside wall line so collision face sits at apothem=16.0
        mx = (p0[0] + p1[0]) * 0.5
        mz = (p0[1] + p1[1]) * 0.5
        ml = math.hypot(mx, mz)
        nx, nz = mx / ml, mz / ml  # outward normal

        def pt_along(frac: float, y: float, radial_off: float) -> tuple[float, float, float]:
            bx = p0[0] * (1.0 - frac) + p1[0] * frac + nx * radial_off
            bz = p0[1] * (1.0 - frac) + p1[1] * frac + nz * radial_off
            return (bx, y, bz)

        yaw = math.atan2(ex, ez)

        # Lower industrial curb beam (y = -0.8 to +0.28, keeps ricochet wall visibly anchored)
        curb_x = mx + nx * 0.38
        curb_z = mz + nz * 0.38
        mb.add_prism_box((curb_x, -0.35, curb_z), yaw, 0.38, 0.55, elen * 0.5, u0=0.05, u1=0.3, v0=0.0, v1=0.35)

        # Top horizontal rail beam (y = 2.65 to 2.95)
        rail_x = mx + nx * 0.20
        rail_z = mz + nz * 0.20
        mb.add_prism_box((rail_x, 2.80, rail_z), yaw, 0.16, 0.15, elen * 0.5, u0=0.05, u1=0.3, v0=0.48, v1=0.52)

        # Intermediate mid horizontal bar (y = 1.48)
        mb.add_prism_box((rail_x, 1.48, rail_z), yaw, 0.08, 0.05, elen * 0.5, u0=0.1, u1=0.3, v0=0.1, v1=0.2)

        # Two intermediate vertical stanchion posts per wall panel
        for pf in (0.333, 0.667):
            px, py, pz = pt_along(pf, 1.50, 0.22)
            mb.add_prism_box((px, py, pz), yaw, 0.11, 1.35, 0.11, u0=0.05, u1=0.3, v0=0.0, v1=0.3)

        # Real 3D diagonal chain-link diamond lattice wires (y = 0.25 to 2.65)
        n_bays = 10
        y_lo, y_hi = 0.22, 2.68
        for bi in range(n_bays):
            f0 = bi / n_bays
            f1 = (bi + 1) / n_bays
            mb.add_strut(pt_along(f0, y_lo, 0.14), pt_along(f1, y_hi, 0.14), 0.028, u0=0.1, u1=0.3)
            mb.add_strut(pt_along(f1, y_lo, 0.14), pt_along(f0, y_hi, 0.14), 0.028, u0=0.1, u1=0.3)

    return mb


def _build_fence_collider() -> MeshBuilder:
    """Solid flat vertical inward collision walls at exact OUTER_WALL_APOTHEM = 16.0."""
    mb = MeshBuilder()
    c_in = _octagon_corners(OUTER_WALL_APOTHEM)
    c_out = _octagon_corners(OUTER_WALL_APOTHEM + 1.5)
    y_bot, y_top = -3.0, 6.0

    for k in range(8):
        nk = (k + 1) % 8
        ix0, iz0 = c_in[k]
        ix1, iz1 = c_in[nk]
        ox0, oz0 = c_out[k]
        ox1, oz1 = c_out[nk]

        # Inward wall normal points toward origin
        mx, mz = (ix0 + ix1) * 0.5, (iz0 + iz1) * 0.5
        ml = math.hypot(mx, mz) or 1.0
        nin = (-mx / ml, 0.0, -mz / ml)
        nout = (mx / ml, 0.0, mz / ml)

        # Inner bouncing face at exact R=16.0
        mb.add_quad((ix0, y_bot, iz0), (ix0, y_top, iz0), (ix1, y_top, iz1), (ix1, y_bot, iz1), (0, 0), (0, 1), (1, 1), (1, 0), nin)
        # Outer face
        mb.add_quad((ox0, y_bot, oz0), (ox1, y_bot, oz1), (ox1, y_top, oz1), (ox0, y_top, oz0), (0, 0), (1, 0), (1, 1), (0, 1), nout)
        # Top cap
        mb.add_quad((ix0, y_top, iz0), (ox0, y_top, oz0), (ox1, y_top, oz1), (ix1, y_top, iz1), (0, 0), (0, 1), (1, 1), (1, 0), (0, 1, 0))
        # Bottom cap
        mb.add_quad((ix0, y_bot, iz0), (ix1, y_bot, iz1), (ox1, y_bot, oz1), (ox0, y_bot, oz0), (0, 0), (1, 0), (1, 1), (0, 1), (0, -1, 0))

    return mb


def _build_kill_zone_collider() -> MeshBuilder:
    """Large flat safety kill-zone box beneath entire arena at Y = -3.0."""
    mb = MeshBuilder()
    mb.add_prism_box((0.0, -3.5, 0.0), 0.0, 26.0, 0.5, 26.0)
    return mb


def _build_blaster_mesh() -> MeshBuilder:
    """Compact PoopSquad Ricochet Blaster silhouette pointing along +Z."""
    mb = MeshBuilder()
    # Receiver body (gunmetal UV u=0.05..0.42)
    mb.add_prism_box((0.0, 0.0, 0.0), 0.0, 0.14, 0.16, 0.34, u0=0.05, u1=0.40, v0=0.2, v1=0.8)
    # Barrel muzzle extending forward (+Z)
    mb.add_prism_box((0.0, 0.05, 0.42), 0.0, 0.09, 0.09, 0.24, u0=0.05, u1=0.40, v0=0.4, v1=0.9)
    # Glowing green Poop energy canister on top (plasma UV u=0.55..0.95)
    mb.add_prism_box((0.0, 0.20, 0.04), 0.0, 0.10, 0.08, 0.20, u0=0.55, u1=0.95, v0=0.1, v1=0.9)
    # Muzzle neon ring
    mb.add_prism_box((0.0, 0.05, 0.62), 0.0, 0.11, 0.11, 0.05, u0=0.55, u1=0.95, v0=0.1, v1=0.9)
    return mb


def _build_projectile_mesh() -> MeshBuilder:
    """Octahedral glowing projectile orb mesh (r = 0.30)."""
    mb = MeshBuilder()
    r = 0.30
    verts = [(r, 0, 0), (-r, 0, 0), (0, r, 0), (0, -r, 0), (0, 0, r), (0, 0, -r)]
    tris = [
        (0, 2, 4), (4, 2, 1), (1, 2, 5), (5, 2, 0),
        (4, 3, 0), (1, 3, 4), (5, 3, 1), (0, 3, 5),
    ]
    for i0, i1, i2 in tris:
        p0, p1, p2 = verts[i0], verts[i1], verts[i2]
        cx = (p0[0] + p1[0] + p2[0]) / 3.0
        cy = (p0[1] + p1[1] + p2[1]) / 3.0
        cz = (p0[2] + p1[2] + p2[2]) / 3.0
        mb.add_tri(p0, p1, p2, (0.6, 0.2), (0.9, 0.2), (0.75, 0.8), (cx, cy, cz))
    return mb


# ---------------------------------------------------------------------------
# Procedural PoopSquad OGG Sound Effects
# ---------------------------------------------------------------------------

def _make_sounds(audio_dir: Path) -> None:
    audio_dir.mkdir(parents=True, exist_ok=True)
    sr = 44100

    # 1. poopsquad_fire.ogg: Punchy compressed air-plop + slime blast (0.35s)
    t = np.linspace(0.0, 0.35, int(sr * 0.35), endpoint=False, dtype=np.float32)
    f_pop = 480.0 * np.exp(-t * 28.0) + 115.0 * np.exp(-t * 6.0) + 65.0
    ph = 2.0 * np.pi * np.cumsum(f_pop) / sr
    wave_fire = (
        0.65 * np.sin(ph)
        + 0.30 * np.sin(2.0 * ph)
        + 0.15 * np.random.default_rng(7).normal(0.0, 1.0, len(t)) * np.exp(-t * 22.0)
    )
    wave_fire *= np.exp(-t * 9.5) * np.minimum(1.0, t / 0.005)
    wave_fire = np.clip(wave_fire * 0.9, -0.95, 0.95).astype(np.float32)
    sf.write(str(audio_dir / "poopsquad_fire.ogg"), wave_fire, sr, format="OGG", subtype="VORBIS")

    # 2. poopsquad_ricochet.ogg: Crisp metallic chain-link ping + wet zing (0.30s)
    t = np.linspace(0.0, 0.30, int(sr * 0.30), endpoint=False, dtype=np.float32)
    f_ping = 1280.0 - 420.0 * np.exp(-t * 18.0) + 45.0 * np.sin(2.0 * np.pi * 45.0 * t)
    ph = 2.0 * np.pi * np.cumsum(f_ping) / sr
    wave_ric = (0.55 * np.sin(ph) + 0.35 * np.sin(1.61 * ph) + 0.25 * np.sin(2.41 * ph))
    wave_ric *= np.exp(-t * 12.0) * np.minimum(1.0, t / 0.003)
    wave_ric = np.clip(wave_ric * 0.85, -0.95, 0.95).astype(np.float32)
    sf.write(str(audio_dir / "poopsquad_ricochet.ogg"), wave_ric, sr, format="OGG", subtype="VORBIS")

    # 3. poopsquad_shrink_warn.ogg: Dual-tone industrial Klaxon alarm + low rumble (0.90s)
    t = np.linspace(0.0, 0.90, int(sr * 0.90), endpoint=False, dtype=np.float32)
    beep = (((t % 0.30) < 0.18).astype(np.float32)) * np.exp(-((t % 0.30) * 4.5))
    horn = 0.55 * np.sin(2.0 * np.pi * 520.0 * t) + 0.45 * np.sin(2.0 * np.pi * 660.0 * t)
    rumble = 0.35 * np.sin(2.0 * np.pi * 78.0 * t)
    wave_warn = (horn * beep * 0.7 + rumble * np.exp(-t * 1.4))
    wave_warn = np.clip(wave_warn * 0.85, -0.95, 0.95).astype(np.float32)
    sf.write(str(audio_dir / "poopsquad_shrink_warn.ogg"), wave_warn, sr, format="OGG", subtype="VORBIS")

    # 4. poopsquad_eliminated.ogg: Comedic wet splat + low raspberry trombone drop (0.75s)
    t = np.linspace(0.0, 0.75, int(sr * 0.75), endpoint=False, dtype=np.float32)
    f_drop = 190.0 * np.exp(-t * 4.2) + 52.0 + 14.0 * np.sin(2.0 * np.pi * 28.0 * t)
    ph = 2.0 * np.pi * np.cumsum(f_drop) / sr
    buzz = np.clip(
        0.55 * np.sin(ph) + 0.35 * np.sin(2.0 * ph) + 0.25 * np.sin(3.0 * ph) + 0.18 * np.sin(4.0 * ph),
        -0.8, 0.8,
    )
    splat_noise = np.random.default_rng(19).normal(0.0, 1.0, len(t)) * np.exp(-t * 16.0) * 0.55
    env = np.minimum(1.0, t / 0.01) * np.exp(-t * 3.8)
    wave_elim = np.clip((buzz * 0.75 + splat_noise) * env, -0.95, 0.95).astype(np.float32)
    sf.write(str(audio_dir / "poopsquad_eliminated.ogg"), wave_elim, sr, format="OGG", subtype="VORBIS")


# ---------------------------------------------------------------------------
# Main Asset Generation + Mirror Sync
# ---------------------------------------------------------------------------

def main() -> None:
    staging = MIRROR_ROOTS[0]
    meshes_dir = staging / "meshes"
    textures_dir = staging / "textures"
    audio_dir = staging / "audio"
    meshes_dir.mkdir(parents=True, exist_ok=True)
    textures_dir.mkdir(parents=True, exist_ok=True)
    audio_dir.mkdir(parents=True, exist_ok=True)

    print("Generating PoopSquad DDS textures...")
    _make_textures(textures_dir)

    print("Generating PoopSquad OGG sound effects...")
    _make_sounds(audio_dir)

    outer_oct = lambda a: _octagon_point_at_angle(OUTER_WALL_APOTHEM, a)
    mid_oct = lambda a: _octagon_point_at_angle(MIDDLE_OUTER_APOTHEM, a)
    center_hex = lambda a: _hexagon_point_at_angle(CENTER_HEX_RADIUS, a)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)

        def emit_bob(name: str, builder: MeshBuilder) -> None:
            obj = tmp_dir / f"{name}.obj"
            builder.write_obj(obj)
            compile_mesh(obj, meshes_dir / f"{name}.bob")

        def emit_cob(name: str, builder: MeshBuilder) -> None:
            obj = tmp_dir / f"{name}.obj"
            builder.write_obj(obj)
            compile_collision_mesh(obj, meshes_dir / f"{name}.cob")

        print("Compiling arena display meshes (.bob) and collision meshes (.cob)...")

        # Outer floor ring (visual has tiny 0.03m seam gap so boundary trim pops; collider seamless)
        emit_bob("poopsquad_arena_outer_ring", _build_ring_slab(outer_oct, mid_oct, outer_inset=-0.02, inner_outset=0.04, subdivs=48))
        emit_cob("poopsquad_arena_outer_ring", _build_ring_slab(outer_oct, mid_oct, outer_inset=0.0, inner_outset=0.0, subdivs=48))

        # Middle floor ring
        emit_bob("poopsquad_arena_middle_ring", _build_ring_slab(mid_oct, center_hex, outer_inset=-0.03, inner_outset=0.04, subdivs=48))
        emit_cob("poopsquad_arena_middle_ring", _build_ring_slab(mid_oct, center_hex, outer_inset=0.0, inner_outset=0.0, subdivs=48))

        # Center hexagonal platform
        emit_bob("poopsquad_arena_center", _build_center_hex_slab(CENTER_HEX_RADIUS - 0.02))
        emit_cob("poopsquad_arena_center", _build_center_hex_slab(CENTER_HEX_RADIUS))

        # Outer permanent octagonal fence & colliders
        emit_bob("poopsquad_arena_fence", _build_fence_visual())
        emit_cob("poopsquad_arena_fence", _build_fence_collider())

        # Bottom kill zone collider
        emit_cob("poopsquad_kill_zone", _build_kill_zone_collider())

        # Weapon & projectile meshes
        emit_bob("poopsquad_blaster", _build_blaster_mesh())
        emit_bob("poopsquad_proj", _build_projectile_mesh())

    generated_meshes = [
        "poopsquad_arena_outer_ring.bob", "poopsquad_arena_outer_ring.cob",
        "poopsquad_arena_middle_ring.bob", "poopsquad_arena_middle_ring.cob",
        "poopsquad_arena_center.bob", "poopsquad_arena_center.cob",
        "poopsquad_arena_fence.bob", "poopsquad_arena_fence.cob",
        "poopsquad_kill_zone.cob",
        "poopsquad_blaster.bob", "poopsquad_proj.bob",
    ]
    generated_textures = [
        "poopsquad_floor_outer.dds", "poopsquad_floor_middle.dds",
        "poopsquad_floor_center.dds", "poopsquad_fence.dds",
        "poopsquad_blaster.dds",
    ]
    generated_audio = [
        "poopsquad_fire.ogg", "poopsquad_ricochet.ogg",
        "poopsquad_shrink_warn.ogg", "poopsquad_eliminated.ogg",
    ]

    def _safe_copy(src: Path, dst: Path) -> None:
        if os.path.exists(dst) and os.path.samefile(src, dst):
            return
        shutil.copy2(src, dst)

    for dst_root in MIRROR_ROOTS[1:]:
        (dst_root / "meshes").mkdir(parents=True, exist_ok=True)
        (dst_root / "textures").mkdir(parents=True, exist_ok=True)
        (dst_root / "audio").mkdir(parents=True, exist_ok=True)
        for fname in generated_meshes:
            _safe_copy(meshes_dir / fname, dst_root / "meshes" / fname)
        for fname in generated_textures:
            _safe_copy(textures_dir / fname, dst_root / "textures" / fname)
        for fname in generated_audio:
            _safe_copy(audio_dir / fname, dst_root / "audio" / fname)

    print(f"Done! Mirrored all generated assets across {len(MIRROR_ROOTS)} ba_data directories.")


if __name__ == "__main__":
    main()
