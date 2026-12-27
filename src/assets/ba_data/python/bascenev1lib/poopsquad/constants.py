# Released under the MIT License. See LICENSE for details.
"""Shared constants and configuration for PoopSquad survival."""

from __future__ import annotations

import math
from enum import Enum


class GameState(Enum):
    """Exact 10-state authoritative match state machine."""

    WAITING_FOR_PLAYERS = 'WAITING_FOR_PLAYERS'
    ROUND_START = 'ROUND_START'
    AIM_PHASE = 'AIM_PHASE'
    REVEAL_PHASE = 'REVEAL_PHASE'
    FIRE_PHASE = 'FIRE_PHASE'
    PROJECTILE_RESOLUTION = 'PROJECTILE_RESOLUTION'
    ELIMINATION_PHASE = 'ELIMINATION_PHASE'
    SHRINK_PHASE = 'SHRINK_PHASE'
    NEXT_ROUND = 'NEXT_ROUND'
    GAME_OVER = 'GAME_OVER'


# Arena geometry (single source of truth matching generate_poopsquad_arena.py!)
OUTER_WALL_APOTHEM = 16.0
MIDDLE_OUTER_APOTHEM = 9.8
CENTER_HEX_RADIUS = 5.0
CENTER_HEX_APOTHEM = CENTER_HEX_RADIUS * math.cos(math.pi / 6.0)
FLOOR_Y = 0.0
KILL_ZONE_Y = -1.85

# Exact octagonal edge outward normals in XZ plane (k = 0..7)
OCTAGON_NORMALS: tuple[tuple[float, float], ...] = tuple(
    (math.cos(k * (math.pi / 4.0)), math.sin(k * (math.pi / 4.0)))
    for k in range(8)
)

# Hexagon edge outward normals in XZ plane (k = 0..5, vertices at k * pi/3)
HEXAGON_NORMALS: tuple[tuple[float, float], ...] = tuple(
    (math.cos((k + 0.5) * (math.pi / 3.0)), math.sin((k + 0.5) * (math.pi / 3.0)))
    for k in range(6)
)

# Collapse schedule: 0 = All 3 sections; 1 = Outer gone; 2 = Middle gone (Center only)
OUTER_COLLAPSE_ROUND = 3
MIDDLE_COLLAPSE_ROUND = 5

# Player counts
MIN_PLAYERS = 2
MAX_PLAYERS = 12
DEFAULT_PLAYER_COUNT = 4

# Timing defaults (seconds)
SIM_TICK_DT = 0.02
ROUND_START_DURATION = 1.6
AIM_PHASE_DURATION = 6.5
REVEAL_PHASE_DURATION = 0.85
FIRE_PHASE_DURATION = 0.12
MAX_PROJECTILE_RES_DURATION = 3.2
ELIMINATION_PHASE_DURATION = 1.4
SHRINK_PHASE_DURATION = 2.4
GAME_OVER_DURATION = 7.0

# C++ viewer filter / node visibility sentinels (match node.h)
VIEW_PUBLIC = -2
VIEW_LOCAL_HOST = -1
VIEW_NONE = -99

# Weapon / projectile / aiming constants
PROJECTILE_RADIUS = 0.28
PROJECTILE_SPEED = 24.0
PROJECTILE_MAX_BOUNCES = 3
PROJECTILE_MAX_DISTANCE = 95.0
PROJECTILE_WALL_INSET = 0.28
PROJECTILE_SELF_SAFE_DIST = 1.25
MUZZLE_OFFSET = 0.72
PLAYER_HIT_RADIUS = 0.62
AIM_HEIGHT_Y = 0.78

# PoopSquad visual palette (neon toxic green + amber/red projectile options)
COLOR_AIM_WHITE = (1.0, 1.0, 1.0)
COLOR_POOP_GREEN = (0.18, 1.0, 0.28)
COLOR_POOP_GOLD = (1.0, 0.85, 0.15)
COLOR_POOP_RED = (1.0, 0.22, 0.22)

# Distinct player colors supporting up to 12 combatants
PLAYER_COLORS: tuple[tuple[float, float, float], ...] = (
    (0.15, 0.95, 0.30),   # P1 Neon Green
    (0.20, 0.72, 1.00),   # P2 Electric Blue
    (1.00, 0.32, 0.25),   # P3 Crimson
    (1.00, 0.82, 0.15),   # P4 Gold
    (0.85, 0.28, 1.00),   # P5 Violet
    (0.15, 0.95, 0.85),   # P6 Cyan
    (1.00, 0.55, 0.12),   # P7 Orange
    (1.00, 0.42, 0.75),   # P8 Pink
    (0.65, 1.00, 0.20),   # P9 Lime
    (0.45, 0.55, 1.00),   # P10 Indigo
    (0.95, 0.95, 0.95),   # P11 Silver
    (0.72, 0.48, 0.25),   # P12 Classic Poop Brown
)
