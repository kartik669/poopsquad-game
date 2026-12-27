# Released under the MIT License. See LICENSE for details.
"""Authoritative 10-state PoopSquad Hidden-Aiming Ricochet Survival GameActivity."""

from __future__ import annotations

import logging
import weakref
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, override

import bascenev1 as bs

from bascenev1lib.poopsquad.aiming import (
    PoopPlayerSpaz,
    aim_dir_to_stand_angle,
    normalize_xz,
)
from bascenev1lib.poopsquad.arena import PoopSquadArenaController
from bascenev1lib.poopsquad.constants import (
    AIM_PHASE_DURATION,
    COLOR_POOP_GOLD,
    COLOR_POOP_GREEN,
    COLOR_POOP_RED,
    ELIMINATION_PHASE_DURATION,
    FIRE_PHASE_DURATION,
    GAME_OVER_DURATION,
    GameState,
    MAX_PLAYERS,
    MAX_PROJECTILE_RES_DURATION,
    MIDDLE_COLLAPSE_ROUND,
    MIN_PLAYERS,
    OUTER_COLLAPSE_ROUND,
    PLAYER_COLORS,
    REVEAL_PHASE_DURATION,
    ROUND_START_DURATION,
    SHRINK_PHASE_DURATION,
    SIM_TICK_DT,
)
from bascenev1lib.poopsquad.elimination import EliminationController, EliminationRecord
from bascenev1lib.poopsquad.hud import PoopSquadHUD
from bascenev1lib.poopsquad.visibility import (
    CombatantVisibilityRecord,
    VisibilityController,
)
from bascenev1lib.poopsquad.weapon import (
    PoopWeaponManager,
    ProjectileHitEvent,
    ShotSpec,
    TargetState,
)

if TYPE_CHECKING:
    from bascenev1lib.maps import PoopSquadOctagon


class PoopPlayer(bs.Player['PoopTeam']):
    """Human player entry in PoopSquad Survival."""

    def __init__(self) -> None:
        self.combatant_id: str | None = None
        self.survival_rank: int = 0


class PoopTeam(bs.Team[PoopPlayer]):
    """Team entry in PoopSquad Survival."""

    def __init__(self) -> None:
        self.survival_score: int = 0


@dataclass
class PoopCombatant:
    """Simulation state for a human combatant."""

    combatant_id: str
    name: str
    color: tuple[float, float, float]
    highlight: tuple[float, float, float]
    character: str
    player: PoopPlayer
    client_id: int
    local_slot: int
    actor: PoopPlayerSpaz | None = None
    blaster_node: bs.Node | None = None
    alive: bool = True
    kills: int = 0
    ricochet_kills: int = 0
    eliminated_order: int = 0


class PoopSquadSurvivalGame(bs.TeamGameActivity[PoopPlayer, PoopTeam]):
    """Machine Party-inspired hidden-aiming ricochet survival game in PoopSquad."""

    name = 'PoopSquad Survival'
    description = (
        'Move and aim in secret, then reveal and fire ricochet shots simultaneously! '
        'Survive collapsing arena rings to become the last survivor.'
    )
    scoreconfig = bs.ScoreConfig(
        label='Survival', scoretype=bs.ScoreType.POINTS, none_is_winner=True
    )
    announce_player_deaths = False
    allow_mid_activity_joins = False

    @override
    @classmethod
    def get_supported_maps(cls, sessiontype: type[bs.Session]) -> list[str]:
        return ['PoopSquad Arena']

    @override
    @classmethod
    def supports_session_type(cls, sessiontype: type[bs.Session]) -> bool:
        return issubclass(sessiontype, bs.FreeForAllSession) or issubclass(
            sessiontype, bs.Session
        )

    @override
    @classmethod
    def get_available_settings(
        cls, sessiontype: type[bs.Session]
    ) -> list[bs.Setting]:
        return [
            bs.FloatChoiceSetting(
                'Aim Timer',
                choices=[
                    ('Quick (4.0s)', 4.0),
                    ('Standard (6.5s)', 6.5),
                    ('Tactical (9.0s)', 9.0),
                ],
                default=AIM_PHASE_DURATION,
            ),
            bs.BoolSetting('Progressive Shrink', default=True),
        ]

    def __init__(self, settings: dict[Any, Any]) -> None:
        super().__init__(settings)
        self._aim_duration = float(settings.get('Aim Timer', AIM_PHASE_DURATION))
        self._round_start_duration = float(
            settings.get('round_start_duration', ROUND_START_DURATION)
        )
        self._reveal_duration = float(
            settings.get('reveal_duration', REVEAL_PHASE_DURATION)
        )
        self._fire_duration = float(
            settings.get('fire_duration', FIRE_PHASE_DURATION)
        )
        self._max_proj_res_duration = float(
            settings.get('max_proj_res_duration', MAX_PROJECTILE_RES_DURATION)
        )
        self._elim_duration = float(
            settings.get('elim_duration', ELIMINATION_PHASE_DURATION)
        )
        self._shrink_warning_duration = float(
            settings.get('shrink_warning_duration', 0.9)
        )
        self._shrink_fall_duration = float(
            settings.get('shrink_fall_duration', SHRINK_PHASE_DURATION)
        )
        self._game_over_duration = float(
            settings.get('game_over_duration', GAME_OVER_DURATION)
        )
        self._progressive_shrink = bool(settings.get('Progressive Shrink', True))
        self._auto_end_match = bool(settings.get('auto_end_match', True))

        self._state: GameState = GameState.WAITING_FOR_PLAYERS
        self._state_history: list[GameState] = [GameState.WAITING_FOR_PLAYERS]
        self._round_num: int = 1
        self._elim_seq: int = 0
        self._match_started: bool = False
        self._phase_time_left: float = 0.0
        self._phase_elapsed: float = 0.0
        self._round_kills: list[EliminationRecord] = []

        self._combatants: list[PoopCombatant] = []
        self._combatant_by_id: dict[str, PoopCombatant] = {}

        self._arena: PoopSquadArenaController | None = None
        self._visibility = VisibilityController()
        self._weapon: PoopWeaponManager | None = None
        self._elimination: EliminationController | None = None
        self._hud: PoopSquadHUD | None = None

        self._tick_timer: bs.Timer | None = None
        self._phase_timer: bs.Timer | None = None
        self._end_timer: bs.Timer | None = None
        self._shrink_sound: bs.Sound | None = None
        self._champion: PoopCombatant | None = None

    # Public read-only accessors for HUD, scripts, and verification tests
    @property
    def state(self) -> GameState:
        return self._state

    @property
    def state_history(self) -> list[GameState]:
        return list(self._state_history)

    @property
    def round_num(self) -> int:
        return self._round_num

    @property
    def combatants(self) -> list[PoopCombatant]:
        return list(self._combatants)

    @property
    def alive_combatants(self) -> list[PoopCombatant]:
        return [c for c in self._combatants if c.alive]

    @property
    def arena(self) -> PoopSquadArenaController | None:
        return self._arena

    @property
    def champion(self) -> PoopCombatant | None:
        return self._champion

    def _set_state(self, new_state: GameState) -> None:
        self._state = new_state
        self._state_history.append(new_state)
        self._phase_elapsed = 0.0
        self._refresh_hud()

    def _shrink_status_label(self) -> str:
        if self._arena is None:
            return 'ARENA READY'
        if not self._arena.middle_intact:
            return 'FINAL CENTER HEX'
        if not self._arena.outer_intact:
            return 'OUTER RING LOST'
        return 'FULL ARENA'

    def _refresh_hud(self) -> None:
        if self._hud is None:
            return
        labels = {
            GameState.WAITING_FOR_PLAYERS: ('WAITING FOR PLAYERS', (0.9, 0.95, 0.9)),
            GameState.ROUND_START: ('ROUND STARTING', COLOR_POOP_GOLD),
            GameState.AIM_PHASE: ('AIM & HIDE!', COLOR_POOP_GREEN),
            GameState.REVEAL_PHASE: ('REVEAL!', COLOR_POOP_GOLD),
            GameState.FIRE_PHASE: ('FIRE!', COLOR_POOP_RED),
            GameState.PROJECTILE_RESOLUTION: ('RICOCHET FIRE!', COLOR_POOP_RED),
            GameState.ELIMINATION_PHASE: ('ELIMINATION REPORT', COLOR_POOP_GOLD),
            GameState.SHRINK_PHASE: ('ARENA SHRINKING!', COLOR_POOP_RED),
            GameState.NEXT_ROUND: ('NEXT ROUND', COLOR_POOP_GREEN),
            GameState.GAME_OVER: ('CHAMPION CROWNED!', COLOR_POOP_GREEN),
        }
        label, col = labels[self._state]
        timed = self._state in (
            GameState.ROUND_START,
            GameState.AIM_PHASE,
            GameState.REVEAL_PHASE,
        )
        self._hud.update_header(
            round_num=self._round_num,
            phase_label=label,
            time_left=self._phase_time_left if timed else None,
            alive_count=len(self.alive_combatants),
            total_count=len(self._combatants),
            shrink_status=self._shrink_status_label(),
            phase_color=col,
        )

    @override
    def on_transition_in(self) -> None:
        super().on_transition_in()
        self._arena = PoopSquadArenaController(self.map)  # type: ignore[arg-type]
        self._weapon = PoopWeaponManager()
        self._elimination = EliminationController()
        self._hud = PoopSquadHUD()
        try:
            self._shrink_sound = bs.getsound('poopsquad_shrink_warn')
        except Exception:
            self._shrink_sound = None
        self._set_state(GameState.WAITING_FOR_PLAYERS)

    @override
    def on_begin(self) -> None:
        super().on_begin()
        self._setup_waiting_and_start()

    @override
    def on_player_join(self, player: PoopPlayer) -> None:
        super().on_player_join(player)
        if not self._match_started:
            return
        # Late join before WAITING_FOR_PLAYERS finishes could be added safely here;
        # after match begins mid-activity joins remain spectator/disabled.

    @override
    def on_player_leave(self, player: PoopPlayer) -> None:
        super().on_player_leave(player)
        cid = player.combatant_id
        if cid and cid in self._combatant_by_id:
            comb = self._combatant_by_id[cid]
            if comb.alive and self._elimination is not None:
                self._elimination.eliminate(
                    combatant_id=comb.combatant_id,
                    combatant_name=comb.name,
                    actor=comb.actor,
                    reason='fall',
                    round_num=self._round_num,
                )
                self._mark_combatant_dead(comb, reason='fall')
        self._visibility.update_local_viewports(self._build_vis_records())

    @override
    def on_end(self) -> None:
        self._cleanup_resources()
        super().on_end()

    @override
    def on_expire(self) -> None:
        self._cleanup_resources()
        super().on_expire()

    def _cleanup_resources(self) -> None:
        self._stop_timers()
        self._visibility.reset()
        self._clear_all_combatants()
        self._champion = None
        self._round_kills.clear()
        self._shrink_sound = None
        if self._weapon is not None:
            self._weapon.cleanup()
            self._weapon = None
        if self._elimination is not None:
            self._elimination.cleanup()
            self._elimination = None
        if self._arena is not None:
            self._arena.cleanup()
            self._arena = None
        if self._hud is not None:
            self._hud.cleanup()
            self._hud = None

    def _stop_timers(self) -> None:
        self._tick_timer = None
        self._phase_timer = None
        self._end_timer = None

    def _setup_waiting_and_start(self) -> None:
        """Execute State 1 (WAITING_FOR_PLAYERS) spawning and enter Round 1."""
        self._match_started = True
        self._clear_all_combatants()
        assert self._arena is not None
        assert self._weapon is not None
        assert self._elimination is not None
        self._elimination.reset()
        self._round_num = 1
        self._elim_seq = 0
        self._champion = None

        human_players = list(self.players)[:MAX_PLAYERS]
        local_slot_counter = 0

        # 1. Create entries for joined humans (up to MAX_PLAYERS, zero bots).
        for idx, p in enumerate(human_players):
            cid = f'player_{idx}'
            sp = p.sessionplayer
            dev = sp.inputdevice
            client_id = int(dev.client_id) if dev is not None else -1
            if client_id == -1:
                slot = local_slot_counter
                local_slot_counter += 1
            else:
                slot = -1
            base_col = PLAYER_COLORS[idx % len(PLAYER_COLORS)]
            pcol = tuple(float(c) for c in (p.color or base_col))
            phigh = tuple(float(c) for c in (p.highlight or COLOR_POOP_GREEN))
            comb = PoopCombatant(
                combatant_id=cid,
                name=p.getname(),
                color=(pcol[0], pcol[1], pcol[2]),
                highlight=(phigh[0], phigh[1], phigh[2]),
                character=p.character or 'Spaz',
                player=p,
                client_id=client_id,
                local_slot=slot,
            )
            p.combatant_id = cid
            self._combatants.append(comb)
            self._combatant_by_id[cid] = comb

        # 2. Spawn every human combatant at valid starting points facing center
        if self._combatants:
            spawns = self._arena.get_active_spawn_points(len(self._combatants))
            for idx, comb in enumerate(self._combatants):
                sx, sy, sz = spawns[idx % len(spawns)]
                dx, dz = normalize_xz(-sx, -sz)
                self._spawn_combatant_actor(comb, (sx, max(0.55, sy), sz), (dx, dz))

        self._visibility.apply_open_visibility(self._build_vis_records())
        self._refresh_hud()
        # Start repeating 50Hz simulation ticker cleanly once (weakref avoids self-cycle)
        self._tick_timer = bs.Timer(
            SIM_TICK_DT, bs.WeakCallStrict(self._on_sim_tick), repeat=True
        )

        # Transition smoothly from WAITING_FOR_PLAYERS into ROUND_START
        self._phase_timer = bs.Timer(
            0.25, bs.WeakCallStrict(self._enter_round_start)
        )

    def _clear_all_combatants(self) -> None:
        from bascenev1lib.actor.playerspaz import PlayerSpaz

        for c in self._combatants:
            if c.blaster_node and c.blaster_node.exists():
                c.blaster_node.delete()
            if c.actor is not None:
                c.actor._on_eliminated_cb = None
                if isinstance(c.actor, PlayerSpaz) and c.actor._connected_to_player:
                    try:
                        c.actor.disconnect_controls_from_player()
                    except Exception:
                        pass
                if c.actor.beam_node and c.actor.beam_node.exists():
                    c.actor.beam_node.delete()
                c.actor.beam_node = None
                if c.actor.node and c.actor.node.exists():
                    c.actor.node.delete()
                c.actor.extra_nodes.clear()
                c.actor = None
            if c.player is not None and c.player.exists():
                try:
                    c.player.resetinput()
                    c.player.actor = None
                except Exception:
                    pass
            c.blaster_node = None
        self._combatants.clear()
        self._combatant_by_id.clear()

    def _spawn_combatant_actor(
        self,
        comb: PoopCombatant,
        pos: tuple[float, float, float],
        aim_dir: tuple[float, float],
    ) -> None:
        assert self._weapon is not None

        self_ref = weakref.ref(self)
        comb_ref = weakref.ref(comb)

        def _on_actor_elim(actor: Any, msg: Any) -> None:
            game = self_ref()
            c = comb_ref()
            if game is None or c is None or not c.alive or game.has_ended():
                return
            reason = (
                'fall'
                if isinstance(msg, bs.DieMessage)
                and msg.how in (bs.DeathType.FALL, bs.DeathType.OUT_OF_BOUNDS)
                else 'direct'
            )
            game._handle_external_or_fall_elimination(c, reason=reason)

        actor = PoopPlayerSpaz(
            player=comb.player,
            color=comb.color,
            highlight=comb.highlight,
            character=comb.character,
            aim_dir=aim_dir,
            on_eliminated=_on_actor_elim,
        )
        actor.connect_controls_to_player()
        comb.player.actor = actor

        actor.node.name = comb.name
        actor.node.name_color = comb.color
        actor.handlemessage(
            bs.StandMessage(pos, aim_dir_to_stand_angle(aim_dir[0], aim_dir[1]))
        )

        blaster = self._weapon.create_blaster_prop(pos, aim_dir)
        if blaster is not None:
            actor.register_extra_node(blaster)

        comb.actor = actor
        comb.blaster_node = blaster
        comb.alive = True

    def _build_vis_records(self) -> list[CombatantVisibilityRecord]:
        out: list[CombatantVisibilityRecord] = []
        for c in self._combatants:
            pos = (0.0, 0.5, 0.0)
            actor_nodes: list[bs.Node] = []
            beam_node: bs.Node | None = None
            if c.actor is not None:
                actor_nodes = c.actor.get_all_actor_nodes()
                beam_node = c.actor.beam_node
                if c.actor.node and c.actor.node.exists():
                    p = c.actor.node.position
                    pos = (float(p[0]), float(p[1]), float(p[2]))
            out.append(
                CombatantVisibilityRecord(
                    combatant_id=c.combatant_id,
                    client_id=c.client_id,
                    local_slot=c.local_slot,
                    actor_nodes=actor_nodes,
                    beam_node=beam_node,
                    alive=c.alive,
                    position=pos,
                )
            )
        return out

    def _is_match_finished(self) -> bool:
        alive_count = len(self.alive_combatants)
        if len(self._combatants) == 0 or alive_count == 0:
            return True
        if len(self._combatants) >= MIN_PLAYERS and alive_count <= 1:
            return True
        return False

    # ------------------------------------------------------------------
    # State Transitions (States 2 through 10)
    # ------------------------------------------------------------------

    def _enter_round_start(self) -> None:
        if self._is_match_finished():
            self._enter_game_over()
            return
        self._round_kills.clear()
        self._phase_time_left = self._round_start_duration
        self._set_state(GameState.ROUND_START)

        if self._hud is not None:
            self._hud.announce(
                f'ROUND {self._round_num}', color=COLOR_POOP_GREEN, duration=1.1
            )

        for c in self.alive_combatants:
            if c.actor is not None:
                c.actor.unlock_for_phase(show_beam=False, allow_move=True)

        self._visibility.apply_open_visibility(self._build_vis_records())
        self._phase_timer = bs.Timer(
            self._round_start_duration, bs.WeakCallStrict(self._enter_aim_phase)
        )

    def _enter_aim_phase(self) -> None:
        if self._is_match_finished():
            self._enter_game_over()
            return
        self._phase_time_left = self._aim_duration
        self._set_state(GameState.AIM_PHASE)

        if self._hud is not None:
            self._hud.announce(
                'AIM IN SECRET!', color=COLOR_POOP_GREEN, duration=1.0, scale=1.45
            )
            self._hud.set_hint_visible(True)

        for c in self.alive_combatants:
            if c.actor is not None:
                c.actor.unlock_for_phase(show_beam=True, allow_move=True)

        self._visibility.apply_aim_phase(self._build_vis_records())
        self._phase_timer = bs.Timer(
            self._aim_duration, bs.WeakCallStrict(self._enter_reveal_phase)
        )

    def _enter_reveal_phase(self) -> None:
        self._phase_timer = None
        if self._state != GameState.AIM_PHASE:
            return
        self._phase_time_left = self._reveal_duration
        self._set_state(GameState.REVEAL_PHASE)

        for c in self.alive_combatants:
            if c.actor is not None:
                c.actor.lock_for_reveal(show_beam=True)

        self._visibility.apply_reveal_phase(self._build_vis_records(), show_aim_beams=True)

        if self._hud is not None:
            self._hud.announce('REVEAL!', color=COLOR_POOP_GOLD, duration=0.85, scale=1.8)
            self._hud.set_hint_visible(False)

        self._phase_timer = bs.Timer(
            self._reveal_duration, bs.WeakCallStrict(self._enter_fire_phase)
        )

    def _enter_fire_phase(self) -> None:
        self._phase_timer = None
        if self._state != GameState.REVEAL_PHASE:
            return
        assert self._weapon is not None
        self._set_state(GameState.FIRE_PHASE)

        for c in self.alive_combatants:
            if c.actor is not None:
                c.actor.lock_for_reveal(show_beam=False)

        self._visibility.apply_open_visibility(self._build_vis_records())

        shots: list[ShotSpec] = []
        for c in self.alive_combatants:
            if c.actor is None or not c.actor.node or not c.actor.node.exists():
                continue
            origin, dir_xz = c.actor.get_muzzle_pose()
            shots.append(
                ShotSpec(
                    shooter_id=c.combatant_id,
                    origin=origin,
                    direction=dir_xz,
                    color=COLOR_POOP_GREEN,
                    shooter_actor=c.actor,
                )
            )

        self._weapon.fire_simultaneous(shots, play_audio=True)
        if self._hud is not None:
            self._hud.announce('FIRE!', color=COLOR_POOP_RED, duration=0.65, scale=2.0)

        self._phase_timer = bs.Timer(
            self._fire_duration, bs.WeakCallStrict(self._enter_projectile_resolution)
        )

    def _enter_projectile_resolution(self) -> None:
        self._phase_timer = None
        if self._state != GameState.FIRE_PHASE:
            return
        self._set_state(GameState.PROJECTILE_RESOLUTION)

    def _enter_elimination_phase(self) -> None:
        self._phase_timer = None
        if self._state != GameState.PROJECTILE_RESOLUTION:
            return
        assert self._weapon is not None
        self._weapon.clear_projectiles()
        self._check_void_falls()
        self._set_state(GameState.ELIMINATION_PHASE)

        if self._hud is not None:
            if self._round_kills:
                msg = f'{len(self._round_kills)} ELIMINATED!'
                col = COLOR_POOP_RED
            else:
                msg = 'NO CASUALTIES!'
                col = COLOR_POOP_GREEN
            self._hud.announce(msg, color=col, duration=1.0, scale=1.45)

        self._phase_timer = bs.Timer(
            self._elim_duration, bs.WeakCallStrict(self._after_elim_summary)
        )

    def _after_elim_summary(self) -> None:
        if self._state != GameState.ELIMINATION_PHASE:
            return
        if self._should_shrink_this_round() and not self._is_match_finished():
            self._enter_shrink_phase()
        else:
            self._enter_next_round()

    def _should_shrink_this_round(self) -> bool:
        if not self._progressive_shrink or self._arena is None:
            return False
        if self._round_num >= OUTER_COLLAPSE_ROUND and self._arena.outer_intact:
            return True
        if self._round_num >= MIDDLE_COLLAPSE_ROUND and self._arena.middle_intact:
            return True
        return False

    def _enter_shrink_phase(self) -> None:
        self._phase_timer = None
        assert self._arena is not None
        self._set_state(GameState.SHRINK_PHASE)

        target = self._arena.next_shrink_target()
        if target is None:
            self._enter_next_round()
            return

        label = 'OUTER RING COLLAPSING!' if target == 'outer' else 'MIDDLE RING COLLAPSING!'
        if self._hud is not None:
            self._hud.announce(label, color=COLOR_POOP_RED, duration=1.8, scale=1.55)
        if self._shrink_sound is not None:
            self._shrink_sound.play(1.2, (0.0, 2.0, 0.0))

        self._arena.trigger_next_shrink(
            warning_duration=self._shrink_warning_duration,
            fall_duration=self._shrink_fall_duration,
            on_complete=bs.WeakCallPartial(self._on_shrink_complete),
        )

    def _on_shrink_complete(self, _target: str | None) -> None:
        if self.has_ended() or self._state != GameState.SHRINK_PHASE:
            return
        self._enter_next_round()

    def _enter_next_round(self) -> None:
        self._phase_timer = None
        self._check_void_falls()
        self._set_state(GameState.NEXT_ROUND)

        if self._is_match_finished():
            self._phase_timer = bs.Timer(
                0.2, bs.WeakCallStrict(self._enter_game_over)
            )
            return

        self._round_num += 1
        self._phase_timer = bs.Timer(
            0.25, bs.WeakCallStrict(self._enter_round_start)
        )

    def _enter_game_over(self) -> None:
        self._phase_timer = None
        if self._state == GameState.GAME_OVER:
            return
        if self._weapon is not None:
            self._weapon.clear_projectiles()
        self._visibility.apply_open_visibility(self._build_vis_records())
        self._set_state(GameState.GAME_OVER)

        # Rank all combatants: alive champion 1st, then latest eliminated -> earliest
        alive = self.alive_combatants
        ordered = list(alive) + sorted(
            (c for c in self._combatants if not c.alive),
            key=lambda c: (-c.eliminated_order, -c.kills),
        )
        champ = ordered[0] if ordered else None
        self._champion = champ
        champ_name = champ.name if champ is not None else 'NO WINNER'

        if champ is not None and champ.actor is not None and champ.actor.node:
            champ.actor.lock_for_reveal(show_beam=False)
            if champ.actor.is_alive():
                champ.actor.node.handlemessage('celebrate', 3500)

        rankings: list[tuple[int, str, int, str]] = []
        for idx, c in enumerate(ordered, start=1):
            tag = 'CHAMPION' if idx == 1 else f'OUT R?'
            if self._elimination is not None:
                for rec in reversed(self._elimination.records):
                    if rec.victim_id == c.combatant_id:
                        tag = f'R{rec.round_num} {rec.reason.upper()}'
                        break
            if idx == 1:
                tag = 'SURVIVOR' if c.alive else 'TIEBREAK'
            rankings.append((idx, c.name, c.kills, tag))

            if c.player is not None:
                c.player.survival_rank = idx
                pts = max(0, (len(ordered) - idx) * 10 + c.kills * 5 + (25 if idx == 1 else 0))
                c.player.team.survival_score = pts

        if self._hud is not None:
            self._hud.show_game_over(champion_name=champ_name, rankings=rankings)
            self._hud.set_hint_visible(False)

        if self._auto_end_match:
            self._end_timer = bs.Timer(
                self._game_over_duration, bs.WeakCallStrict(self.end_game)
            )

    @override
    def end_game(self) -> None:
        if self.has_ended():
            return
        results = bs.GameResults()
        for team in self.teams:
            results.set_team_score(team, team.survival_score)
        self.end(results=results)

    def restart_match(self) -> None:
        """Restart full PoopSquad match immediately cleanly (arena, rounds, bots, HUD)."""
        if self.has_ended():
            return
        with self.context:
            self._stop_timers()
            self._visibility.reset()
            if self._weapon is not None:
                self._weapon.clear_projectiles()
            if self._hud is not None:
                self._hud.clear_game_over()
                self._hud.clear_kill_feed()
            # Restore collapsed ring meshes if restarting inside same activity instance
            if self._arena is not None:
                self._arena.restore_rings()
            else:
                self._arena = PoopSquadArenaController(self.map)  # type: ignore[arg-type]
            self._setup_waiting_and_start()

    # ------------------------------------------------------------------
    # Simulation Tick & Elimination Handlers
    # ------------------------------------------------------------------

    def _on_sim_tick(self) -> None:
        if self.has_ended():
            return
        self._phase_elapsed += SIM_TICK_DT

        # Decrement displayed countdown during timed phases
        if self._state in (
            GameState.ROUND_START,
            GameState.AIM_PHASE,
            GameState.REVEAL_PHASE,
        ):
            self._phase_time_left = max(0.0, self._phase_time_left - SIM_TICK_DT)

        # Always detect void falls cleanly except WAITING / GAME_OVER
        if self._state not in (GameState.WAITING_FOR_PLAYERS, GameState.GAME_OVER):
            self._check_void_falls()

        # Sync blaster visual props cleanly onto characters
        if self._weapon is not None:
            for c in self._combatants:
                if c.actor and c.actor.node and c.actor.node.exists():
                    self._weapon.sync_blaster_prop(
                        c.blaster_node,
                        c.actor.node.position,
                        (c.actor.aim_dx, c.actor.aim_dz),
                        alive=c.alive,
                    )

        # State-specific per-tick updates
        if self._state == GameState.AIM_PHASE:
            for c in self.alive_combatants:
                if c.actor is not None:
                    c.actor.step_aim(SIM_TICK_DT)

            self._visibility.update_local_viewports(self._build_vis_records())

            if self._is_match_finished():
                # Remaining survivor check during aiming -> proceed directly to end round.
                self._enter_next_round()
                return

        elif self._state == GameState.PROJECTILE_RESOLUTION:
            assert self._weapon is not None

            def _get_targets() -> list[TargetState]:
                targets: list[TargetState] = []
                for c in self.alive_combatants:
                    if c.actor and c.actor.node and c.actor.node.exists() and c.actor.is_alive():
                        p = c.actor.node.position
                        targets.append(
                            TargetState(
                                c.combatant_id,
                                c.actor,
                                float(p[0]),
                                float(p[1]),
                                float(p[2]),
                            )
                        )
                return targets

            self._weapon.step(
                SIM_TICK_DT,
                _get_targets,
                on_player_hit=self._on_projectile_hit,
            )
            if (
                not self._weapon.has_active_projectiles
                or self._phase_elapsed >= self._max_proj_res_duration
            ):
                self._enter_elimination_phase()

        self._refresh_hud()

    def _on_projectile_hit(self, ev: ProjectileHitEvent) -> None:
        victim = self._combatant_by_id.get(ev.victim_id)
        if victim is None or not victim.alive:
            return
        shooter = self._combatant_by_id.get(ev.shooter_id)
        if shooter is not None and shooter.combatant_id != victim.combatant_id:
            shooter.kills += 1
            if ev.bounce_count >= 1:
                shooter.ricochet_kills += 1

        reason = 'ricochet' if ev.bounce_count >= 1 else 'direct'
        assert self._elimination is not None
        rec = self._elimination.eliminate(
            combatant_id=victim.combatant_id,
            combatant_name=victim.name,
            actor=victim.actor,
            reason=reason,
            round_num=self._round_num,
            killer_id=shooter.combatant_id if shooter else ev.shooter_id,
            killer_name=shooter.name if shooter else ev.shooter_id,
            bounce_count=ev.bounce_count,
            impulse_xz=ev.dir_xz,
        )
        self._mark_combatant_dead(victim, reason=reason, rec=rec)

    def _check_void_falls(self) -> None:
        if self._arena is None:
            return
        for c in list(self.alive_combatants):
            if c.actor is None or not c.actor.node or not c.actor.node.exists():
                self._handle_external_or_fall_elimination(c, reason='fall')
                continue
            pos = c.actor.node.position
            if self._arena.is_point_below_kill_zone(pos[0], pos[1], pos[2]):
                self._handle_external_or_fall_elimination(c, reason='fall')

    def _handle_external_or_fall_elimination(
        self, comb: PoopCombatant, *, reason: str
    ) -> None:
        if not comb.alive or self._elimination is None:
            return
        rec = self._elimination.eliminate(
            combatant_id=comb.combatant_id,
            combatant_name=comb.name,
            actor=comb.actor,
            reason=reason,
            round_num=self._round_num,
        )
        self._mark_combatant_dead(comb, reason=reason, rec=rec)

    def _mark_combatant_dead(
        self,
        comb: PoopCombatant,
        *,
        reason: str,
        rec: EliminationRecord | None = None,
    ) -> None:
        if not comb.alive:
            return
        comb.alive = False
        self._elim_seq += 1
        comb.eliminated_order = self._elim_seq
        if rec is not None:
            self._round_kills.append(rec)
            if self._hud is not None:
                if reason == 'fall':
                    feed = f'{comb.name} fell into the void!'
                elif reason == 'ricochet' and rec.killer_name:
                    feed = f'{rec.killer_name} bank-terminated {comb.name}!'
                elif rec.killer_name:
                    feed = f'{rec.killer_name} eliminated {comb.name}!'
                else:
                    feed = f'{comb.name} eliminated!'
                self._hud.add_kill_feed(feed, color=COLOR_POOP_GREEN)

        # Hide eliminated combatant's aim beam/blaster cleanly
        self._visibility.update_local_viewports(self._build_vis_records())
        self._refresh_hud()
