# Released under the MIT License. See LICENSE for details.
#
"""Functionality related to the join screen for multi-team sessions."""

from typing import override

import _bascenev1
import babase
import bascenev1 as bs
from bascenev1 import _commonassets, classicassets, builtinassets
from bascenev1._lobby import ChangeMessage
import bauiv1 as bui

from bascenev1lib.actor.text import Text


class MultiTeamJoinActivity(bs.JoinActivity):
    """Join screen for teams sessions."""

    def __init__(self, settings: dict):
        super().__init__(settings)
        self._next_up_text: Text | None = None
        self._root_ui: bui.Widget | None = None
        self._join_device_btn: bui.Widget | None = None

    def __del__(self) -> None:
        super().__del__()
        if self._root_ui is not None:
            try:
                self._root_ui.delete()
            except Exception:
                pass
            self._root_ui = None

    @override
    def on_transition_in(self) -> None:
        from bascenev1lib.actor.controlsguide import ControlsGuide

        super().on_transition_in()
        ControlsGuide(delay=1.0).autoretain()

        session = self.session
        assert isinstance(session, bs.MultiTeamSession)

        # Show info about the next up game.
        self._next_up_text = Text(
            _commonassets.strings.compose.spaced_pair(
                first=classicassets.strings.multi_team.up_first,
                second=session.get_next_game_description(langstr=True),
            ),
            h_attach=Text.HAttach.CENTER,
            scale=0.7,
            v_attach=Text.VAttach.TOP,
            h_align=Text.HAlign.CENTER,
            position=(0, -70),
            flash=False,
            color=(0.5, 0.5, 0.5, 1.0),
            transition=Text.Transition.FADE_IN,
            transition_delay=5.0,
        )

        # In teams mode, show our two team names.
        # FIXME: Lobby should handle this.
        if isinstance(bs.getsession(), bs.DualTeamSession):
            team_names = [team.name for team in bs.getsession().sessionteams]
            team_colors = [
                tuple(team.color) + (0.5,)
                for team in bs.getsession().sessionteams
            ]
            if len(team_names) == 2:
                for i in range(2):
                    Text(
                        team_names[i],
                        scale=0.7,
                        h_attach=Text.HAttach.CENTER,
                        v_attach=Text.VAttach.TOP,
                        h_align=Text.HAlign.CENTER,
                        position=(-200 + 350 * i, -100),
                        color=team_colors[i],
                        transition=Text.Transition.FADE_IN,
                    ).autoretain()

        Text(
            classicassets.strings.multi_team.must_invite_friends(
                gather=classicassets.strings.gather.title
            ),
            h_attach=Text.HAttach.CENTER,
            scale=0.8,
            host_only=True,
            v_attach=Text.VAttach.CENTER,
            h_align=Text.HAlign.CENTER,
            position=(0, 0),
            flash=False,
            color=(0, 1, 0, 1.0),
            transition=Text.Transition.FADE_IN,
            transition_delay=2.0,
            transition_out_delay=7.0,
        ).autoretain()

        with babase.ContextRef.empty():
            uiscale = bui.app.ui_v1.uiscale
            # Mark allows_game_input=True so local keyboard/controller/touch
            # join inputs pass straight through instead of being swallowed by UI.
            try:
                self._root_ui = rootc = bui.containerwidget(
                    size=(0, 0),
                    background=False,
                    transition='in_right',
                    claims_left_right=False,
                    claims_up_down=False,
                    selection_loops_to_parent=True,
                    allows_game_input=True,
                )
            except TypeError:
                self._root_ui = rootc = bui.containerwidget(
                    size=(0, 0),
                    background=False,
                    transition='in_right',
                    claims_left_right=False,
                    claims_up_down=False,
                    selection_loops_to_parent=True,
                )

            v_pos = -265.0 if uiscale is not bui.UIScale.SMALL else -205.0

            # Clickable join helper so mouse-only users can join & ready up from this device.
            self._join_device_btn = bui.buttonwidget(
                parent=rootc,
                position=(-100, v_pos - 2),
                size=(200, 44),
                label='Join / Ready',
                text_scale=1.0,
                button_type='square',
                color=(0.18, 0.68, 0.25),
                textcolor=(1.0, 1.0, 1.0),
                selectable=False,
                on_activate_call=self._join_or_ready_this_device,
            )

    def _join_or_ready_this_device(self) -> None:
        """Join a local player if none have joined yet, or mark unready local players ready."""
        session = self.session
        with session.context:
            local_choosers = [
                ch
                for ch in list(session.lobby.choosers)
                if ch.sessionplayer and ch.sessionplayer.inputdevice.client_id == -1
            ]
            # First mark any unready local chooser ready so click-to-start works cleanly.
            for chooser in local_choosers:
                if not chooser.ready:
                    chooser.handlemessage(ChangeMessage('ready', 1))
                    return

            # If no local chooser is waiting, join local Keyboard #1, any gamepad, or Keyboard #2.
            candidates: list[bs.InputDevice] = []
            kb1 = _bascenev1.getinputdevice('Keyboard', '#1', doraise=False)
            if kb1 is not None:
                candidates.append(kb1)
            try:
                candidates.extend(_bascenev1.get_configurable_game_controllers())
            except Exception:
                pass
            kb2 = _bascenev1.getinputdevice('Keyboard', '#2', doraise=False)
            if kb2 is not None:
                candidates.append(kb2)

            for dev in candidates:
                if not dev.is_attached_to_player():
                    req = getattr(dev, 'request_player', None)
                    if req is not None and req():
                        try:
                            builtinassets.audio.click01.get().play()
                        except Exception:
                            pass
                        return

    @override
    def on_transition_out(self) -> None:
        super().on_transition_out()
        if self._root_ui is not None:
            with babase.ContextRef.empty():
                self._root_ui.delete()
            self._root_ui = None

