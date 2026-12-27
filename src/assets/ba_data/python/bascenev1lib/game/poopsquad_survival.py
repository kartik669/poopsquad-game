# Released under the MIT License. See LICENSE for details.
"""PoopSquad Survival GameActivity registered with Ballistica's ba_meta system."""

# ba_meta require api 9

from bascenev1lib.poopsquad.game import (
    PoopPlayer,
    PoopSquadSurvivalGame as _BasePoopSquadSurvivalGame,
    PoopTeam,
)


# ba_meta export bascenev1.GameActivity
class PoopSquadSurvivalGame(_BasePoopSquadSurvivalGame):
    """Hidden-aiming octagonal ricochet survival game for 2-12 players."""


__all__ = ['PoopPlayer', 'PoopSquadSurvivalGame', 'PoopTeam']
