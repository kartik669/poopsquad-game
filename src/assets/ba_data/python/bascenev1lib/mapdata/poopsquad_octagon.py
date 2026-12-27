# Released under the MIT License. See LICENSE for details.
#
"""Map definition data for PoopSquad Octagonal Ricochet Arena."""
# pylint: disable=all

import math

points = {}
boxes = {}

# Cover whole 32x32 octagonal arena from elevated third-person camera
boxes['area_of_interest_bounds'] = (0.0, 2.0, 0.0) + (0.0, 0.0, 0.0) + (33.5, 11.0, 33.5)

# Keep bounds generous horizontally; Y_min = 4 - 9 = -5.0 acts as safety outer fallback
boxes['map_bounds'] = (0.0, 4.0, 0.0) + (0.0, 0.0, 0.0) + (46.0, 18.0, 46.0)

# Playable interior edge box for generic bot/powerup helpers
boxes['edge_box'] = (0.0, 0.0, 0.0) + (0.0, 0.0, 0.0) + (28.0, 8.0, 28.0)

# Generate 12 symmetrical equidistant FFA spawns around radius 11.8 on outer ring
for _i in range(12):
    _ang = (_i * 2.0 * math.pi) / 12.0
    _x = 11.8 * math.cos(_ang)
    _z = 11.8 * math.sin(_ang)
    points[f'ffa_spawn{_i + 1}'] = (_x, 0.75, _z) + (0.35, 0.8, 0.35)

points['spawn1'] = (-11.5, 0.75, 0.0) + (0.5, 0.8, 2.5)
points['spawn2'] = (11.5, 0.75, 0.0) + (0.5, 0.8, 2.5)
points['flag1'] = (-12.5, 0.25, 0.0)
points['flag2'] = (12.5, 0.25, 0.0)
points['flag_default'] = (0.0, 0.25, 0.0)
points['tnt1'] = (0.0, 0.5, 0.0)

points['powerup_spawn1'] = (-5.5, 0.8, -5.5)
points['powerup_spawn2'] = (5.5, 0.8, -5.5)
points['powerup_spawn3'] = (5.5, 0.8, 5.5)
points['powerup_spawn4'] = (-5.5, 0.8, 5.5)

points['shadow_lower_bottom'] = (0.0, -4.0, 0.0)
points['shadow_lower_top'] = (0.0, -1.5, 0.0)
points['shadow_upper_bottom'] = (0.0, 1.0, 0.0)
points['shadow_upper_top'] = (0.0, 6.0, 0.0)
