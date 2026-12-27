# Released under the MIT License. See LICENSE for details.
"""Authoritative PoopSquad player elimination effects, sound, UI callouts, and void checks."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Sequence

import bascenev1 as bs

from bascenev1lib.actor.playerspaz import PlayerSpaz
from bascenev1lib.actor.popuptext import PopupText
from bascenev1lib.poopsquad.constants import COLOR_POOP_GREEN, COLOR_POOP_RED, VIEW_NONE
import _bascenev1


@dataclass
class EliminationRecord:
    """Stores a single combatant's elimination summary for round UI and final rankings."""

    victim_id: str
    victim_name: str
    reason: str  # 'direct' | 'ricochet' | 'fall'
    killer_id: str | None = None
    killer_name: str | None = None
    bounce_count: int = 0
    round_num: int = 1


class EliminationController:
    """Handles direct/ricochet/void eliminations cleanly, locking inputs and emitting green VFX."""

    def __init__(self) -> None:
        self._records: list[EliminationRecord] = []
        self._eliminated_ids: set[str] = set()
        self._elim_sound: bs.Sound | None = None
        try:
            self._elim_sound = bs.getsound('poopsquad_eliminated')
        except Exception:
            pass

    @property
    def records(self) -> list[EliminationRecord]:
        return list(self._records)

    def reset(self) -> None:
        self._records.clear()
        self._eliminated_ids.clear()

    def cleanup(self) -> None:
        """Clear records and release loaded elimination sound reference."""
        self.reset()
        self._elim_sound = None

    def is_eliminated(self, combatant_id: str) -> bool:
        return combatant_id in self._eliminated_ids

    def eliminate(
        self,
        *,
        combatant_id: str,
        combatant_name: str,
        actor: Any,
        reason: str,
        round_num: int,
        killer_id: str | None = None,
        killer_name: str | None = None,
        bounce_count: int = 0,
        impulse_xz: Sequence[float] | None = None,
        on_after_eliminate: Callable[[EliminationRecord], None] | None = None,
    ) -> EliminationRecord | None:
        """Eliminate combatant idempotently: lock controls, play sound/FX, display popup, record."""
        if combatant_id in self._eliminated_ids:
            return None
        self._eliminated_ids.add(combatant_id)

        pos = (0.0, 0.8, 0.0)
        if actor is not None and actor.node and actor.node.exists():
            p = actor.node.position
            pos = (float(p[0]), max(-1.5, float(p[1])), float(p[2]))

        # 1. Disable all movement & weapon/aiming controls cleanly
        if actor is not None:
            if hasattr(actor, 'disable_controls_and_beam'):
                actor.disable_controls_and_beam()
            if isinstance(actor, PlayerSpaz) and actor._connected_to_player:
                actor.disconnect_controls_from_player()
            if hasattr(actor, 'extra_nodes'):
                for n in actor.extra_nodes:
                    if n and n.exists():
                        _bascenev1.set_node_visibility(n, VIEW_NONE, -1)

        # 2. Custom PoopSquad elimination sound & green smoke/slime burst
        if self._elim_sound is not None:
            self._elim_sound.play(1.25, pos)

        bs.emitfx(
            position=(pos[0], pos[1] + 0.35, pos[2]),
            count=26,
            scale=1.15,
            spread=0.85,
            chunk_type='slime',
        )
        bs.emitfx(
            position=(pos[0], pos[1] + 0.45, pos[2]),
            count=14,
            scale=0.85,
            spread=0.65,
            chunk_type='spark',
        )

        # 3. Knockout + die animation on Spaz actor
        if actor is not None and actor.node and actor.node.exists() and actor.is_alive():
            if impulse_xz is not None:
                actor.node.handlemessage(
                    'impulse',
                    pos[0],
                    pos[1] + 0.3,
                    pos[2],
                    float(impulse_xz[0]) * 18.0,
                    6.0,
                    float(impulse_xz[1]) * 18.0,
                    320.0,
                    80.0,
                    0,
                    0,
                    float(impulse_xz[0]),
                    0.3,
                    float(impulse_xz[1]),
                )
            actor.node.handlemessage('knockout', 650.0)
            how = bs.DeathType.FALL if reason == 'fall' else bs.DeathType.IMPACT
            actor.handlemessage(bs.DieMessage(how=how))

        # 4. World popup callout ('TERMINATED!' / 'ELIMINATED!')
        label = 'TERMINATED!' if bounce_count >= 1 else 'ELIMINATED!'
        pop_color = COLOR_POOP_GREEN if reason != 'fall' else COLOR_POOP_RED
        PopupText(
            label,
            position=(pos[0], max(0.5, pos[1] + 0.6), pos[2]),
            color=pop_color,
            random_offset=0.1,
            scale=1.25,
        ).autoretain()

        rec = EliminationRecord(
            victim_id=combatant_id,
            victim_name=combatant_name,
            reason=reason,
            killer_id=killer_id,
            killer_name=killer_name,
            bounce_count=bounce_count,
            round_num=round_num,
        )
        self._records.append(rec)
        if on_after_eliminate is not None:
            on_after_eliminate(rec)
        return rec
