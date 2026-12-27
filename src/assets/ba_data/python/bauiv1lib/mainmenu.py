# Released under the MIT License. See LICENSE for details.
#
"""Implements the main menu window."""

from typing import TYPE_CHECKING, override
import logging

import bauiv1 as bui
from bauiv1 import classicassets
from bauiv1 import builtinassets
import bascenev1 as bs

if TYPE_CHECKING:
    from typing import Any, Callable


class MainMenuWindow(bui.MainWindow):
    """The main menu window."""

    def __init__(
        self,
        transition: str | None = 'in_right',
        origin_widget: bui.Widget | None = None,
    ):
        ui = bui.app.ui_v1

        # Preload some modules we use in a background thread so we won't
        # have a visual hitch when the user taps them.
        bui.app.threadpool.submit_no_wait(self._preload_modules)

        bui.set_analytics_screen('Main Menu')
        self._show_remote_app_info_on_first_launch()

        uiscale = ui.uiscale

        # Make a vanilla container; we'll modify it to our needs in
        # refresh.
        super().__init__(
            root_widget=bui.containerwidget(
                toolbar_visibility=('menu_in_game'),
            ),
            transition=transition,
            origin_widget=origin_widget,
            # We're affected by screen size only at small ui-scale.
            refresh_on_screen_size_changes=uiscale is bui.UIScale.SMALL,
        )

        self._tdelay = 0.0
        self._t_delay_inc = 0.02
        self._t_delay_play = 1.7
        self._use_autoselect = True
        self._button_width = 200.0
        self._button_height = 45.0
        self._width = 100.0
        self._height = 100.0
        self._demo_menu_button: bui.Widget | None = None
        self._gather_button: bui.Widget | None = None
        self._play_button: bui.Widget | None = None
        self._settings_button: bui.Widget | None = None
        self._watch_button: bui.Widget | None = None
        self._how_to_play_button: bui.Widget | None = None
        self._credits_button: bui.Widget | None = None

        self._refresh()

    @override
    def get_main_window_state(self) -> bui.MainWindowState:
        # Support recreating our window for back/refresh purposes.
        cls = type(self)

        return bui.BasicMainWindowState(
            create_call=lambda transition, origin_widget: cls(
                transition=transition,
                origin_widget=origin_widget,
            ),
        )

    @override
    def main_window_should_preserve_selection(self) -> bool:
        return True

    @staticmethod
    def _preload_modules() -> None:
        """Preload modules we use; avoids hitches (called in bg thread)."""
        # pylint: disable=cyclic-import
        import bauiv1lib.getremote as _unused
        import bauiv1lib.confirm as _unused2
        import bauiv1lib.settings.allsettings as _unused8
        import bauiv1lib.gather as _unused9
        import bauiv1lib.play as _unused11

    def _show_remote_app_info_on_first_launch(self) -> None:
        app = bui.app
        assert app.classic is not None

        # The first time the non-in-game menu pops up, we might wanna
        # show a 'get-remote-app' dialog in front of it.
        if app.classic.first_main_menu:
            app.classic.first_main_menu = False
            try:
                force_test = False
                bs.get_local_active_input_devices_count()
                show = (
                    (app.env.tv or app.classic.platform == 'mac')
                    and bui.app.config.get('launchCount', 0) <= 1
                ) or force_test
                if show:

                    def _check_show_bs_remote_window() -> None:
                        try:
                            from bauiv1lib.getremote import GetBSRemoteWindow

                            builtinassets.audio.swish.get().play()
                            GetBSRemoteWindow()
                        except Exception:
                            logging.exception(
                                'Error showing get-remote window.'
                            )

                    bui.apptimer(2.5, _check_show_bs_remote_window)
            except Exception:
                logging.exception('Error showing get-remote-app info.')

    def get_play_button(self) -> bui.Widget | None:
        """Return the play button."""
        return self._play_button

    def _refresh(self) -> None:
        # pylint: disable=too-many-statements
        # pylint: disable=too-many-locals

        classic = bui.app.classic
        assert classic is not None

        # Clear everything that was there.
        children = self._root_widget.get_children()
        for child in children:
            child.delete()

        self._tdelay = 0.0
        self._t_delay_inc = 0.0
        self._t_delay_play = 0.0

        self._r = 'mainMenu'

        app = bui.app
        assert app.classic is not None
        uiscale = app.ui_v1.uiscale

        self._have_quit_button = app.classic.platform in (
            'windows',
            'mac',
            'linux',
        )

        if not classic.did_menu_intro:
            self._tdelay = 1.4
            self._t_delay_inc = 0.04
            classic.did_menu_intro = True

        self._width = 400.0
        self._height = 320.0

        b_width = 220.0
        b_height = 48.0
        b_scale = 1.0
        v_spacing = 14.0

        if uiscale is bui.UIScale.SMALL:
            screensize = bui.get_virtual_screen_size()
            safesize = bui.get_virtual_safe_area_size()
            root_widget_scale = min(1.5, 1.25 * screensize[0] / safesize[0])
            start_v = 40.0
        elif uiscale is bui.UIScale.MEDIUM:
            root_widget_scale = 1.2
            start_v = -10.0
        else:
            root_widget_scale = 1.0
            start_v = -60.0

        bui.containerwidget(
            edit=self._root_widget,
            size=(self._width, self._height),
            background=False,
            scale=root_widget_scale,
        )

        center_h = self._width * 0.5 - b_width * 0.5

        # -------------------------------------------------------------
        # VERTICAL STACKED BUTTON LAYOUT (PLAY -> GATHER -> SETTINGS -> EXIT)
        # All button text is PURE WHITE (1.0, 1.0, 1.0)
        # -------------------------------------------------------------
        v = start_v

        # 1. PLAY Button
        td_play = self._tdelay + 0.0 * self._t_delay_inc
        self._play_button = play_button = bui.buttonwidget(
            parent=self._root_widget,
            id=f'{self.main_window_id_prefix}|play',
            position=(center_h, v),
            size=(b_width, b_height),
            autoselect=self._use_autoselect,
            scale=b_scale,
            text_res_scale=2.0,
            color=(0.18, 0.65, 0.22),
            textcolor=(1.0, 1.0, 1.0),
            label=classicassets.strings.ui.play,
            transition_delay=td_play,
            on_activate_call=self._play_press,
        )

        # 2. GATHER Button
        v -= (b_height + v_spacing)
        td_gather = self._tdelay + 0.05 * self._t_delay_inc
        self._gather_button = gather_button = bui.buttonwidget(
            parent=self._root_widget,
            id=f'{self.main_window_id_prefix}|gather',
            position=(center_h, v),
            size=(b_width, b_height),
            autoselect=self._use_autoselect,
            scale=b_scale,
            color=(0.18, 0.48, 0.78),
            textcolor=(1.0, 1.0, 1.0),
            label=classicassets.strings.gather.title,
            transition_delay=td_gather,
            on_activate_call=self._gather_press,
        )

        # 3. SETTINGS Button
        v -= (b_height + v_spacing)
        td_settings = self._tdelay + 0.10 * self._t_delay_inc
        self._settings_button = settings_button = bui.buttonwidget(
            parent=self._root_widget,
            id=f'{self.main_window_id_prefix}|settings',
            position=(center_h, v),
            size=(b_width, b_height),
            autoselect=self._use_autoselect,
            scale=b_scale,
            color=(0.78, 0.50, 0.15),
            textcolor=(1.0, 1.0, 1.0),
            label=classicassets.strings.settings.title,
            transition_delay=td_settings,
            on_activate_call=self._settings_press,
        )

        # 4. EXIT / QUIT Button
        self._quit_button: bui.Widget | None
        if self._have_quit_button:
            v -= (b_height + v_spacing)
            td_quit = self._tdelay + 0.15 * self._t_delay_inc
            self._quit_button = quit_button = bui.buttonwidget(
                parent=self._root_widget,
                id=f'{self.main_window_id_prefix}|quit',
                position=(center_h, v),
                size=(b_width, b_height),
                autoselect=self._use_autoselect,
                scale=b_scale,
                color=(0.78, 0.22, 0.20),
                textcolor=(1.0, 1.0, 1.0),
                label=(
                    classicassets.strings.main_menu.quit
                    if 'Mac' in app.classic.legacy_user_agent_string
                    else classicassets.strings.main_menu.exit_game
                ),
                transition_delay=td_quit,
                on_activate_call=self._quit,
            )
        else:
            self._quit_button = None

            if app.classic.platform == 'android':
                def _do_quit() -> None:
                    bui.quit(confirm=True, quit_type=bui.QuitType.BACK)

                bui.containerwidget(
                    edit=self._root_widget, on_cancel_call=_do_quit
                )

        bui.containerwidget(
            edit=self._root_widget,
            start_button=play_button,
            selected_child=play_button,
            cancel_button=self._quit_button if self._quit_button else play_button,
        )

    def _quit(self) -> None:
        # pylint: disable=cyclic-import
        from bauiv1lib.confirm import QuitWindow

        # no-op if we're not currently in control.
        if not self.main_window_has_control():
            return

        QuitWindow(origin_widget=self._quit_button)

    def _gather_press(self) -> None:
        # pylint: disable=cyclic-import
        from bauiv1lib.gather import GatherWindow

        self.main_window_replace(
            lambda: GatherWindow(origin_widget=self._gather_button)
        )

    def _settings_press(self) -> None:
        # pylint: disable=cyclic-import
        from bauiv1lib.settings.allsettings import AllSettingsWindow

        self.main_window_replace(
            lambda: AllSettingsWindow(origin_widget=self._settings_button)
        )

    def _play_press(self) -> None:
        # pylint: disable=cyclic-import
        from bauiv1lib.play import PlayWindow

        self.main_window_replace(
            lambda: PlayWindow(origin_widget=self._play_button)
        )
