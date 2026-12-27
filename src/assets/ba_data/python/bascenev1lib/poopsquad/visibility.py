# Released under the MIT License. See LICENSE for details.
"""Per-viewer hidden-aiming visibility, network dynamics suppression, and split-screen layout."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Sequence

import _bascenev1
import bascenev1 as bs

from bascenev1lib.poopsquad.constants import VIEW_LOCAL_HOST, VIEW_NONE, VIEW_PUBLIC


@dataclass
class CombatantVisibilityRecord:
    """Tracks a combatant's viewer identity and renderable scene nodes."""

    combatant_id: str
    client_id: int  # -1 for local human, >= 0 for remote client
    local_slot: int  # >= 0 for local human player viewport slot, -1 otherwise
    actor_nodes: list[bs.Node] = field(default_factory=list)
    beam_node: bs.Node | None = None
    alive: bool = True
    position: tuple[float, float, float] = (0.0, 0.5, 0.0)


def compute_split_rects(count: int) -> list[tuple[float, float, float, float]]:
    """Return normalized (left, bottom, width, height) GL viewport rectangles for N local viewers."""
    if count <= 1:
        return [(0.0, 0.0, 1.0, 1.0)]
    if count == 2:
        return [
            (0.0, 0.0, 0.5, 1.0),
            (0.5, 0.0, 0.5, 1.0),
        ]
    if count <= 4:
        rects = [
            (0.0, 0.5, 0.5, 0.5),
            (0.5, 0.5, 0.5, 0.5),
            (0.0, 0.0, 0.5, 0.5),
            (0.5, 0.0, 0.5, 0.5),
        ]
        return rects[:count]
    cols = 3 if count <= 9 else 4
    rows = (count + cols - 1) // cols
    w = 1.0 / cols
    h = 1.0 / rows
    rects = []
    for idx in range(count):
        r = idx // cols
        c = idx % cols
        # Top row first in visual reading order (higher GL bottom values first).
        bottom = 1.0 - (r + 1) * h
        left = c * w
        rects.append((left, bottom, w, h))
    return rects


def compute_split_camera_pose(
    pos: Sequence[float],
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """Compute an elevated third-person arena camera pose tracking a split-screen local player."""
    px = max(-14.0, min(14.0, float(pos[0])))
    pz = max(-14.0, min(14.0, float(pos[2])))
    cam_x = max(-7.5, min(7.5, px * 0.45))
    cam_y = 17.8
    cam_z = max(-4.0, min(26.0, pz * 0.45 + 17.5))
    target_x = px * 0.62
    target_y = 0.85
    target_z = pz * 0.62
    return ((cam_x, cam_y, cam_z), (target_x, target_y, target_z))


def _safe_set_splitscreen_viewports(specs: Sequence[object]) -> None:
    fn = getattr(_bascenev1, 'set_splitscreen_viewports', None)
    if fn is not None:
        fn(specs)


def _safe_set_viewer_filter(client_id: int, local_slot: int) -> None:
    fn = getattr(_bascenev1, 'set_viewer_filter', None)
    if fn is not None:
        fn(client_id, local_slot)


def _safe_set_node_visibility(
    node: bs.Node, only_client_id: int, only_local_slot: int
) -> None:
    fn = getattr(_bascenev1, 'set_node_visibility', None)
    if fn is not None:
        fn(node, only_client_id, only_local_slot)


def _safe_resync_physics_corrections(flag: bool) -> None:
    fn = getattr(_bascenev1, 'resync_physics_corrections', None)
    if fn is not None:
        fn(flag)


class VisibilityController:
    """Enforces Machine Party's hidden-aiming rules across local split-screen and LAN/UDP clients."""

    def __init__(self) -> None:
        self._aim_hidden_active = False

    @property
    def aim_hidden_active(self) -> bool:
        return self._aim_hidden_active

    def reset(self) -> None:
        """Restore single camera and clear any active viewer filter."""
        self._aim_hidden_active = False
        _safe_set_splitscreen_viewports([])
        _safe_set_viewer_filter(VIEW_LOCAL_HOST, -1)

    @staticmethod
    def _set_nodes_visibility(
        nodes: Iterable[bs.Node | None],
        only_client_id: int,
        only_local_slot: int,
    ) -> None:
        for node in nodes:
            if node is not None and node.exists():
                _safe_set_node_visibility(node, only_client_id, only_local_slot)

    def apply_aim_phase(self, records: Sequence[CombatantVisibilityRecord]) -> None:
        """Apply strict AIM_PHASE isolation: every client sees only itself and its own beam."""
        self._aim_hidden_active = True
        for rec in records:
            if not rec.alive:
                self._set_nodes_visibility(rec.actor_nodes, VIEW_NONE, -1)
                self._set_nodes_visibility([rec.beam_node], VIEW_NONE, -1)
                continue

            if rec.client_id >= 0:
                # Remote LAN/UDP client sees only its own character & beam.
                only_cid, only_slot = rec.client_id, -1
            else:
                # Local human sees only its assigned local slot (isolated on host AND invisible to LAN clients).
                only_cid, only_slot = VIEW_LOCAL_HOST, max(0, rec.local_slot)

            self._set_nodes_visibility(rec.actor_nodes, only_cid, only_slot)
            self._set_nodes_visibility([rec.beam_node], only_cid, only_slot)

        self.update_local_viewports(records)

    def update_local_viewports(
        self, records: Sequence[CombatantVisibilityRecord]
    ) -> None:
        """Update single-viewer filter or split-screen camera rectangles for active local humans."""
        if not self._aim_hidden_active:
            return

        locals_alive = sorted(
            (
                r
                for r in records
                if r.alive and r.client_id == VIEW_LOCAL_HOST and r.local_slot >= 0
            ),
            key=lambda r: r.local_slot,
        )

        if not locals_alive:
            # Zero living local humans (e.g. dedicated host): keep single camera;
            # remote clients (cid >= 0) stay completely hidden on the host view.
            _safe_set_splitscreen_viewports([])
            _safe_set_viewer_filter(VIEW_LOCAL_HOST, -1)
            return

        if len(locals_alive) == 1:
            _safe_set_splitscreen_viewports([])
            _safe_set_viewer_filter(VIEW_LOCAL_HOST, locals_alive[0].local_slot)
            return

        rects = compute_split_rects(len(locals_alive))
        specs: list[
            tuple[
                float,
                float,
                float,
                float,
                int,
                tuple[float, float, float],
                tuple[float, float, float],
            ]
        ] = []
        for (left, bottom, width, height), rec in zip(rects, locals_alive, strict=True):
            cam_pos, cam_target = compute_split_camera_pose(rec.position)
            specs.append(
                (left, bottom, width, height, rec.local_slot, cam_pos, cam_target)
            )

        _safe_set_viewer_filter(VIEW_LOCAL_HOST, -1)
        _safe_set_splitscreen_viewports(specs)

    def apply_reveal_phase(
        self,
        records: Sequence[CombatantVisibilityRecord],
        *,
        show_aim_beams: bool = True,
    ) -> None:
        """Simultaneously reveal all living players, their final aims, and snap network transforms."""
        self._aim_hidden_active = False
        _safe_set_splitscreen_viewports([])
        _safe_set_viewer_filter(VIEW_LOCAL_HOST, -1)

        for rec in records:
            if rec.alive:
                self._set_nodes_visibility(rec.actor_nodes, VIEW_PUBLIC, -1)
                beam_vis = VIEW_PUBLIC if show_aim_beams else VIEW_NONE
                self._set_nodes_visibility([rec.beam_node], beam_vis, -1)
            else:
                self._set_nodes_visibility(rec.actor_nodes, VIEW_NONE, -1)
                self._set_nodes_visibility([rec.beam_node], VIEW_NONE, -1)

        # Immediately push authoritative post-aim transforms to all connected LAN/UDP clients.
        _safe_resync_physics_corrections(False)

    def apply_open_visibility(
        self, records: Sequence[CombatantVisibilityRecord]
    ) -> None:
        """Open arena visibility (ROUND_START / FIRE / RESOLUTION / SHRINK / GAME_OVER) with beams hidden."""
        self._aim_hidden_active = False
        _safe_set_splitscreen_viewports([])
        _safe_set_viewer_filter(VIEW_LOCAL_HOST, -1)

        for rec in records:
            actor_vis = VIEW_PUBLIC if rec.alive else VIEW_NONE
            self._set_nodes_visibility(rec.actor_nodes, actor_vis, -1)
            self._set_nodes_visibility([rec.beam_node], VIEW_NONE, -1)
