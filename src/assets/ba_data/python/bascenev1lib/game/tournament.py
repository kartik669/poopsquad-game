# Released under the MIT License. See LICENSE for details.
"""Tournament dynamic multi-round elimination mini-game."""

import logging
from typing import TYPE_CHECKING, override

import babase
import bascenev1 as bs

from bascenev1lib.actor.scoreboard import Scoreboard
from bascenev1lib.actor.playerspaz import PlayerSpaz

if TYPE_CHECKING:
    from typing import Any, Sequence


def calculate_tournament_progression(starting_players: int) -> list[int]:
    """Calculates target survivor counts for each round until 1."""
    if starting_players <= 1:
        return [1]
    
    if starting_players == 12:
        return [8, 5, 3, 2, 1]
    elif starting_players == 11:
        return [7, 4, 2, 1]
    elif starting_players == 10:
        return [7, 4, 2, 1]
    elif starting_players == 9:
        return [6, 4, 2, 1]
    elif starting_players == 8:
        return [5, 3, 2, 1]
    elif starting_players == 7:
        return [5, 3, 2, 1]
    elif starting_players == 6:
        return [4, 2, 1]
    elif starting_players == 5:
        return [3, 2, 1]
    elif starting_players == 4:
        return [2, 1]
    elif starting_players == 3:
        return [2, 1]
    else:  # 2 players
        return [1]


def get_map_for_round(round_number: int, is_final: bool) -> str:
    """Returns the specific map for the current round."""
    if is_final:
        return 'Tower D'  # Special difficult map for the finals
        
    maps = [
        'Courtyard',
        'Football Stadium',
        'Rampage',
        'Zigzag',
        'Monkey Face'
    ]
    # Use modulo so we don't crash if there are unexpectedly many rounds
    index = (round_number - 1) % len(maps)
    return maps[index]


class Player(bs.Player['Team']):
    """Our player type for this game."""
    def __init__(self) -> None:
        self.eliminated = False


class Team(bs.Team[Player]):
    """Our team type for this game."""
    def __init__(self) -> None:
        pass


class TournamentSession(bs.FreeForAllSession):
    """Custom session for handling human tournaments up to 12 players."""

    @override
    def get_max_players(self) -> int:
        """Allow up to 12 human players to join."""
        return 12

    def __init__(self) -> None:
        super().__init__()
        self.max_players = 12

        self.customdata['tournament_round'] = 1
        self.customdata['tournament_progression'] = []
        self.customdata['tournament_qualified_sessionplayers'] = []
        self.customdata['tournament_qualified_names'] = []
        self.customdata['tournament_complete'] = False

        # Override normal series length
        self._ffa_series_length = 1

        # Ensure next game spec is TournamentEliminationGame instead of default DeathMatch
        initial_map = get_map_for_round(1, False)
        self._next_game_spec = {
            'settings': {'map': initial_map},
            'resolved_type': TournamentEliminationGame,
            'type': TournamentEliminationGame,
        }
        self._instantiate_next_game()

    @property
    def min_players(self) -> int:
        return 2

    @min_players.setter
    def min_players(self, val: int) -> None:
        pass

    @override
    def get_next_game_description(
        self, *, langstr: bool = False
    ) -> Any:
        return TournamentEliminationGame.get_settings_display_string(
            self._next_game_spec, langstr=langstr
        )

    @override
    def _get_playlist(self) -> list[dict[str, Any]]:
        is_final = len(self.customdata.get('tournament_progression', [])) == 1
        initial_map = get_map_for_round(1, is_final)
        return [{'settings': {'map': initial_map}, 'type': TournamentEliminationGame}]

    @override
    def on_activity_end(self, activity: bs.Activity, results: Any) -> None:
        if self.customdata.get('tournament_complete', False):
            # Tournament finished! End host session or return to main menu
            bs.timer(3.0, self._restart_or_exit)
            return

        if isinstance(activity, TournamentEliminationGame):
            # The activity handles updating round and qualification data before ending.
            next_round = self.customdata['tournament_round']
            progression = self.customdata['tournament_progression']
            
            is_final = False
            if next_round <= len(progression):
                is_final = (progression[next_round - 1] == 1)
            else:
                is_final = True
                
            next_map = get_map_for_round(next_round, is_final)
            self.setactivity(bs.newactivity(TournamentEliminationGame, settings={'map': next_map}))
        else:
            # When leaving JoinActivity or lobby, launch Round 1!
            initial_map = get_map_for_round(1, False)
            self.setactivity(bs.newactivity(TournamentEliminationGame, settings={'map': initial_map}))

    def _restart_or_exit(self) -> None:
        babase.pushcall(lambda: bs.new_host_session(TournamentSession))


# ba_meta export bascenev1.GameActivity
class TournamentEliminationGame(bs.TeamGameActivity[Player, Team]):
    """Dynamic multi-round elimination tournament."""

    name = 'Tournament'
    description = 'Survive to advance to the next round.'
    scoreconfig = bs.ScoreConfig(
        label='Survived', scoretype=bs.ScoreType.POINTS, none_is_winner=True
    )
    announce_player_deaths = True
    allow_mid_activity_joins = False

    @override
    @classmethod
    def supports_session_type(cls, sessiontype: type[bs.Session]) -> bool:
        return issubclass(sessiontype, bs.FreeForAllSession)

    @override
    @classmethod
    def get_supported_maps(cls, sessiontype: type[bs.Session]) -> list[str]:
        return ['Courtyard', 'Tower D', 'Rampage', 'Football Stadium', 'Happy Thoughts', 'Monkey Face', 'Zigzag']

    def __init__(self, settings: dict):
        super().__init__(settings)
        self._epic_mode = False
        self._scoreboard = Scoreboard()
        self._round_number = 1
        self._progression: list[int] = []
        self._qualified_players: list[Player] = []
        self._is_round_active = False
        self._target_survivors = 1
        self._hud_text: bs.Node | None = None

    @override
    def on_transition_in(self) -> None:
        super().on_transition_in()
        self.default_music = (
            bs.MusicType.EPIC if self._epic_mode else bs.MusicType.SURVIVAL
        )

    @override
    def on_begin(self) -> None:
        super().on_begin()

        session = self.session
        self._is_round_active = False

        if session.customdata.get('tournament_round', 1) == 1:
            human_players = list(session.sessionplayers)
            starting_players = len(human_players)
            if starting_players < 2:
                starting_players = 2
            if starting_players > 12:
                starting_players = 12

            session.customdata['tournament_progression'] = calculate_tournament_progression(starting_players)
            session.customdata['tournament_qualified_sessionplayers'] = list(human_players)
            session.customdata['tournament_qualified_names'] = [
                str(sp.getname()) for sp in human_players if hasattr(sp, 'getname')
            ]

        self._progression = session.customdata['tournament_progression']
        self._round_number = session.customdata['tournament_round']

        if self._round_number <= len(self._progression):
            self._target_survivors = self._progression[self._round_number - 1]
        else:
            self._target_survivors = 1

        bs.timer(0.5, self._announce_round)
        bs.timer(3.0, self._begin_round_fight)

    @override
    def on_player_join(self, player: Player) -> None:
        qualified_players = self.session.customdata.get('tournament_qualified_sessionplayers', [])
        qualified_names = self.session.customdata.get('tournament_qualified_names', [])
        round_num = self.session.customdata.get('tournament_round', 1)

        p_name = str(player.getname())
        p_full = str(player.getname(full=True)) if hasattr(player, 'getname') else p_name

        is_qualified = False
        if round_num == 1:
            is_qualified = True
        elif player.sessionplayer in qualified_players:
            is_qualified = True
        elif p_name in qualified_names or p_full in qualified_names:
            is_qualified = True

        if is_qualified:
            player.eliminated = False
            self._qualified_players.append(player)
            self.spawn_player_spaz(player)
        else:
            player.eliminated = True

        self._update_hud()

    def _announce_round(self) -> None:
        qualified_humans = self.session.customdata.get('tournament_qualified_sessionplayers', [])
        total_qualified = len(qualified_humans)

        is_final = (self._target_survivors == 1 and total_qualified == 2)
        title = "FINAL ROUND" if is_final else f"ROUND {self._round_number}"
        map_name = self.map.getname()

        subtitle = (
            f"MAP: {map_name}\n{total_qualified} PLAYERS REMAIN\n"
            f"{self._target_survivors} WILL QUALIFY\n"
            f"{max(0, total_qualified - self._target_survivors)} WILL BE ELIMINATED"
        )
        if is_final:
            subtitle = f"MAP: {map_name}\n1 WINNER\n1 ELIMINATED"

        bs.broadcastmessage(title, color=(1, 1, 0))
        bs.broadcastmessage(subtitle, color=(0.7, 0.7, 0.7))

    def _begin_round_fight(self) -> None:
        self._is_round_active = True
        bs.broadcastmessage("GO!", color=(0, 1, 0))
        from bascenev1 import classicassets
        try:
            classicassets.audio.boxing_bell.get().play()
        except Exception:
            pass

    def _get_alive_humans(self) -> list[Player]:
        return [p for p in self._qualified_players if not getattr(p, 'eliminated', False)]

    def _get_alive_players(self) -> list[Player]:
        return self._get_alive_humans()

    def _update_hud(self) -> None:
        alive = len(self._get_alive_players())
        qualified_humans = self.session.customdata.get('tournament_qualified_sessionplayers', [])
        total_qualified = len(qualified_humans)

        is_final = (self._target_survivors == 1 and total_qualified == 2)
        title = "FINAL ROUND" if is_final else f"ROUND {self._round_number}"
        map_name = self.map.getname()

        text = f"{title}\nMAP: {map_name}\nALIVE: {alive} / {total_qualified}\nQUALIFICATION TARGET: {self._target_survivors}"
        
        if not self._hud_text:
            self._hud_text = bs.newnode(
                'text',
                attrs={
                    'text': text,
                    'scale': 1.0,
                    'position': (0, -40),
                    'v_attach': 'top',
                    'h_attach': 'center',
                    'h_align': 'center',
                    'v_align': 'top',
                    'color': (1, 1, 1, 0.8),
                    'shadow': 1.0,
                    'flatness': 1.0,
                }
            )
        else:
            self._hud_text.text = text

    @override
    def spawn_player_spaz(
        self,
        player: Player,
        position: Sequence[float] | None = None,
        angle: float | None = None,
    ) -> PlayerSpaz:
        if position is None:
            position = self.map.get_ffa_start_position(self.players)
        spaz = super().spawn_player_spaz(player, position, angle)
        return spaz

    @override
    def handlemessage(self, msg: Any) -> Any:
        if isinstance(msg, bs.PlayerDiedMessage):
            super().handlemessage(msg)
            
            player = msg.getplayer(Player)
            if not player or getattr(player, 'eliminated', False):
                return None
                
            player.eliminated = True
            self._update_hud()
                
            killer = msg.getkillerplayer(Player)
            killer_name = None
            if killer is not None and killer is not player:
                killer_name = str(killer.getname())
            elif player.actor and getattr(player.actor, 'last_attacker_name', None):
                killer_name = getattr(player.actor, 'last_attacker_name')
                
            if killer_name:
                bs.broadcastmessage(f"{player.getname()} ELIMINATED BY {killer_name}!", color=(1, 0, 0))
            else:
                bs.broadcastmessage(f"{player.getname()} SUICIDED / ELIMINATED!", color=(1, 0, 0))
                
            self._check_round_end()
            return None

        return super().handlemessage(msg)

    def _check_round_end(self) -> None:
        if not self._is_round_active:
            return
        alive = self._get_alive_players()
        if len(alive) <= self._target_survivors:
            self._is_round_active = False
            self._end_round(self._get_alive_humans())

    def _end_round(self, survivors_h: list[Player]) -> None:
        total_survivors = len(survivors_h)
        if total_survivors == 0:
            # Sudden death fallback if everyone died simultaneously
            bs.broadcastmessage("DOUBLE ELIMINATION! SUDDEN DEATH!", color=(1, 0.5, 0))
            for p in self._qualified_players:
                p.eliminated = False
                self.spawn_player_spaz(p)
            self._is_round_active = True
            return

        self.session.customdata['tournament_qualified_sessionplayers'] = [
            p.sessionplayer for p in survivors_h
        ]
        self.session.customdata['tournament_qualified_names'] = [
            str(p.getname()) for p in survivors_h
        ]
        self.session.customdata['tournament_round'] += 1

        is_final = (self._target_survivors == 1)
        if is_final:
            self.session.customdata['tournament_complete'] = True
            self._show_champion_celebration(survivors_h[0])
        else:
            bs.broadcastmessage(
                f"ROUND {self._round_number} COMPLETE\n{total_survivors} PLAYERS QUALIFIED",
                color=(0, 1, 0),
            )
            bs.timer(3.0, self.end_game)

    def _show_champion_celebration(self, champion: Player) -> None:
        from bascenev1._messages import CelebrateMessage
        from bascenev1 import classicassets
        
        try:
            classicassets.audio.boxing_bell.get().play()
            classicassets.audio.cheer.get().play()
        except Exception:
            pass
            
        try:
            bs.cameraflash()
        except Exception:
            pass
        
        self.slow_motion = True
        
        if champion.actor:
            champion.actor.handlemessage(CelebrateMessage(duration=20.0))
            
        champ_name = champion.getname()
        
        bs.newnode(
            'text',
            attrs={
                'text': '🏆 TOURNAMENT CHAMPION 🏆',
                'scale': 2.0,
                'position': (0, 80),
                'v_attach': 'center',
                'h_attach': 'center',
                'h_align': 'center',
                'v_align': 'center',
                'color': (1.0, 0.85, 0.1, 1.0),
                'shadow': 1.0,
                'flatness': 0.0,
            }
        )
        
        bs.newnode(
            'text',
            attrs={
                'text': f"{champ_name} WINS!",
                'scale': 2.8,
                'position': (0, -20),
                'v_attach': 'center',
                'h_attach': 'center',
                'h_align': 'center',
                'v_align': 'center',
                'color': bs.safecolor(champion.team.color + (1,)),
                'shadow': 1.0,
                'flatness': 0.0,
            }
        )
        
        try:
            self.show_zoom_message(
                f"{champ_name} IS THE CHAMPION!",
                scale=1.2,
                color=bs.safecolor(champion.team.color),
            )
        except Exception:
            pass
        
        bs.timer(10.0, self.end_game)

    def end_game(self) -> None:
        results = bs.GameResults()
        for player in self.players:
            if player.sessionplayer in self.session.customdata.get('tournament_qualified_sessionplayers', []):
                results.set_team_score(player.team, 100)
            else:
                results.set_team_score(player.team, 0)
                
        self.end(results=results)
