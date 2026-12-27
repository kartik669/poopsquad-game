# Released under the MIT License. See LICENSE for details.
"""PoopSquad Ricochet Blaster weapon visuals, simultaneous launch, and exact swept resolution."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable, Sequence

import _bascenev1
import bascenev1 as bs

from bascenev1lib.poopsquad.arena import RayHit, raycast_outer_walls, safe_muzzle_origin
from bascenev1lib.poopsquad.constants import (
    AIM_HEIGHT_Y,
    COLOR_POOP_GOLD,
    COLOR_POOP_GREEN,
    COLOR_POOP_RED,
    KILL_ZONE_Y,
    PLAYER_HIT_RADIUS,
    PROJECTILE_MAX_BOUNCES,
    PROJECTILE_MAX_DISTANCE,
    PROJECTILE_RADIUS,
    PROJECTILE_SELF_SAFE_DIST,
    PROJECTILE_SPEED,
    PROJECTILE_WALL_INSET,
)


def _ray_circle_first_hit(
    ox: float,
    oz: float,
    dx: float,
    dz: float,
    max_dist: float,
    cx: float,
    cz: float,
    radius: float,
) -> float | None:
    """Return earliest ray travel distance in `[0, max_dist]` hitting circle `(cx, cz, radius)`."""
    fx = ox - cx
    fz = oz - cz
    c = fx * fx + fz * fz - radius * radius
    if c <= 0.0:
        return 0.0
    b = fx * dx + fz * dz
    if b > 0.0:
        return None
    disc = b * b - c
    if disc < 0.0:
        return None
    t = -b - math.sqrt(disc)
    if 0.0 <= t <= max_dist:
        return t
    return None


def _pair_clash_time(
    p1: ActiveProjectile,
    p2: ActiveProjectile,
    max_tau: float,
    clash_dist: float,
) -> float | None:
    """Return earliest time `tau in [0, max_tau]` when two active projectiles come within `clash_dist`."""
    if max_tau <= 0.0:
        return None
    dpx = p1.x - p2.x
    dpz = p1.z - p2.z
    c = dpx * dpx + dpz * dpz - clash_dist * clash_dist
    if c <= 0.0:
        return 0.0
    dvx = p1.dx * p1.speed - p2.dx * p2.speed
    dvz = p1.dz * p1.speed - p2.dz * p2.speed
    a = dvx * dvx + dvz * dvz
    if a < 1e-8:
        return None
    b = dpx * dvx + dpz * dvz
    if b >= 0.0:
        return None
    disc = b * b - a * c
    if disc < 0.0:
        return None
    t = (-b - math.sqrt(disc)) / a
    if 0.0 <= t <= max_tau:
        return t
    return None


@dataclass
class ShotSpec:
    """Authoritative simultaneous shot parameters locked at the end of AIM_PHASE."""

    shooter_id: str
    origin: tuple[float, float, float]
    direction: tuple[float, float]
    color: tuple[float, float, float] = COLOR_POOP_GREEN
    shooter_actor: Any = None


@dataclass
class TargetState:
    """Snapshot of a currently living combatant targetable by projectiles."""

    target_id: str
    actor: Any
    x: float
    y: float
    z: float
    radius: float = PLAYER_HIT_RADIUS


@dataclass
class ProjectileHitEvent:
    """Recorded hit on a combatant."""

    victim_id: str
    victim_actor: Any
    shooter_id: str
    shooter_actor: Any
    hit_pos: tuple[float, float, float]
    dir_xz: tuple[float, float]
    bounce_count: int


@dataclass
class ActiveProjectile:
    """Simulated ricochet projectile with matching tracer/orb nodes."""

    proj_id: int
    owner_id: str
    owner_actor: Any
    x: float
    y: float
    z: float
    dx: float
    dz: float
    speed: float = PROJECTILE_SPEED
    bounces_left: int = PROJECTILE_MAX_BOUNCES
    bounces_used: int = 0
    distance_remaining: float = PROJECTILE_MAX_DISTANCE
    distance_traveled: float = 0.0
    color: tuple[float, float, float] = COLOR_POOP_GREEN
    trail_points: list[tuple[float, float, float]] = field(default_factory=list)
    prop_node: bs.Node | None = None
    beam_node: bs.Node | None = None
    light_node: bs.Node | None = None
    active: bool = True

    def cleanup_nodes(self) -> None:
        if self.beam_node and self.beam_node.exists():
            _bascenev1.set_node_beam(self.beam_node, [], self.color, 0.0, 0.0)
            self.beam_node.delete()
        if self.prop_node and self.prop_node.exists():
            self.prop_node.delete()
        if self.light_node and self.light_node.exists():
            self.light_node.delete()
        self.beam_node = None
        self.prop_node = None
        self.light_node = None

    def sync_visuals(self) -> None:
        if not self.active:
            return
        pos = (self.x, self.y, self.z)
        if self.prop_node and self.prop_node.exists():
            self.prop_node.position = pos
            self.prop_node.velocity = (self.dx * self.speed, 0.0, self.dz * self.speed)
        if self.light_node and self.light_node.exists():
            self.light_node.position = pos
            self.light_node.color = self.color
        if self.beam_node and self.beam_node.exists():
            pts = self.trail_points[-4:] + [pos]
            _bascenev1.set_node_beam(self.beam_node, pts, self.color, 0.13, 0.96)


class PoopWeaponManager:
    """Manages Poop Ricochet Blaster weapon props and simultaneous tick projectile simulation."""

    def __init__(self) -> None:
        self._ghost_mat = bs.Material()
        self._ghost_mat.add_actions(
            actions=(('modify_part_collision', 'collide', False),)
        )
        self._projectiles: list[ActiveProjectile] = []
        self._next_proj_id = 1
        self._blaster_mesh: bs.Mesh | None = None
        self._blaster_tex: bs.Texture | None = None
        self._proj_mesh: bs.Mesh | None = None
        self._fire_sound: bs.Sound | None = None
        self._ricochet_sound: bs.Sound | None = None
        self._load_assets()

    def _load_assets(self) -> None:
        try:
            self._blaster_mesh = bs.getmesh('poopsquad_blaster')
            self._blaster_tex = bs.gettexture('poopsquad_blaster')
            self._proj_mesh = bs.getmesh('poopsquad_proj')
            self._fire_sound = bs.getsound('poopsquad_fire')
            self._ricochet_sound = bs.getsound('poopsquad_ricochet')
        except Exception:
            pass

    @property
    def has_active_projectiles(self) -> bool:
        return any(p.active for p in self._projectiles)

    @property
    def active_count(self) -> int:
        return sum(1 for p in self._projectiles if p.active)

    def create_blaster_prop(
        self, pos: Sequence[float], aim_dir: Sequence[float]
    ) -> bs.Node | None:
        """Create non-colliding 3D Poop Ricochet Blaster prop synced to a player."""
        if self._blaster_mesh is None or self._blaster_tex is None:
            return None
        bx = float(pos[0]) + float(aim_dir[0]) * 0.44
        by = max(AIM_HEIGHT_Y, float(pos[1]) + 0.08)
        bz = float(pos[2]) + float(aim_dir[1]) * 0.44
        return bs.newnode(
            'prop',
            attrs={
                'position': (bx, by, bz),
                'velocity': (0.0, 0.0, 0.0),
                'mesh': self._blaster_mesh,
                'color_texture': self._blaster_tex,
                'mesh_scale': 0.72,
                'body': 'sphere',
                'body_scale': 0.1,
                'gravity_scale': 0.0,
                'damping': 10.0,
                'shadow_size': 0.0,
                'is_area_of_interest': False,
                'materials': [self._ghost_mat],
            },
        )

    @staticmethod
    def sync_blaster_prop(
        prop_node: bs.Node | None,
        actor_pos: Sequence[float],
        aim_dir: Sequence[float],
        *,
        alive: bool,
    ) -> None:
        if prop_node is None or not prop_node.exists():
            return
        if not alive:
            prop_node.delete()
            return
        bx = float(actor_pos[0]) + float(aim_dir[0]) * 0.44
        by = max(AIM_HEIGHT_Y, float(actor_pos[1]) + 0.08)
        bz = float(actor_pos[2]) + float(aim_dir[1]) * 0.44
        prop_node.position = (bx, by, bz)
        prop_node.velocity = (0.0, 0.0, 0.0)

    def clear_projectiles(self) -> None:
        for p in self._projectiles:
            p.cleanup_nodes()
        self._projectiles.clear()

    def cleanup(self) -> None:
        """Delete active projectiles and drop cached asset/material references."""
        self.clear_projectiles()
        self._ghost_mat = None
        self._blaster_mesh = None
        self._blaster_tex = None
        self._proj_mesh = None
        self._fire_sound = None
        self._ricochet_sound = None

    def fire_simultaneous(
        self,
        shots: Sequence[ShotSpec],
        *,
        play_audio: bool = True,
    ) -> list[ActiveProjectile]:
        """Launch all surviving players' shots in the exact same simulation tick."""
        self.clear_projectiles()
        if not shots:
            return []

        if play_audio and self._fire_sound is not None:
            self._fire_sound.play(1.1, (0.0, AIM_HEIGHT_Y, 0.0))

        spawned: list[ActiveProjectile] = []
        for s in shots:
            dlen = math.hypot(s.direction[0], s.direction[1]) or 1.0
            dx = s.direction[0] / dlen
            dz = s.direction[1] / dlen
            ox, oz = safe_muzzle_origin(s.origin[0], s.origin[2], dx, dz, offset=0.0)
            oy = max(AIM_HEIGHT_Y, float(s.origin[1]))

            prop_node = None
            if self._proj_mesh is not None and self._blaster_tex is not None:
                prop_node = bs.newnode(
                    'prop',
                    attrs={
                        'position': (ox, oy, oz),
                        'velocity': (dx * PROJECTILE_SPEED, 0.0, dz * PROJECTILE_SPEED),
                        'mesh': self._proj_mesh,
                        'color_texture': self._blaster_tex,
                        'mesh_scale': 0.65,
                        'body': 'sphere',
                        'body_scale': 0.14,
                        'gravity_scale': 0.0,
                        'damping': 0.0,
                        'shadow_size': 0.0,
                        'is_area_of_interest': False,
                        'materials': [self._ghost_mat],
                    },
                )
            beam_node = bs.newnode('null')
            light_node = bs.newnode(
                'light',
                attrs={
                    'position': (ox, oy, oz),
                    'color': s.color,
                    'radius': 0.24,
                    'intensity': 0.55,
                },
            )
            bs.emitfx(
                position=(ox, oy, oz),
                velocity=(dx * 5.0, 1.5, dz * 5.0),
                count=8,
                scale=0.55,
                spread=0.35,
                chunk_type='slime',
            )
            proj = ActiveProjectile(
                proj_id=self._next_proj_id,
                owner_id=s.shooter_id,
                owner_actor=s.shooter_actor,
                x=ox,
                y=oy,
                z=oz,
                dx=dx,
                dz=dz,
                color=s.color,
                trail_points=[(ox, oy, oz)],
                prop_node=prop_node,
                beam_node=beam_node,
                light_node=light_node,
            )
            self._next_proj_id += 1
            proj.sync_visuals()
            spawned.append(proj)
            self._projectiles.append(proj)

        return spawned

    def step(
        self,
        dt: float,
        get_alive_targets: Callable[[], Sequence[TargetState]],
        *,
        on_player_hit: Callable[[ProjectileHitEvent], None] | None = None,
        on_clash: Callable[[tuple[float, float, float]], None] | None = None,
        on_wall_bounce: Callable[[tuple[float, float, float]], None] | None = None,
    ) -> list[ProjectileHitEvent]:
        """Advance all active projectiles deterministically across `dt` seconds."""
        events_out: list[ProjectileHitEvent] = []
        rem_time = max(0.0, float(dt))
        eps_time = 1e-5
        max_substeps = 16

        for _ in range(max_substeps):
            if rem_time <= eps_time:
                break
            active = [p for p in self._projectiles if p.active]
            if not active:
                break

            targets = [
                t for t in get_alive_targets() if t.y > KILL_ZONE_Y + 0.15
            ]

            earliest_t = rem_time
            wall_hits: dict[int, RayHit | None] = {}
            exhaust_events: list[ActiveProjectile] = []
            bounce_events: list[tuple[ActiveProjectile, RayHit]] = []
            player_events: list[tuple[ActiveProjectile, TargetState, float]] = []
            clash_events: list[tuple[ActiveProjectile, ActiveProjectile, float]] = []

            # 1. Wall bounce & max-range times
            for p in active:
                wh = raycast_outer_walls(
                    p.x, p.z, p.dx, p.dz, inset=PROJECTILE_WALL_INSET
                )
                wall_hits[p.proj_id] = wh
                t_max_dist = p.distance_remaining / p.speed
                if t_max_dist <= earliest_t + eps_time:
                    if t_max_dist < earliest_t - eps_time:
                        earliest_t = max(0.0, t_max_dist)
                        exhaust_events = [p]
                        bounce_events.clear()
                    else:
                        exhaust_events.append(p)

                if wh is not None and wh.distance <= p.distance_remaining + 1e-4:
                    t_wall = wh.distance / p.speed
                    if t_wall <= earliest_t + eps_time:
                        if t_wall < earliest_t - eps_time:
                            earliest_t = max(0.0, t_wall)
                            exhaust_events.clear()
                            bounce_events = [(p, wh)]
                        else:
                            bounce_events.append((p, wh))

            # 2. Player hit times along pre-bounce ray segment up to `earliest_t`
            for p in active:
                wh = wall_hits[p.proj_id]
                seg_max_dist = min(
                    earliest_t * p.speed,
                    p.distance_remaining,
                    wh.distance if wh is not None else 1e9,
                )
                for tgt in targets:
                    if abs(tgt.y - p.y) > 1.45:
                        continue
                    dist_hit = _ray_circle_first_hit(
                        p.x, p.z, p.dx, p.dz, seg_max_dist, tgt.x, tgt.z, tgt.radius
                    )
                    if dist_hit is None:
                        continue
                    # Ignore immediate self-clipping at muzzle before first bounce.
                    if (
                        tgt.target_id == p.owner_id
                        and p.bounces_used == 0
                        and (p.distance_traveled + dist_hit) < PROJECTILE_SELF_SAFE_DIST
                    ):
                        continue
                    t_hit = dist_hit / p.speed
                    if t_hit <= earliest_t + eps_time:
                        if t_hit < earliest_t - eps_time:
                            earliest_t = max(0.0, t_hit)
                            exhaust_events.clear()
                            bounce_events.clear()
                            player_events = [(p, tgt, dist_hit)]
                        else:
                            player_events.append((p, tgt, dist_hit))

            # 3. Projectile-vs-projectile clash times up to `earliest_t`
            n_act = len(active)
            for i in range(n_act):
                for j in range(i + 1, n_act):
                    p1 = active[i]
                    p2 = active[j]
                    if p1.owner_id == p2.owner_id:
                        continue
                    t_cl = _pair_clash_time(
                        p1, p2, earliest_t, 2.0 * PROJECTILE_RADIUS
                    )
                    if t_cl is not None and t_cl <= earliest_t + eps_time:
                        if t_cl < earliest_t - eps_time:
                            earliest_t = max(0.0, t_cl)
                            exhaust_events.clear()
                            bounce_events.clear()
                            player_events.clear()
                            clash_events = [(p1, p2, t_cl)]
                        else:
                            clash_events.append((p1, p2, t_cl))

            # Advance all active projectiles to `earliest_t`
            if earliest_t > 0.0:
                adv = earliest_t
                for p in active:
                    step_d = adv * p.speed
                    p.x += p.dx * step_d
                    p.z += p.dz * step_d
                    p.distance_traveled += step_d
                    p.distance_remaining = max(0.0, p.distance_remaining - step_d)

            # Process events occurring at `earliest_t` in priority order:
            # clash -> player hit -> wall bounce -> range exhaust
            consumed_proj_ids: set[int] = set()
            eliminated_target_ids: set[str] = set()

            for p1, p2, _tcl in clash_events:
                if not p1.active or not p2.active:
                    continue
                if p1.proj_id in consumed_proj_ids or p2.proj_id in consumed_proj_ids:
                    continue
                cx = 0.5 * (p1.x + p2.x)
                cy = 0.5 * (p1.y + p2.y)
                cz = 0.5 * (p1.z + p2.z)
                consumed_proj_ids.add(p1.proj_id)
                consumed_proj_ids.add(p2.proj_id)
                p1.active = False
                p2.active = False
                p1.cleanup_nodes()
                p2.cleanup_nodes()
                bs.emitfx(
                    position=(cx, cy, cz),
                    count=18,
                    scale=0.9,
                    spread=0.6,
                    chunk_type='spark',
                )
                if self._ricochet_sound is not None:
                    self._ricochet_sound.play(0.9, (cx, cy, cz))
                if on_clash is not None:
                    on_clash((cx, cy, cz))

            for p, tgt, _dhit in player_events:
                if p.proj_id in consumed_proj_ids or not p.active:
                    continue
                if tgt.target_id in eliminated_target_ids:
                    continue
                consumed_proj_ids.add(p.proj_id)
                eliminated_target_ids.add(tgt.target_id)
                hit_pos = (p.x, p.y, p.z)
                dir_xz = (p.dx, p.dz)
                b_used = p.bounces_used
                p.active = False
                p.cleanup_nodes()
                ev = ProjectileHitEvent(
                    victim_id=tgt.target_id,
                    victim_actor=tgt.actor,
                    shooter_id=p.owner_id,
                    shooter_actor=p.owner_actor,
                    hit_pos=hit_pos,
                    dir_xz=dir_xz,
                    bounce_count=b_used,
                )
                events_out.append(ev)
                if on_player_hit is not None:
                    on_player_hit(ev)

            for p, wh in bounce_events:
                if p.proj_id in consumed_proj_ids or not p.active:
                    continue
                p.x = wh.hit_x
                p.z = wh.hit_z
                p.trail_points.append((p.x, p.y, p.z))
                if p.bounces_left <= 0:
                    p.active = False
                    p.cleanup_nodes()
                    bs.emitfx(
                        position=(p.x, p.y, p.z),
                        count=10,
                        scale=0.65,
                        spread=0.45,
                        chunk_type='slime',
                    )
                    continue
                p.bounces_left -= 1
                p.bounces_used += 1
                p.dx = wh.reflect_dx
                p.dz = wh.reflect_dz
                # Ricochet color progression: neon green -> gold -> red while retaining green splash
                if p.bounces_used == 1:
                    p.color = COLOR_POOP_GOLD
                elif p.bounces_used >= 2:
                    p.color = COLOR_POOP_RED
                bs.emitfx(
                    position=(p.x, p.y, p.z),
                    count=12,
                    scale=0.75,
                    spread=0.4,
                    chunk_type='spark',
                )
                if self._ricochet_sound is not None:
                    self._ricochet_sound.play(0.85, (p.x, p.y, p.z))
                if on_wall_bounce is not None:
                    on_wall_bounce((p.x, p.y, p.z))

            for p in exhaust_events:
                if p.proj_id in consumed_proj_ids or not p.active:
                    continue
                p.active = False
                p.cleanup_nodes()

            rem_time = max(0.0, rem_time - earliest_t)

        for p in self._projectiles:
            p.sync_visuals()

        return events_out
