# Released under the MIT License. See LICENSE for details.
"""Player movement, rotation, stationary fine-aiming, and multi-bounce white aiming guide."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any, Callable, Sequence, override

import _bascenev1
import bascenev1 as bs

from bascenev1lib.actor.playerspaz import PlayerSpaz
from bascenev1lib.actor.spaz import Bomb, PunchHitMessage
from bascenev1lib.poopsquad.arena import safe_muzzle_origin, trace_ricochet_path
from bascenev1lib.poopsquad.constants import (
    AIM_HEIGHT_Y,
    COLOR_AIM_WHITE,
    PROJECTILE_MAX_BOUNCES,
    PROJECTILE_MAX_DISTANCE,
    PROJECTILE_WALL_INSET,
)

if TYPE_CHECKING:
    pass


def normalize_xz(dx: float, dz: float) -> tuple[float, float]:
    """Normalize a horizontal XZ direction vector, defaulting to -Z if near zero."""
    mag = math.hypot(dx, dz)
    if mag < 1e-6:
        return (0.0, -1.0)
    return (dx / mag, dz / mag)


def aim_dir_to_stand_angle(dx: float, dz: float) -> float:
    """Convert unit XZ aim vector to ODE StandMessage Y-axis yaw degrees.

    In ODE (`SpazNode::Stand` with `dQFromAxisAndAngle(0, 1, 0, angle)`),
    torso forward local `(0, 0, -1)` maps to `(-sin(a), -cos(a))`, while
    moving with `(lr=+1, ud=+1)` moves in `(+X, -Z)`. Hence `atan2(-dx, -dz)`.
    """
    ndx, ndz = normalize_xz(dx, dz)
    return math.degrees(math.atan2(-ndx, -ndz))


def rotate_xz(dx: float, dz: float, radians: float) -> tuple[float, float]:
    """Rotate an XZ unit vector counter-clockwise around world +Y (screen-top-down CCW)."""
    c = math.cos(radians)
    s = math.sin(radians)
    # Rotating (+X toward -Z) corresponds to CCW when viewed from +Y above:
    # dx' = dx*c + dz*s, dz' = -dx*s + dz*c
    rx = dx * c + dz * s
    rz = -dx * s + dz * c
    return normalize_xz(rx, rz)


def slerp_xz(
    cur_dx: float,
    cur_dz: float,
    tgt_dx: float,
    tgt_dz: float,
    max_angle_step: float,
) -> tuple[float, float]:
    """Smoothly turn unit XZ vector toward target capped by `max_angle_step` radians."""
    cx, cz = normalize_xz(cur_dx, cur_dz)
    tx, tz = normalize_xz(tgt_dx, tgt_dz)
    dot = max(-1.0, min(1.0, cx * tx + cz * tz))
    angle = math.acos(dot)
    if angle <= max_angle_step or angle < 1e-5:
        return (tx, tz)
    # Determine signed direction around +Y: cross_y = cx * (-tz) - (-cz) * tx?
    # Note rotate_xz(cx, cz, +a) moves +X (1,0) toward -Z (0,-1): cz' = -cx*sin(a).
    # So cross = -(cx * tz - cz * tx) = cz * tx - cx * tz.
    cross_y = cz * tx - cx * tz
    step = max_angle_step if cross_y >= 0.0 else -max_angle_step
    return rotate_xz(cx, cz, step)


class PoopAimMixin:
    """Shared movement, 360-degree aiming, ricochet prediction beam, and phase freeze logic."""

    aim_dx: float
    aim_dz: float
    aim_locked: bool
    eliminated: bool
    show_beam: bool
    beam_color: tuple[float, float, float]
    beam_width: float
    beam_opacity: float
    beam_node: bs.Node | None
    extra_nodes: list[bs.Node]

    _raw_lr: float
    _raw_ud: float
    _hold_aim_held: bool
    _rotate_ccw_held: bool
    _rotate_cw_held: bool
    _external_aim_control: bool
    _on_eliminated_cb: Callable[[Any, Any], None] | None

    def _init_poop_aim(
        self,
        *,
        aim_dir: tuple[float, float] = (0.0, -1.0),
        external_aim_control: bool = False,
        on_eliminated: Callable[[Any, Any], None] | None = None,
    ) -> None:
        self.aim_dx, self.aim_dz = normalize_xz(aim_dir[0], aim_dir[1])
        self.aim_locked = True
        self.eliminated = False
        self.show_beam = False
        self.beam_color = COLOR_AIM_WHITE
        self.beam_width = 0.055
        self.beam_opacity = 0.92
        self.beam_node = bs.newnode('null')
        self.extra_nodes = []
        self._raw_lr = 0.0
        self._raw_ud = 0.0
        self._hold_aim_held = False
        self._rotate_ccw_held = False
        self._rotate_cw_held = False
        self._external_aim_control = external_aim_control
        self._on_eliminated_cb = on_eliminated

    def register_extra_node(self, node: bs.Node) -> None:
        self.extra_nodes.append(node)

    def get_all_actor_nodes(self) -> list[bs.Node]:
        out: list[bs.Node] = []
        if self.node and self.node.exists():  # type: ignore[attr-defined]
            out.append(self.node)  # type: ignore[attr-defined]
        for n in self.extra_nodes:
            if n and n.exists():
                out.append(n)
        return out

    def set_aim_direction(self, dx: float, dz: float) -> None:
        self.aim_dx, self.aim_dz = normalize_xz(dx, dz)
        self._update_beam_visual()

    def get_muzzle_pose(self) -> tuple[tuple[float, float, float], tuple[float, float]]:
        """Return world `((mx, my, mz), (aim_dx, aim_dz))` inside the outer walls."""
        if self.node and self.node.exists():  # type: ignore[attr-defined]
            px, py, pz = self.node.position  # type: ignore[attr-defined]
        else:
            px, py, pz = (0.0, 0.5, 0.0)
        mx, mz = safe_muzzle_origin(px, pz, self.aim_dx, self.aim_dz)
        my = max(AIM_HEIGHT_Y, py + 0.06) if py > -0.4 else py + 0.1
        return ((mx, my, mz), (self.aim_dx, self.aim_dz))

    def get_predicted_path(self) -> list[tuple[float, float, float]]:
        """Return 3D multi-bounce world path matching exact projectile trajectory."""
        (mx, my, mz), (dx, dz) = self.get_muzzle_pose()
        pts2d = trace_ricochet_path(
            mx,
            mz,
            dx,
            dz,
            max_bounces=PROJECTILE_MAX_BOUNCES,
            max_distance=PROJECTILE_MAX_DISTANCE,
            inset=PROJECTILE_WALL_INSET,
        )
        return [(x, my, z) for (x, z) in pts2d]

    def _update_beam_visual(self) -> None:
        if not self.beam_node or not self.beam_node.exists():
            return
        set_beam = getattr(_bascenev1, 'set_node_beam', None)
        if set_beam is None:
            return
        if self.show_beam and not self.eliminated and self.node and self.node.exists():  # type: ignore[attr-defined]
            pts3d = self.get_predicted_path()
            set_beam(
                self.beam_node,
                pts3d,
                self.beam_color,
                self.beam_width,
                self.beam_opacity,
            )
        else:
            set_beam(
                self.beam_node,
                [],
                self.beam_color,
                0.0,
                0.0,
            )

    def unlock_for_phase(self, *, show_beam: bool, allow_move: bool = True) -> None:
        if self.eliminated:
            return
        self.aim_locked = not allow_move
        self.show_beam = show_beam
        self._hold_aim_held = False
        self._rotate_ccw_held = False
        self._rotate_cw_held = False
        if self.node and self.node.exists():  # type: ignore[attr-defined]
            # Clear leftover hold/freeze pose and restore responsive control.
            if allow_move:
                self.node.hold_position_pressed = False  # type: ignore[attr-defined]
                self.node.move_left_right = self._raw_lr  # type: ignore[attr-defined]
                self.node.move_up_down = self._raw_ud  # type: ignore[attr-defined]
        self._update_beam_visual()

    def lock_for_reveal(self, *, show_beam: bool = True) -> None:
        """Stop all locomotion and lock character orientation cleanly onto final aim angle."""
        self.aim_locked = True
        self._hold_aim_held = False
        self._rotate_ccw_held = False
        self._rotate_cw_held = False
        if not self.eliminated and self.node and self.node.exists():  # type: ignore[attr-defined]
            self.node.move_left_right = 0.0  # type: ignore[attr-defined]
            self.node.move_up_down = 0.0  # type: ignore[attr-defined]
            self.node.run = 0.0  # type: ignore[attr-defined]
            self.node.hold_position_pressed = False  # type: ignore[attr-defined]
            self.node.jump_pressed = False  # type: ignore[attr-defined]
            px, py, pz = self.node.position  # type: ignore[attr-defined]
            if py > -0.5:
                angle = aim_dir_to_stand_angle(self.aim_dx, self.aim_dz)
                self.node.handlemessage('stand', px, max(0.35, py), pz, angle)  # type: ignore[attr-defined]
        self.show_beam = show_beam and not self.eliminated
        self._update_beam_visual()

    def step_aim(self, dt: float) -> None:
        """Update continuous aiming angle, stationary rotation, and thin white laser beam."""
        if self.eliminated or not self.node or not self.node.exists():  # type: ignore[attr-defined]
            if self.show_beam:
                self.show_beam = False
                self._update_beam_visual()
            return

        if not self.aim_locked:
            turned = False
            rot_rate = 2.7  # rad/s stationary fine-aiming speed
            if self._rotate_ccw_held and not self._rotate_cw_held:
                self.aim_dx, self.aim_dz = rotate_xz(self.aim_dx, self.aim_dz, rot_rate * dt)
                turned = True
            elif self._rotate_cw_held and not self._rotate_ccw_held:
                self.aim_dx, self.aim_dz = rotate_xz(self.aim_dx, self.aim_dz, -rot_rate * dt)
                turned = True

            if self._rotate_ccw_held or self._rotate_cw_held:
                # Hold position while visually pivoting body toward current fine aim vector.
                self.node.hold_position_pressed = True  # type: ignore[attr-defined]
                self.node.move_left_right = self.aim_dx  # type: ignore[attr-defined]
                self.node.move_up_down = -self.aim_dz  # type: ignore[attr-defined]
            elif self._hold_aim_held:
                self.node.hold_position_pressed = True  # type: ignore[attr-defined]
                self.node.move_left_right = self._raw_lr  # type: ignore[attr-defined]
                self.node.move_up_down = self._raw_ud  # type: ignore[attr-defined]
                mag = math.hypot(self._raw_lr, self._raw_ud)
                if mag > 0.12:
                    self.aim_dx, self.aim_dz = slerp_xz(
                        self.aim_dx, self.aim_dz, self._raw_lr, -self._raw_ud, 12.0 * dt
                    )
                    turned = True
            else:
                self.node.hold_position_pressed = False  # type: ignore[attr-defined]
                self.node.move_left_right = self._raw_lr  # type: ignore[attr-defined]
                self.node.move_up_down = self._raw_ud  # type: ignore[attr-defined]
                if not self._external_aim_control:
                    mag = math.hypot(self._raw_lr, self._raw_ud)
                    if mag > 0.12:
                        self.aim_dx, self.aim_dz = slerp_xz(
                            self.aim_dx, self.aim_dz, self._raw_lr, -self._raw_ud, 16.0 * dt
                        )
                        turned = True

        self._update_beam_visual()

    def disable_controls_and_beam(self) -> None:
        self.aim_locked = True
        self.eliminated = True
        self.show_beam = False
        self._hold_aim_held = False
        self._rotate_ccw_held = False
        self._rotate_cw_held = False
        if self.node and self.node.exists():  # type: ignore[attr-defined]
            self.node.move_left_right = 0.0  # type: ignore[attr-defined]
            self.node.move_up_down = 0.0  # type: ignore[attr-defined]
            self.node.run = 0.0  # type: ignore[attr-defined]
            self.node.hold_position_pressed = False  # type: ignore[attr-defined]
            self.node.jump_pressed = False  # type: ignore[attr-defined]
        self._update_beam_visual()

    # Override Spaz control callbacks cleanly so standard Bomb/Punch are disabled
    # and instead assist PoopSquad stationary 360-degree fine-aiming.
    def _poop_on_move_ud(self, value: float) -> None:
        self._raw_ud = float(value)
        if not self.node or self.aim_locked or self.eliminated:  # type: ignore[attr-defined]
            return
        self.node.move_up_down = self._raw_ud  # type: ignore[attr-defined]

    def _poop_on_move_lr(self, value: float) -> None:
        self._raw_lr = float(value)
        if not self.node or self.aim_locked or self.eliminated:  # type: ignore[attr-defined]
            return
        self.node.move_left_right = self._raw_lr  # type: ignore[attr-defined]

    def _poop_on_hold_press(self) -> None:
        if self.aim_locked or self.eliminated or not self.node:  # type: ignore[attr-defined]
            return
        self._hold_aim_held = True
        self.node.hold_position_pressed = True  # type: ignore[attr-defined]

    def _poop_on_hold_release(self) -> None:
        self._hold_aim_held = False
        if self.node:  # type: ignore[attr-defined]
            self.node.hold_position_pressed = False  # type: ignore[attr-defined]

    def _poop_on_rotate_ccw_press(self) -> None:
        if self.aim_locked or self.eliminated:
            return
        self._rotate_ccw_held = True
        self.aim_dx, self.aim_dz = rotate_xz(self.aim_dx, self.aim_dz, math.radians(6.0))
        self._update_beam_visual()

    def _poop_on_rotate_ccw_release(self) -> None:
        self._rotate_ccw_held = False

    def _poop_on_rotate_cw_press(self) -> None:
        if self.aim_locked or self.eliminated:
            return
        self._rotate_cw_held = True
        self.aim_dx, self.aim_dz = rotate_xz(self.aim_dx, self.aim_dz, math.radians(-6.0))
        self._update_beam_visual()

    def _poop_on_rotate_cw_release(self) -> None:
        self._rotate_cw_held = False


class PoopPlayerSpaz(PoopAimMixin, PlayerSpaz):
    """Human-controlled PoopSquad survival character with hidden ricochet aiming."""

    def __init__(
        self,
        player: bs.Player,
        *,
        color: Sequence[float] = (0.3, 0.85, 0.25),
        highlight: Sequence[float] = (0.7, 0.9, 0.2),
        character: str = 'Spaz',
        aim_dir: tuple[float, float] = (0.0, -1.0),
        on_eliminated: Callable[[Any, Any], None] | None = None,
    ) -> None:
        super().__init__(
            player=player,
            color=color,
            highlight=highlight,
            character=character,
            powerups_expire=False,
        )
        self._init_poop_aim(
            aim_dir=aim_dir,
            external_aim_control=False,
            on_eliminated=on_eliminated,
        )

    @override
    def on_move_up_down(self, value: float) -> None:
        self._poop_on_move_ud(value)

    @override
    def on_move_left_right(self, value: float) -> None:
        self._poop_on_move_lr(value)

    @override
    def on_hold_position_press(self) -> None:
        self._poop_on_hold_press()

    @override
    def on_hold_position_release(self) -> None:
        self._poop_on_hold_release()

    @override
    def on_pickup_press(self) -> None:
        self._poop_on_hold_press()

    @override
    def on_pickup_release(self) -> None:
        self._poop_on_hold_release()

    @override
    def on_punch_press(self) -> None:
        self._poop_on_rotate_ccw_press()

    @override
    def on_punch_release(self) -> None:
        self._poop_on_rotate_ccw_release()

    @override
    def on_bomb_press(self) -> None:
        self._poop_on_rotate_cw_press()

    @override
    def on_bomb_release(self) -> None:
        self._poop_on_rotate_cw_release()

    @override
    def on_jump_press(self) -> None:
        if self.aim_locked or self.eliminated:
            return
        super().on_jump_press()

    @override
    def on_run(self, value: float) -> None:
        if self.aim_locked or self.eliminated:
            if self.node:
                self.node.run = 0.0
            return
        super().on_run(value)

    @override
    def drop_bomb(self) -> Bomb | None:
        # Disable regular BombSquad bombs in PoopSquad Ricochet Survival.
        return None

    @override
    def on_expire(self) -> None:
        self._on_eliminated_cb = None
        if self.beam_node and self.beam_node.exists():
            self.beam_node.delete()
        self.beam_node = None
        for n in self.extra_nodes:
            if n and n.exists():
                n.delete()
        self.extra_nodes.clear()
        super().on_expire()

    @override
    def handlemessage(self, msg: Any) -> Any:
        if isinstance(msg, PunchHitMessage):
            return None
        if isinstance(msg, bs.DieMessage):
            was_alive = not self._dead
            res = super().handlemessage(msg)
            if (
                was_alive
                and not msg.immediate
                and not self.eliminated
                and self._on_eliminated_cb is not None
            ):
                self._on_eliminated_cb(self, msg)
            return res
        return super().handlemessage(msg)
