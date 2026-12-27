# Released under the MIT License. See LICENSE for details.
"""Arena controller, analytic octagon ricochet geometry, and progressive shrinking."""

from __future__ import annotations

import math
import weakref
from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable

import bascenev1 as bs

from bascenev1lib.poopsquad.constants import (
    CENTER_HEX_APOTHEM,
    CENTER_HEX_RADIUS,
    HEXAGON_NORMALS,
    KILL_ZONE_Y,
    MIDDLE_OUTER_APOTHEM,
    MUZZLE_OFFSET,
    OCTAGON_NORMALS,
    OUTER_WALL_APOTHEM,
    PROJECTILE_WALL_INSET,
)

if TYPE_CHECKING:
    from bascenev1lib.maps import PoopSquadOctagon


@dataclass
class RayHit:
    """Result of an analytic 2D ray intersection against the octagonal enclosure."""

    distance: float
    hit_x: float
    hit_z: float
    normal_x: float
    normal_z: float
    reflect_dx: float
    reflect_dz: float
    wall_index: int


def is_inside_octagon(x: float, z: float, apothem: float) -> bool:
    """Return True if XZ coordinate lies within axis-aligned regular octagon."""
    for nx, nz in OCTAGON_NORMALS:
        if x * nx + z * nz > apothem:
            return False
    return True


def is_inside_center_hex(x: float, z: float, margin: float = 0.0) -> bool:
    """Return True if XZ coordinate lies inside the permanent center hexagon."""
    apothem = max(0.2, CENTER_HEX_APOTHEM - margin)
    for nx, nz in HEXAGON_NORMALS:
        if x * nx + z * nz > apothem:
            return False
    return True


def clamp_to_octagon(x: float, z: float, apothem: float) -> tuple[float, float]:
    """Clamp XZ coordinate smoothly inside an octagon of given apothem."""
    scale = 1.0
    for nx, nz in OCTAGON_NORMALS:
        d = x * nx + z * nz
        if d > apothem and d > 1e-6:
            scale = min(scale, apothem / d)
    return (x * scale, z * scale)


def raycast_outer_walls(
    ox: float,
    oz: float,
    dx: float,
    dz: float,
    *,
    inset: float = PROJECTILE_WALL_INSET,
) -> RayHit | None:
    """Exact convex half-space intersection against the 8 permanent outer walls."""
    dlen = math.hypot(dx, dz)
    if dlen < 1e-8:
        return None
    dx /= dlen
    dz /= dlen

    bound = OUTER_WALL_APOTHEM - inset
    best_t = 1e9
    best_k = -1
    best_nx = 0.0
    best_nz = 0.0

    for k, (nx_out, nz_out) in enumerate(OCTAGON_NORMALS):
        denom = dx * nx_out + dz * nz_out
        if denom > 1e-6:
            num = bound - (ox * nx_out + oz * nz_out)
            t = num / denom
            if t < best_t:
                best_t = t
                best_k = k
                best_nx = -nx_out  # Inward wall normal
                best_nz = -nz_out

    if best_k < 0:
        return None

    t_hit = max(0.0, best_t)
    hx = ox + dx * t_hit
    hz = oz + dz * t_hit
    # Pull infinitesimally off wall along inward normal so chained bounces never re-hit
    hx_safe, hz_safe = clamp_to_octagon(hx + best_nx * 1e-4, hz + best_nz * 1e-4, bound - 1e-4)

    # Reflection formula: R = D - 2 * dot(D, N) * N
    dot_dn = dx * best_nx + dz * best_nz
    rx = dx - 2.0 * dot_dn * best_nx
    rz = dz - 2.0 * dot_dn * best_nz
    rlen = math.hypot(rx, rz) or 1.0
    rx /= rlen
    rz /= rlen

    return RayHit(
        distance=t_hit,
        hit_x=hx_safe,
        hit_z=hz_safe,
        normal_x=best_nx,
        normal_z=best_nz,
        reflect_dx=rx,
        reflect_dz=rz,
        wall_index=best_k,
    )


def trace_ricochet_path(
    ox: float,
    oz: float,
    dx: float,
    dz: float,
    *,
    max_bounces: int = 3,
    max_distance: float = 95.0,
    inset: float = PROJECTILE_WALL_INSET,
) -> list[tuple[float, float]]:
    """Trace segmented XZ polyline points `[start, bounce1, bounce2, ..., end]`."""
    dlen = math.hypot(dx, dz)
    if dlen < 1e-8:
        return [(ox, oz)]
    cx, cz = ox, oz
    cdx, cdz = dx / dlen, dz / dlen
    pts: list[tuple[float, float]] = [(cx, cz)]
    remaining = max_distance

    for _ in range(max_bounces + 1):
        if remaining <= 0.05:
            break
        hit = raycast_outer_walls(cx, cz, cdx, cdz, inset=inset)
        if hit is None:
            pts.append((cx + cdx * remaining, cz + cdz * remaining))
            break
        if hit.distance >= remaining:
            pts.append((cx + cdx * remaining, cz + cdz * remaining))
            break
        pts.append((hit.hit_x, hit.hit_z))
        remaining -= hit.distance
        cx, cz = hit.hit_x, hit.hit_z
        cdx, cdz = hit.reflect_dx, hit.reflect_dz

    return pts


def safe_muzzle_origin(
    px: float,
    pz: float,
    dx: float,
    dz: float,
    *,
    offset: float = MUZZLE_OFFSET,
    inset: float = PROJECTILE_WALL_INSET,
) -> tuple[float, float]:
    """Compute projectile/aim-ray launch point guaranteed strictly inside outer walls."""
    dlen = math.hypot(dx, dz) or 1.0
    ndx, ndz = dx / dlen, dz / dlen
    bound = OUTER_WALL_APOTHEM - inset - 0.04
    cx, cz = clamp_to_octagon(px, pz, bound)
    ox = cx + ndx * offset
    oz = cz + ndz * offset
    if not is_inside_octagon(ox, oz, bound):
        ox, oz = clamp_to_octagon(ox, oz, bound)
    return (ox, oz)


class PoopSquadArenaController:
    """Manages active arena rings, floor shrinking animations, and fall checks."""

    def __init__(self, map_obj: PoopSquadOctagon) -> None:
        self._map: PoopSquadOctagon | None = map_obj
        self._outer_intact = True
        self._middle_intact = True
        self._shrinking = False
        self._cancelled = False
        self._shrink_timer: bs.Timer | None = None

    def cleanup(self) -> None:
        """Cancel pending shrink timers and release map reference."""
        self._cancelled = True
        self._shrink_timer = None
        self._shrinking = False
        self._map = None

    @property
    def outer_intact(self) -> bool:
        return self._outer_intact

    @property
    def middle_intact(self) -> bool:
        return self._middle_intact

    @property
    def is_shrinking(self) -> bool:
        return self._shrinking

    def current_safe_apothem(self, margin: float = 0.8) -> float:
        """Approximate safe inner radius for spawning and bot navigation."""
        if self._outer_intact:
            return OUTER_WALL_APOTHEM - margin
        if self._middle_intact:
            return MIDDLE_OUTER_APOTHEM - margin
        return max(1.2, CENTER_HEX_APOTHEM - margin)

    def is_point_on_active_floor(self, x: float, z: float, margin: float = 0.0) -> bool:
        """True if XZ point rests over a non-collapsed floor section."""
        if self._outer_intact:
            return is_inside_octagon(x, z, OUTER_WALL_APOTHEM - margin)
        if self._middle_intact:
            return is_inside_octagon(x, z, MIDDLE_OUTER_APOTHEM - margin)
        return is_inside_center_hex(x, z, margin=margin)

    def is_point_below_kill_zone(self, x: float, y: float, z: float) -> bool:
        """True if player fell off remaining platform into abyss."""
        return y <= KILL_ZONE_Y

    def get_active_spawn_points(self, count: int) -> list[tuple[float, float, float]]:
        """Generate `count` well-separated equidistant spawn points inside current floor."""
        r = min(self.current_safe_apothem(margin=1.5), 11.8)
        pts: list[tuple[float, float, float]] = []
        for i in range(max(1, count)):
            ang = (i * 2.0 * math.pi) / max(1, count)
            pts.append((r * math.cos(ang), 0.75, r * math.sin(ang)))
        return pts

    def restore_rings(self) -> None:
        """Recreate collapsed outer/middle ring terrain nodes for match restarts."""
        if self._map is None:
            return
        from bascenev1lib.gameutils import SharedObjects

        self._shrink_timer = None
        self._cancelled = False
        shared = SharedObjects.get()
        if not self._map.outer_ring_node or not self._map.outer_ring_node.exists():
            self._map.outer_ring_node = bs.newnode(
                'terrain',
                attrs={
                    'collision_mesh': self._map.preloaddata['outer_col'],
                    'mesh': self._map.preloaddata['outer_mesh'],
                    'color_texture': self._map.preloaddata['outer_tex'],
                    'materials': [shared.footing_material],
                },
            )
        if not self._map.middle_ring_node or not self._map.middle_ring_node.exists():
            self._map.middle_ring_node = bs.newnode(
                'terrain',
                attrs={
                    'collision_mesh': self._map.preloaddata['middle_col'],
                    'mesh': self._map.preloaddata['middle_mesh'],
                    'color_texture': self._map.preloaddata['middle_tex'],
                    'materials': [shared.footing_material],
                },
            )
        self._outer_intact = True
        self._middle_intact = True
        self._shrinking = False

    def next_shrink_target(self) -> str | None:
        """Return `'outer'`, `'middle'`, or None if only center remains."""
        if self._outer_intact:
            return 'outer'
        if self._middle_intact:
            return 'middle'
        return None

    def trigger_next_shrink(
        self,
        *,
        warning_duration: float = 0.85,
        fall_duration: float = 1.15,
        on_complete: Callable[[str | None], None] | None = None,
    ) -> str | None:
        """Warn, pulse, detach collision, and drop the outermost active floor ring.

        NOTE: Outer chain-link fence wall mesh & collision stay permanently intact!
        """
        target = self.next_shrink_target()
        if target is None or self._map is None:
            if on_complete is not None:
                bs.pushcall(bs.CallStrict(on_complete, None))
            return None

        self._cancelled = False
        self._shrinking = True
        node = (
            self._map.outer_ring_node
            if target == 'outer'
            else self._map.middle_ring_node
        )

        # Flash warning color pulse before detaching collider & dropping
        if node and node.exists():
            bs.animate_array(
                node,
                'color',
                3,
                {
                    0.0: (1.0, 1.0, 1.0),
                    0.18: (1.45, 0.35, 0.25),
                    0.36: (1.0, 1.0, 1.0),
                    0.54: (1.55, 0.28, 0.20),
                    0.72: (1.0, 0.45, 0.30),
                },
                loop=False,
            )

        self_ref = weakref.ref(self)

        def _drop_ring() -> None:
            ctrl = self_ref()
            if ctrl is None or ctrl._cancelled:
                return
            if target == 'outer':
                ctrl._outer_intact = False
            elif target == 'middle':
                ctrl._middle_intact = False

            if node and node.exists():
                # Remove collision immediately so any player still on ring falls!
                node.collision_mesh = None
                bs.animate_array(
                    node,
                    'position',
                    3,
                    {
                        0.0: (0.0, 0.0, 0.0),
                        0.22: (0.0, -0.5, 0.0),
                        fall_duration: (0.0, -24.0, 0.0),
                    },
                )
                bs.animate_array(
                    node,
                    'rotate',
                    3,
                    {
                        0.0: (0.0, 0.0, 0.0),
                        fall_duration: (6.0 if target == 'outer' else -6.0, 0.0, 4.0),
                    },
                )

            def _finish() -> None:
                c2 = self_ref()
                if c2 is None or c2._cancelled:
                    return
                if node and node.exists():
                    node.delete()
                c2._shrink_timer = None
                c2._shrinking = False
                if on_complete is not None:
                    on_complete(target)

            ctrl._shrink_timer = bs.Timer(fall_duration + 0.05, _finish)

        self._shrink_timer = bs.Timer(warning_duration, _drop_ring)
        return target
