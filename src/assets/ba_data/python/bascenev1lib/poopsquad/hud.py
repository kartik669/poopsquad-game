# Released under the MIT License. See LICENSE for details.
"""Clean Machine Party-inspired PoopSquad match HUD, kill feed, and rankings board."""

from __future__ import annotations

from typing import Sequence

import bascenev1 as bs

from bascenev1lib.poopsquad.constants import (
    COLOR_POOP_GOLD,
    COLOR_POOP_GREEN,
    COLOR_POOP_RED,
)


class PoopSquadHUD:
    """Manages persistent top match bar, phase countdown, kill feed, and winner scoreboard."""

    def __init__(self) -> None:
        self._round_text = bs.newnode(
            'text',
            attrs={
                'text': 'ROUND 1',
                'position': (24, -26),
                'h_attach': 'left',
                'v_attach': 'top',
                'h_align': 'left',
                'v_align': 'center',
                'scale': 0.95,
                'color': COLOR_POOP_GREEN,
                'shadow': 1.0,
                'flatness': 1.0,
                'vr_depth': 410,
            },
        )
        self._arena_status_text = bs.newnode(
            'text',
            attrs={
                'text': 'FULL ARENA',
                'position': (24, -52),
                'h_attach': 'left',
                'v_attach': 'top',
                'h_align': 'left',
                'v_align': 'center',
                'scale': 0.65,
                'color': (0.78, 0.92, 0.78),
                'shadow': 0.8,
                'flatness': 1.0,
                'vr_depth': 410,
            },
        )
        self._phase_text = bs.newnode(
            'text',
            attrs={
                'text': 'POOPSQUAD',
                'position': (0, -24),
                'h_attach': 'center',
                'v_attach': 'top',
                'h_align': 'center',
                'v_align': 'center',
                'scale': 1.05,
                'color': (1.0, 1.0, 1.0),
                'shadow': 1.0,
                'flatness': 1.0,
                'vr_depth': 420,
            },
        )
        self._timer_text = bs.newnode(
            'text',
            attrs={
                'text': '',
                'position': (0, -56),
                'h_attach': 'center',
                'v_attach': 'top',
                'h_align': 'center',
                'v_align': 'center',
                'scale': 1.35,
                'color': COLOR_POOP_GOLD,
                'shadow': 1.0,
                'flatness': 1.0,
                'vr_depth': 420,
            },
        )
        self._alive_text = bs.newnode(
            'text',
            attrs={
                'text': 'ALIVE: 0/0',
                'position': (-24, -26),
                'h_attach': 'right',
                'v_attach': 'top',
                'h_align': 'right',
                'v_align': 'center',
                'scale': 0.95,
                'color': COLOR_POOP_GREEN,
                'shadow': 1.0,
                'flatness': 1.0,
                'vr_depth': 410,
            },
        )
        self._hint_text = bs.newnode(
            'text',
            attrs={
                'text': 'MOVE + AIM HIDDEN | PUNCH/BOMB: ROTATE | GRAB: HOLD POS',
                'position': (0, 22),
                'h_attach': 'center',
                'v_attach': 'bottom',
                'h_align': 'center',
                'v_align': 'center',
                'scale': 0.62,
                'color': (0.85, 0.95, 0.85, 0.78),
                'shadow': 0.8,
                'flatness': 1.0,
                'vr_depth': 410,
            },
        )
        self._announce_node: bs.Node | None = None
        self._announce_timer: bs.Timer | None = None
        self._kill_feed_nodes: list[bs.Node] = []
        self._kill_feed_lines: list[tuple[str, tuple[float, float, float]]] = []
        self._gameover_nodes: list[bs.Node] = []

    def update_header(
        self,
        *,
        round_num: int,
        phase_label: str,
        time_left: float | None,
        alive_count: int,
        total_count: int,
        shrink_status: str,
        phase_color: Sequence[float] = (1.0, 1.0, 1.0),
    ) -> None:
        if self._round_text and self._round_text.exists():
            self._round_text.text = f'ROUND {round_num}'
        if self._arena_status_text and self._arena_status_text.exists():
            self._arena_status_text.text = shrink_status
        if self._phase_text and self._phase_text.exists():
            self._phase_text.text = phase_label
            self._phase_text.color = phase_color
        if self._timer_text and self._timer_text.exists():
            if time_left is None:
                self._timer_text.text = ''
            else:
                self._timer_text.text = f'{max(0.0, time_left):.1f}s'
                self._timer_text.color = (
                    COLOR_POOP_RED if time_left <= 2.0 else COLOR_POOP_GOLD
                )
        if self._alive_text and self._alive_text.exists():
            self._alive_text.text = f'ALIVE: {alive_count}/{total_count}'

    def announce(
        self,
        text: str,
        *,
        color: Sequence[float] = COLOR_POOP_GREEN,
        duration: float = 1.35,
        scale: float = 1.7,
    ) -> None:
        if self._announce_node and self._announce_node.exists():
            self._announce_node.delete()
        node = bs.newnode(
            'text',
            attrs={
                'text': text,
                'position': (0, 65),
                'h_attach': 'center',
                'v_attach': 'center',
                'h_align': 'center',
                'v_align': 'center',
                'scale': scale,
                'color': color,
                'shadow': 1.0,
                'flatness': 1.0,
                'big': True,
                'vr_depth': 440,
            },
        )
        self._announce_node = node
        bs.animate(
            node,
            'opacity',
            {0.0: 0.0, 0.1: 1.0, max(0.2, duration - 0.25): 1.0, duration: 0.0},
        )
        self._announce_timer = bs.Timer(duration + 0.05, node.delete)

    def add_kill_feed(
        self,
        message: str,
        *,
        color: Sequence[float] = COLOR_POOP_GREEN,
    ) -> None:
        c = (float(color[0]), float(color[1]), float(color[2]))
        self._kill_feed_lines.insert(0, (message, c))
        self._kill_feed_lines = self._kill_feed_lines[:4]
        for n in self._kill_feed_nodes:
            if n and n.exists():
                n.delete()
        self._kill_feed_nodes.clear()
        for idx, (msg, col) in enumerate(self._kill_feed_lines):
            n = bs.newnode(
                'text',
                attrs={
                    'text': msg,
                    'position': (-24, -64 - idx * 24),
                    'h_attach': 'right',
                    'v_attach': 'top',
                    'h_align': 'right',
                    'v_align': 'center',
                    'scale': 0.68,
                    'color': col,
                    'shadow': 0.9,
                    'flatness': 1.0,
                    'maxwidth': 340,
                    'vr_depth': 415,
                },
            )
            self._kill_feed_nodes.append(n)

    def clear_kill_feed(self) -> None:
        self._kill_feed_lines.clear()
        for n in self._kill_feed_nodes:
            if n and n.exists():
                n.delete()
        self._kill_feed_nodes.clear()

    def show_game_over(
        self,
        *,
        champion_name: str,
        rankings: Sequence[tuple[int, str, int, str]],
    ) -> None:
        """Display champion banner and ordered rankings (`(rank, name, kills, tag)`)."""
        self.clear_game_over()
        title = bs.newnode(
            'text',
            attrs={
                'text': f'CHAMPION: {champion_name}',
                'position': (0, 145),
                'h_attach': 'center',
                'v_attach': 'center',
                'h_align': 'center',
                'v_align': 'center',
                'scale': 1.55,
                'color': COLOR_POOP_GREEN,
                'shadow': 1.0,
                'flatness': 1.0,
                'big': True,
                'vr_depth': 450,
            },
        )
        self._gameover_nodes.append(title)

        sub = bs.newnode(
            'text',
            attrs={
                'text': 'FINAL SURVIVAL RANKINGS',
                'position': (0, 96),
                'h_attach': 'center',
                'v_attach': 'center',
                'h_align': 'center',
                'v_align': 'center',
                'scale': 0.85,
                'color': COLOR_POOP_GOLD,
                'shadow': 1.0,
                'flatness': 1.0,
                'vr_depth': 450,
            },
        )
        self._gameover_nodes.append(sub)

        max_show = min(len(rankings), 8)
        for i in range(max_show):
            rank, name, kills, tag = rankings[i]
            line_col = COLOR_POOP_GREEN if rank == 1 else (0.92, 0.95, 0.92)
            row = bs.newnode(
                'text',
                attrs={
                    'text': f'#{rank}  {name}   |   {kills} KO   ({tag})',
                    'position': (0, 56 - i * 28),
                    'h_attach': 'center',
                    'v_attach': 'center',
                    'h_align': 'center',
                    'v_align': 'center',
                    'scale': 0.78,
                    'color': line_col,
                    'shadow': 0.9,
                    'flatness': 1.0,
                    'maxwidth': 520,
                    'vr_depth': 450,
                },
            )
            self._gameover_nodes.append(row)

    def clear_game_over(self) -> None:
        for n in self._gameover_nodes:
            if n and n.exists():
                n.delete()
        self._gameover_nodes.clear()

    def set_hint_visible(self, visible: bool) -> None:
        if self._hint_text and self._hint_text.exists():
            self._hint_text.opacity = 0.85 if visible else 0.0

    def cleanup(self) -> None:
        self._announce_timer = None
        self.clear_kill_feed()
        self.clear_game_over()
        for n in (
            self._round_text,
            self._arena_status_text,
            self._phase_text,
            self._timer_text,
            self._alive_text,
            self._hint_text,
            self._announce_node,
        ):
            if n and n.exists():
                n.delete()
        self._round_text = None
        self._arena_status_text = None
        self._phase_text = None
        self._timer_text = None
        self._alive_text = None
        self._hint_text = None
        self._announce_node = None
