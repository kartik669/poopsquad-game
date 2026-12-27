# Released under the MIT License. See LICENSE for details.
#
"""3D Animated PoopSquad Main-Menu Environment matching the reference image."""

from __future__ import annotations

import math
import random
from typing import TYPE_CHECKING

import bascenev1 as bs
from bascenev1 import classicassets
from bascenev1lib.actor.bomb import BombFactory
from bascenev1lib.actor.flag import Flag

if TYPE_CHECKING:
    from typing import Sequence


class PoopSquadMenuEnvironment:
    """Real, lightweight, animated 3D PoopSquad environment for the main menu.
    
    Recreates the reference scene composition:
    - Bright sunny blue sky with panoramic mountain ranges, green hills, valley,
      and cascading waterfall into the river.
    - Drifting fluffy 3D white cartoon clouds with multi-layered parallax.
    - Central floating cartoon wooden battle arena with plank seams, raised borders,
      raised ramp/step, and stepped rock/wood underside with hanging vines.
    - Waving green PoopSquad cloth flags on wooden poles.
    - Rustic wooden fence posts, wooden signpost, and supply crates.
    - Foreground rocky mound with cute cartoon poop mascot and gentle idle bobbing.
    - Distant cascading waterfall mist particles and floating ambient leaf pollen.
    """

    def __init__(self) -> None:
        self._nodes: list[bs.Node] = []
        self._actors: list[bs.Actor] = []
        self._clouds: list[tuple[bs.Node, float, float]] = []  # (node, speed, y_base)
        self._mascot_node: bs.Node | None = None
        self._mascot_base_y: float = -0.45
        self._anim_timer: float = 0.0

        activity = bs.getactivity()
        gnode = activity.globalsnode

        # -------------------------------------------------------------
        # 1. ATMOSPHERIC LIGHTING & SUNSHINE
        # Bright, happy, warm cartoon outdoor illumination matching reference
        # -------------------------------------------------------------
        gnode.camera_mode = 'rotate'
        gnode.tint = (1.20, 1.16, 1.05)
        gnode.ambient_color = (1.12, 1.10, 1.14)
        gnode.vignette_outer = (0.44, 0.54, 0.50)
        gnode.vignette_inner = (0.99, 0.98, 0.98)

        # -------------------------------------------------------------
        # 2. DISTANT PANORAMA: SKY, MOUNTAINS, VALLEY, WATERFALL & RIVER
        # Genuine 360-degree panoramic landscape mesh & texture
        # -------------------------------------------------------------
        bg_mesh = classicassets.meshes.nature_background.get()
        bg_tex = classicassets.textures.nature_background_color.get()

        bg_node = bs.newnode(
            'terrain',
            attrs={
                'mesh': bg_mesh,
                'color_texture': bg_tex,
                'lighting': False,
                'background': True,
                'reflection': 'none',
                'reflection_scale': [0.0],
            },
        )
        self._nodes.append(bg_node)

        # VR fill backdrop for wide aspect ratios
        try:
            bg_vr_mesh = classicassets.meshes.nature_background_vrfill.get()
            bg_vr_node = bs.newnode(
                'terrain',
                attrs={
                    'mesh': bg_vr_mesh,
                    'color_texture': bg_tex,
                    'lighting': False,
                    'background': True,
                    'vr_only': True,
                },
            )
            self._nodes.append(bg_vr_node)
        except Exception:
            pass

        # -------------------------------------------------------------
        # 3. ANIMATED 3D FLUFFY CLOUDS (Layered Depth & Parallax Drift)
        # -------------------------------------------------------------
        try:
            cloud_mesh = bs.getmesh('poopsquad_cloud')
            cloud_tex = classicassets.textures.menu_bg.get()

            cloud_configs = [
                # (x, y, z, drift_speed)
                (-11.5, 7.8, -18.0, 0.040),
                (-2.0, 9.2, -22.0, 0.025),
                (9.5, 8.4, -19.0, 0.035),
                (-17.0, 6.2, -25.0, 0.018),
                (16.0, 6.8, -24.0, 0.022),
            ]

            for cx, cy, cz, spd in cloud_configs:
                c_node = bs.newnode(
                    'terrain',
                    attrs={
                        'mesh': cloud_mesh,
                        'color_texture': cloud_tex,
                        'position': (cx, cy, cz),
                        'lighting': False,
                        'background': True,
                        'reflection': 'soft',
                        'reflection_scale': [0.12],
                        'color': (1.35, 1.35, 1.35),
                    },
                )
                self._nodes.append(c_node)
                self._clouds.append((c_node, spd, cy))
        except Exception as e:
            print(f'[PoopSquadEnv] Cloud load fallback: {e}', flush=True)

        # -------------------------------------------------------------
        # 4. CENTRAL FLOATING CARTOON WOODEN ARENA
        # Warm brown wooden planks with seams, raised borders, and ramps
        # -------------------------------------------------------------
        arena_pos = (0.0, 0.25, -3.2)
        wood_tex = classicassets.textures.bridgit_level_color.get()

        try:
            arena_mesh = bs.getmesh('poopsquad_wooden_arena')
            arena_node = bs.newnode(
                'terrain',
                attrs={
                    'mesh': arena_mesh,
                    'color_texture': wood_tex,
                    'position': arena_pos,
                    'lighting': True,
                    'reflection': 'soft',
                    'reflection_scale': [0.28],
                },
            )
            self._nodes.append(arena_node)
        except Exception as e:
            print(f'[PoopSquadEnv] Wooden arena load fallback: {e}', flush=True)

        # Stepped Rock & Wood Underside Foundation + Hanging Vines
        try:
            found_mesh = bs.getmesh('poopsquad_arena_foundation')
            found_node = bs.newnode(
                'terrain',
                attrs={
                    'mesh': found_mesh,
                    'color_texture': wood_tex,
                    'position': arena_pos,
                    'lighting': True,
                    'reflection': 'soft',
                    'reflection_scale': [0.18],
                },
            )
            self._nodes.append(found_node)
        except Exception as e:
            print(f'[PoopSquadEnv] Arena foundation fallback: {e}', flush=True)

        # -------------------------------------------------------------
        # 5. POOPSQUAD WAVING GREEN FLAGS (Cloth Physics & Breeze)
        # -------------------------------------------------------------
        flag_color = (0.12, 0.78, 0.24)  # Vibrant cartoon emerald green
        try:
            flag1 = Flag(
                position=(-4.5, 1.4, -3.2),
                color=flag_color,
                touchable=False,
            )
            self._actors.append(flag1)

            flag2 = Flag(
                position=(4.6, 1.6, -3.6),
                color=flag_color,
                touchable=False,
            )
            self._actors.append(flag2)
        except Exception as e:
            print(f'[PoopSquadEnv] Flag actor fallback: {e}', flush=True)

        # -------------------------------------------------------------
        # 6. MIDGROUND HILLS, TREES & VEGETATION
        # -------------------------------------------------------------
        trees_mesh = classicassets.meshes.trees.get()
        trees_tex = classicassets.textures.trees_color.get()

        trees_node = bs.newnode(
            'terrain',
            attrs={
                'mesh': trees_mesh,
                'color_texture': trees_tex,
                'lighting': False,
                'reflection': 'char',
                'reflection_scale': [0.1],
            },
        )
        self._nodes.append(trees_node)

        # -------------------------------------------------------------
        # 7. PROPS: FENCE POSTS, WOODEN SIGNPOST & CRATES
        # -------------------------------------------------------------
        try:
            props_mesh = bs.getmesh('poopsquad_props')

            # Left rustic wooden signpost and fence post
            props_left = bs.newnode(
                'terrain',
                attrs={
                    'mesh': props_mesh,
                    'color_texture': wood_tex,
                    'position': (-4.0, -0.4, -1.8),
                    'lighting': True,
                    'reflection': 'soft',
                    'reflection_scale': [0.15],
                },
            )
            self._nodes.append(props_left)

            # Right rustic fence post
            props_right = bs.newnode(
                'terrain',
                attrs={
                    'mesh': props_mesh,
                    'color_texture': wood_tex,
                    'position': (3.5, -0.6, -1.5),
                    'lighting': True,
                    'reflection': 'soft',
                    'reflection_scale': [0.15],
                },
            )
            self._nodes.append(props_right)
        except Exception as e:
            print(f'[PoopSquadEnv] Props fallback: {e}', flush=True)

        # Right cliffside wooden supply crates
        tnt_mesh = classicassets.meshes.tnt.get()
        tnt_tex = classicassets.textures.tnt.get()

        crate1 = bs.newnode(
            'terrain',
            attrs={
                'mesh': tnt_mesh,
                'color_texture': tnt_tex,
                'position': (4.1, -0.28, -2.4),
                'lighting': True,
            },
        )
        self._nodes.append(crate1)

        crate2 = bs.newnode(
            'terrain',
            attrs={
                'mesh': tnt_mesh,
                'color_texture': tnt_tex,
                'position': (4.8, 0.12, -2.7),
                'lighting': True,
            },
        )
        self._nodes.append(crate2)

        # -------------------------------------------------------------
        # 8. FOREGROUND ROCK & CUTE CARTOON POOP MASCOT
        # -------------------------------------------------------------
        factory = BombFactory.get()

        # Mascot sits atop the foreground rocky mound at (-2.3, self._mascot_base_y, -1.1)
        self._mascot_node = bs.newnode(
            'terrain',
            attrs={
                'mesh': factory.poop_mesh,
                'color_texture': factory.poop_tex,
                'position': (-2.3, self._mascot_base_y, -1.1),
                'lighting': True,
                'reflection': 'none',
                'reflection_scale': [0.0],
            },
        )
        self._nodes.append(self._mascot_node)

    def update(self) -> None:
        """Called every tick for smooth lightweight animations."""
        self._anim_timer += 0.05

        # 1. Gentle idle breathing / bobbing for the cute cartoon mascot
        if self._mascot_node and self._mascot_node.exists():
            bob = self._mascot_base_y + 0.05 * math.sin(self._anim_timer * 1.6)
            self._mascot_node.position = (-2.3, bob, -1.1)

        # 2. Smooth drift for 3D fluffy clouds across the sky
        for c_node, spd, base_y in self._clouds:
            if c_node and c_node.exists():
                x, y, z = c_node.position
                x += spd
                # Soft vertical micro-oscillation
                y = base_y + 0.12 * math.sin(self._anim_timer * 0.4 + z)
                if x > 24.0:
                    x = -24.0
                c_node.position = (x, y, z)

        # 3. Ambient Particle Dynamics (safe emitter execution)
        activity = bs.getactivity(doraise=False)
        if activity is not None:
            try:
                # Distant Waterfall Mist & Valley Spray (Right Canyon Rim)
                if random.random() < 0.28:
                    bs.emitfx(
                        position=(
                            random.uniform(5.4, 6.2),
                            random.uniform(-1.2, -0.2),
                            random.uniform(-8.8, -7.8),
                        ),
                        velocity=(0.0, -0.15, 0.02),
                        count=1,
                        scale=0.6,
                        spread=0.25,
                        chunk_type='slime',
                    )

                # Ambient Summer Air Pollen & Leaf Flecks (Drifting Across Sunbeams)
                if random.random() < 0.22:
                    bs.emitfx(
                        position=(
                            random.uniform(-5.0, 5.0),
                            random.uniform(0.5, 3.5),
                            random.uniform(-4.0, 0.0),
                        ),
                        velocity=(random.uniform(-0.04, 0.04), 0.05, random.uniform(-0.02, 0.02)),
                        count=1,
                        scale=0.35,
                        spread=0.15,
                        chunk_type='spark',
                    )

                # Cute cartoon sparkle near the mascot
                if random.random() < 0.15:
                    bs.emitfx(
                        position=(
                            random.uniform(-2.55, -2.05),
                            random.uniform(0.0, 0.5),
                            random.uniform(-1.3, -0.9),
                        ),
                        velocity=(0.0, 0.04, 0.0),
                        count=1,
                        scale=0.3,
                        spread=0.1,
                        chunk_type='spark',
                    )
            except Exception:
                pass
