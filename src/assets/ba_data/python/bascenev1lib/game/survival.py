# Released under the MIT License. See LICENSE for details.
#
"""Survival Game Mode for Mega Project."""

from typing import TYPE_CHECKING, override

import bascenev1 as bs
from bascenev1 import classicassets
from bascenev1lib.actor.spazfactory import SpazFactory
from bascenev1lib.actor.scoreboard import Scoreboard

if TYPE_CHECKING:
    from typing import Any, Sequence

class Player(bs.Player['Team']):
    def __init__(self) -> None:
        self.lives = 0

class Team(bs.Team[Player]):
    def __init__(self) -> None:
        self.survival_seconds: int | None = None

class SurvivalGame(bs.TeamGameActivity[Player, Team]):
    """Game type where players fight until qualification target is reached."""

    name = 'Survival'
    description = 'Survive to qualify.'
    announce_player_deaths = True
    allow_mid_activity_joins = False

    @override
    @classmethod
    def supports_session_type(cls, sessiontype: type[bs.Session]) -> bool:
        return True

    @override
    @classmethod
    def get_supported_maps(cls, sessiontype: type[bs.Session]) -> list[str]:
        assert bs.app.classic is not None
        return bs.app.classic.getmaps('melee')

    def __init__(self, settings: dict):
        super().__init__(settings)
        self._scoreboard = Scoreboard()
        self._dingsound = classicassets.audio.ding_small.get()
        
        # Tournament Variables
        self._qualification_target = int(settings.get('qualification_target', 1))
        self._eliminated_list = settings.get('eliminated_list', [])
        self._current_round = int(settings.get('current_round', 1))
        self._total_rounds = int(settings.get('total_rounds', 1))
        self._lives_per_player = int(settings.get('Lives Per Player', 1))
        self._time_limit = float(settings.get('Time Limit', 0))

        # HUD Node - Updated for bigger, bolder aesthetic
        self._hud_text = bs.newnode('text', attrs={
            'v_attach': 'top',
            'h_attach': 'center',
            'h_align': 'center',
            'color': (1, 0.8, 0.1),
            'shadow': 2.0,
            'flatness': 0.0,
            'scale': 2.0,
            'position': (0, -60),
            'text': f"ROUND {self._current_round}   |   TARGET: {self._qualification_target}"
        })

    @override
    def on_player_join(self, player: Player) -> None:
        # Check if they were eliminated in a previous round!
        player_name = str(player.getname())
        session_player = player.sessionplayer
        
        is_eliminated = False
        if session_player in self._eliminated_list:
            is_eliminated = True
        elif player_name in [str(x) for x in self._eliminated_list]:
            is_eliminated = True
        else:
            # Check by raw string match for safety
            full_name = str(player.getname(full=True)) if hasattr(player, 'getname') else player_name
            for item in self._eliminated_list:
                item_str = str(item)
                if item_str == player_name or item_str == full_name or item_str in full_name:
                    is_eliminated = True
                    break

        if is_eliminated:
            player.lives = 0
            bs.broadcastmessage(f"{player.getname()} is eliminated.", color=(0.5, 0.5, 0.5))
        else:
            player.lives = self._lives_per_player
            self.spawn_player(player)
            
        self._update_scoreboard()

    @override
    def on_begin(self) -> None:
        super().on_begin()
        self.setup_standard_time_limit(self._time_limit)
        self.setup_standard_powerup_drops()
        self._update_scoreboard()
        self._check_end_game() # Just in case we already hit the target

    def _get_alive_players(self) -> list[Player]:
        return [p for p in self.players if p.lives > 0]

    @override
    def handlemessage(self, msg: Any) -> Any:
        if isinstance(msg, bs.PlayerDiedMessage):
            super().handlemessage(msg)
            player = msg.getplayer(Player)
            
            # Decrement lives
            if player.lives > 0:
                player.lives -= 1
                
            if player.lives <= 0:
                # Add to eliminated list immediately so session knows
                p_name = str(player.getname())
                p_full_name = str(player.getname(full=True)) if hasattr(player, 'getname') else p_name
                
                if player.sessionplayer not in self._eliminated_list:
                    self._eliminated_list.append(player.sessionplayer)
                if p_name not in self._eliminated_list:
                    self._eliminated_list.append(p_name)
                if p_full_name not in self._eliminated_list:
                    self._eliminated_list.append(p_full_name)
                
                alive_count = len(self._get_alive_players())
                bs.broadcastmessage(f"{player.getname()} ELIMINATED! {alive_count} REMAIN.", color=(1, 0, 0))
                self._check_end_game()
        else:
            return super().handlemessage(msg)
        return None

    def _check_end_game(self) -> None:
        if not self.has_begun():
            return
            
        alive = len(self._get_alive_players())
        if alive <= self._qualification_target:
            self.end_game()

    def _update_scoreboard(self) -> None:
        # We don't really need a traditional scoreboard, but we can show alive count
        alive = len(self._get_alive_players())
        self._hud_text.text = f"ROUND {self._current_round}   |   ALIVE: {alive} / TARGET: {self._qualification_target}"

    @override
    def end_game(self) -> None:
        results = bs.GameResults()
        
        # All players still alive are the "winners" of this round
        for team in self.teams:
            if any(p.lives > 0 for p in team.players):
                results.set_team_score(team, 1)
            else:
                results.set_team_score(team, 0)
                
        self.end(results=results)
