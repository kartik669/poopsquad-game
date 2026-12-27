# Released under the MIT License. See LICENSE for details.
#
"""Custom mega project session for dynamic elimination tournament."""

from typing import TYPE_CHECKING, override

import bascenev1 as bs
import babase
from bascenev1lib.game.survival import SurvivalGame

if TYPE_CHECKING:
    from typing import Any, Sequence

class MegaProjectSession(bs.FreeForAllSession):
    """A custom session for our mega project."""
    
    # We will use Rampage for all rounds
    use_teams = False
    use_team_colors = False
    
    def __init__(self) -> None:
        super().__init__()
        
        # Persistent Tournament State
        # If the state doesn't exist yet, we initialize it
        self.tournament_state = {
            'started': False,
            'starting_players': 0,
            'current_round': 1,
            'total_rounds': 0,
            'progression_targets': [],
            'eliminated_account_ids': [],
        }

    @override
    def get_max_players(self) -> int:
        return 12

    @override
    def on_player_join(self, player: bs.SessionPlayer) -> None:
        super().on_player_join(player)

    @override
    def on_activity_end(self, activity: bs.Activity, results: 'Any') -> None:
        from bascenev1._activitytypes import JoinActivity
        
        # When players ready up and the lobby ends, we intercept it here!
        if isinstance(activity, JoinActivity):
            if not self.tournament_state['started']:
                self.start_tournament()
            else:
                self._start_round()
        else:
            # For our actual game rounds, we send it to our custom score screen
            self._switch_to_score_screen(results)

    def calculate_tournament(self, starting_count: int) -> list[int]:
        """Returns a list of target survivors for each round."""
        if starting_count <= 2:
            return [1]
            
        progression = []
        current = starting_count
        
        while current > 2:
            if current == 12: target = 8
            elif current == 11: target = 7
            elif current == 10: target = 7
            elif current == 9: target = 6
            elif current == 8: target = 5
            elif current == 7: target = 5
            elif current == 6: target = 4
            elif current == 5: target = 3
            elif current == 4: target = 2
            elif current == 3: target = 2
            else:
                target = max(2, int(current * 0.65))
                
            progression.append(target)
            current = target
            
        if not progression or progression[-1] != 1:
            progression.append(1)
            
        return progression

    @property
    def min_players(self) -> int:
        return 2

    @min_players.setter
    def min_players(self, val: int) -> None:
        pass

    def start_tournament(self) -> None:
        """Triggered to begin the first round."""
        total_participants = len(self.sessionplayers)
        if self.tournament_state['started'] or total_participants < 2:
            return
            
        self.tournament_state['started'] = True
        self.tournament_state['starting_players'] = total_participants
        self.tournament_state['progression_targets'] = self.calculate_tournament(total_participants)
        self.tournament_state['total_rounds'] = len(self.tournament_state['progression_targets'])
        self.tournament_state['current_round'] = 1
        self.tournament_state['eliminated_account_ids'] = []
        
        self._start_round()

    def _start_round(self) -> None:
        idx = self.tournament_state['current_round'] - 1
        target = self.tournament_state['progression_targets'][idx]
        
        # Cycle through different maps to keep every round fresh!
        maps = ['Rampage', 'Courtyard', 'Step Right Up', 'Doom Shroom', 'Tip Top', 'Monkey Face', 'Zigzag']
        current_map = maps[idx % len(maps)]

        self.setactivity(
            bs.newactivity(
                SurvivalGame,
                {
                    'map': current_map,
                    'Lives Per Player': 1,
                    'Epic Mode': False,
                    'Time Limit': 0,
                    'Respawn Times': 1.0,
                    'qualification_target': target,
                    'eliminated_list': self.tournament_state['eliminated_account_ids'],
                    'current_round': self.tournament_state['current_round'],
                    'total_rounds': self.tournament_state['total_rounds']
                }
            )
        )

    @override
    def _switch_to_score_screen(self, results: bs.GameResults) -> None:
        # Instead of normal score screen, handle our tournament logic
        
        idx = self.tournament_state['current_round'] - 1
        target = self.tournament_state['progression_targets'][idx]
        
        # Read who died from results and add them to eliminated
        # SurvivalGame will pass the eliminated ones back via custom logic, or we just rely on SurvivalGame sending the list.
        # Actually, it's easier if SurvivalGame just updates the eliminated list directly, or passes it via `results`
        
        if target == 1:
            # CHAMPION SCREEN
            winner = results.winnergroups[0].teams[0].players[0].getname() if results.winnergroups else "UNKNOWN"
            # Huge, yellow 3D text for the champion
            bs.broadcastmessage(f"🏆 CHAMPION 🏆\n\n{winner}", color=(1, 0.8, 0.1))
            
            # Restart after 6 seconds
            bs.timer(6.0, self._reboot)
        else:
            # NEXT ROUND
            bs.broadcastmessage(f"ROUND {self.tournament_state['current_round']} COMPLETE!", color=(0.2, 1, 0.2))
            self.tournament_state['current_round'] += 1
            bs.timer(4.0, self._start_round)

    def _reboot(self) -> None:
        babase.pushcall(lambda: bs.new_host_session(MegaProjectSession))
