
import asyncio
import shutil

from pathlib import Path

from rich.text import Text

from textual import work
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical
from textual.binding import Binding
from textual.widgets import (
    Button,
    Footer,
    Header,
    Input,
    Label,
    OptionList,
    RichLog,
    Static,
)

from opensort.maintenance import human_size
from opensort.ui.sort_screen import SortPlanScreen
from opensort.ui.config_screen import ConfigScreen
from opensort.ui.confirm import ConfirmDialog
from opensort.ui.undo_screen import UndoScreen
from opensort.ui.automation_screen import AutomationScreen
from opensort.paths import default_config_path
from opensort.ui.commands import (
    MENU,
    build_command,
    run_command,
)


ROOT = Path(__file__).resolve().parents[2]


class OpenSortApp(App):

    TITLE = "OpenSort"
    SUB_TITLE = "Filesystem maintenance"

    CSS_PATH = "styles.tcss"

    BINDINGS = [
        Binding("ctrl+q", "quit", "Quit", priority=True),
        ("f2", "sort_inspector", "Sort"),
        ("f3", "config_editor", "Configuration"),
        ("f4", "undo_inspector", "Undo"),
        ("f5", "refresh", "Refresh"),
        ("f6", "automation_manager", "Automation"),
        ("escape", "focus_menu", "Menu"),
    ]

    def __init__(
        self,
        config: Path | None = None,
    ):

        super().__init__()

        if config is None:
            config = default_config_path()

        self.config_path = config.expanduser().absolute()

        self.selected_action = "dashboard"
        self.busy = False

    def action_automation_manager(self):

        if self.busy or len(self.screen_stack) > 1:
            return

        self.push_screen(
            AutomationScreen()
        )

    def compose(self) -> ComposeResult:

        yield Header()

        yield Static(
            "Filesystem information",
            id="metrics",
            markup=False,
        )

        with Horizontal(id="workspace"):

            with Vertical(id="sidebar"):

                yield Label(
                    "NAVIGATION",
                    classes="section-title",
                )

                yield OptionList(
                    *[label for label, _ in MENU],
                    id="menu",
                )

                yield Button(
                    "Sort inspector [F2]",
                    id="open-sort-inspector",
                )

                yield Button(
                    "Configuration [F3]",
                    id="open-config-editor",
                )

                yield Button(
                    "Undo inspector [F4]",
                    id="open-undo-inspector",
                )

                yield Static(
                    "Read-only interface",
                    id="mode",
                )

            with Vertical(id="main-panel"):

                yield Label(
                    "Dashboard",
                    id="panel-title",
                    classes="section-title",
                )

                yield Input(
                    value=str(
                        Path.home() / "Downloads"
                    ),
                    placeholder="Directory or archive path",
                    id="path",
                )

                yield Input(
                    placeholder="Extracted directory",
                    id="extracted",
                )

                yield Button(
                    "Run",
                    id="run",
                    variant="primary",
                )

                yield RichLog(
                    id="results",
                    wrap=True,
                    markup=False,
                    highlight=False,
                    auto_scroll=False,
                    max_lines=20000,
                )

                yield Static(
                    "Ready",
                    id="status",
                    markup=False,
                )

        yield Footer()

    def on_mount(self) -> None:

        self.refresh_metrics()

        self.query_one("#menu", OptionList).focus()

        self.configure_panel()

        self.start_job()

    def refresh_metrics(self) -> None:

        usage = shutil.disk_usage(Path.home())

        utilization = (
            usage.used / usage.total * 100
            if usage.total
            else 0
        )

        message = (
            f"AVAILABLE: {human_size(usage.free)}"
            f"    USED: {human_size(usage.used)}"
            f"    UTILIZATION: {utilization:.1f}%"
        )

        self.query_one(
            "#metrics", Static
        ).update(message)

    def configure_panel(self) -> None:

        title = next(
            label
            for label, action in MENU
            if action == self.selected_action
        )

        self.query_one(
            "#panel-title", Label
        ).update(title)

        path = self.query_one("#path", Input)

        extracted = self.query_one(
            "#extracted", Input
        )

        path.display = self.selected_action in {
            "duplicates",
            "audit",
            "archive",
        }

        extracted.display = (
            self.selected_action == "archive"
        )

        if self.selected_action == "archive":

            path.placeholder = "ZIP archive path"

        else:

            path.placeholder = "Directory to scan"

    def on_option_list_option_selected(
        self,
        event: OptionList.OptionSelected,
    ) -> None:

        if self.busy:
            return

        _, action = MENU[event.option_index]

        if action == "automation":

            self.action_automation_manager()

            return

        self.selected_action = action

        self.configure_panel()

        if action in {
            "duplicates",
            "audit",
            "archive",
        }:

            self.query_one(
                "#status", Static
            ).update(
                "Enter a path, then select Run"
            )

            self.query_one(
                "#path", Input
            ).focus()

        else:

            self.start_job()

    def on_button_pressed(
        self,
        event: Button.Pressed,
    ) -> None:

        match event.button.id:

            case "run":
                self.start_job()

            case "open-sort-inspector":
                self.action_sort_inspector()

            case "open-config-editor":
                self.action_config_editor()

            case "open-undo-inspector":
                self.action_undo_inspector()

    def on_input_submitted(
        self,
        event: Input.Submitted,
    ) -> None:

        if (
            self.selected_action == "archive"
            and event.input.id == "path"
        ):

            self.query_one(
                "#extracted", Input
            ).focus()

        else:

            self.start_job()

    def action_refresh(self):

        if not self.busy and len(self.screen_stack) == 1:

            self.refresh_metrics()
            self.start_job()


    def action_focus_menu(self):

        if len(self.screen_stack) == 1:

            self.query_one(
                "#menu", OptionList
            ).focus()

    def set_busy(self, value: bool) -> None:

        self.busy = value

        for widget_id in (
            "#run",
            "#menu",
            "#path",
            "#extracted",
            "#open-sort-inspector",
            "#open-config-editor",
        ):

            self.query_one(widget_id).disabled = value

    def start_job(self) -> None:

        if self.busy:
            return

        status = self.query_one(
            "#status", Static
        )

        results = self.query_one(
            "#results", RichLog
        )

        try:

            command = build_command(
                self.selected_action,
                config=self.config_path,
                path=self.query_one(
                    "#path", Input
                ).value,
                extracted=self.query_one(
                    "#extracted", Input
                ).value,
            )

        except ValueError as error:

            status.update(str(error))
            return

        self.set_busy(True)

        results.clear()

        status.update("Running...")

        self.execute_job(command)

    @work
    async def execute_job(
        self,
        command: list[str],
    ) -> None:

        results = self.query_one(
            "#results", RichLog
        )

        status = self.query_one(
            "#status", Static
        )

        try:

            result = await run_command(command)

            for line in result.output.splitlines():

                results.write(Text(line))

            results.scroll_home(animate=False)

            if result.returncode == 0:

                status.update("Completed successfully")

            else:

                status.update(
                    f"Completed with exit code "
                    f"{result.returncode}"
                )

        except asyncio.TimeoutError:

            status.update("Operation timed out")

        except asyncio.CancelledError:

            raise

        except Exception as error:

            results.write(
                Text(f"Error: {error}")
            )

            status.update("Operation failed")

        finally:

            self.set_busy(False)

            self.query_one(
                "#menu", OptionList
            ).focus()


    def action_sort_inspector(self):

        if self.busy or len(self.screen_stack) > 1:
            return

        self.push_screen(
            SortPlanScreen(self.config_path)
        )


    def action_config_editor(self):

        if self.busy or len(self.screen_stack) > 1:
            return

        self.push_screen(
            ConfigScreen(self.config_path)
        )


    def action_undo_inspector(self):

        if self.busy or len(self.screen_stack) > 1:
            return

        self.push_screen(
            UndoScreen()
        )


    def action_quit(self):

        screen = self.screen

        # Avoid interrupting movement workers.
        if self.busy or getattr(screen, "busy", False):

            self.notify(
                "An operation is still running.",
                severity="warning",
            )

            return

        if isinstance(screen, ConfirmDialog):
            return

        if isinstance(screen, ConfigScreen):

            screen.request_discard(self.exit)
            return

        self.exit()


def main():

    OpenSortApp().run()


if __name__ == "__main__":
    main()
