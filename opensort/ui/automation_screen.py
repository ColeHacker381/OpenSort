
from rich.text import Text

from textual import work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.screen import Screen
from textual.widgets import (
    Button,
    Footer,
    Header,
    Input,
    Label,
    RichLog,
    Static,
)

from opensort.automation import (
    AutomationController,
    validate_interval,
)

from opensort.ui.confirm import ConfirmDialog


CONFIRMATIONS = {

    "pause": (
        "Pause automation?",
        "Stop future automatic sorting cycles.\n\n"
        "Any currently running sorting operation "
        "will be allowed to finish.",
    ),

    "resume": (
        "Resume automation?",
        "Start the OpenSort timer using its "
        "currently installed configuration.",
    ),

    "enable": (
        "Enable automatic sorting?",
        "Start the timer now and enable it "
        "for future user sessions.",
    ),

    "disable": (
        "Disable automatic sorting?",
        "Stop the timer and disable it "
        "for future user sessions.\n\n"
        "An active sorting operation will not be stopped.",
    ),

    "run-now": (
        "Request sorting cycle?",
        "Run the installed OpenSort service now.\n\n"
        "The service may move eligible files using its "
        "installed configuration, independently of "
        "the TUI's currently selected configuration.",
    ),
}


class AutomationScreen(Screen):

    BINDINGS = [
        ("escape", "back", "Back"),
        ("f5", "refresh_automation", "Refresh"),
    ]

    DEFAULT_CSS = """
    AutomationScreen {
        background: #1a1b26;
        color: #c0caf5;
    }

    #auto-layout {
        height: 1fr;
        padding: 1 2;
    }

    #auto-heading {
        height: 2;
        color: #7aa2f7;
        text-style: bold;
    }

    #auto-help {
        height: 2;
        color: #a9b1d6;
    }

    .auto-controls {
        height: 3;
        margin-bottom: 1;
    }

    .auto-controls Button {
        margin: 0 1 0 0;
        min-width: 12;
    }

    #auto-interval {
        width: 24;
        margin-right: 1;
    }

    #auto-results {
        height: 1fr;
        background: #16161e;
        border: round #414868;
        padding: 0 1;
    }

    #auto-status {
        height: 3;
        color: #9ece6a;
        overflow-y: auto;
    }
    """

    def __init__(
        self,
        controller: AutomationController | None = None,
    ):

        super().__init__()

        self.controller = (
            controller
            if controller is not None
            else AutomationController()
        )

        self.busy = False

    def compose(self) -> ComposeResult:

        yield Header()

        with Vertical(id="auto-layout"):

            yield Label(
                "AUTOMATION MANAGEMENT",
                id="auto-heading",
            )

            yield Static(
                "Manage the installed OpenSort "
                "systemd user service and timer.",
                id="auto-help",
                markup=False,
            )

            with Horizontal(classes="auto-controls"):

                yield Button(
                    "Pause",
                    id="auto-pause",
                )

                yield Button(
                    "Resume",
                    id="auto-resume",
                    variant="success",
                )

                yield Button(
                    "Run now",
                    id="auto-run-now",
                    variant="primary",
                )

            with Horizontal(classes="auto-controls"):

                yield Button(
                    "Enable at login",
                    id="auto-enable",
                )

                yield Button(
                    "Disable at login",
                    id="auto-disable",
                    variant="warning",
                )

            with Horizontal(classes="auto-controls"):

                yield Input(
                    placeholder="Minutes (1-1440)",
                    type="integer",
                    id="auto-interval",
                )

                yield Button(
                    "Set interval",
                    id="auto-set-interval",
                )

            with Horizontal(classes="auto-controls"):

                yield Button(
                    "Refresh",
                    id="auto-refresh",
                )

                yield Button(
                    "Service logs",
                    id="auto-logs",
                )

                yield Button(
                    "Back",
                    id="auto-back",
                )

            yield RichLog(
                id="auto-results",
                wrap=True,
                markup=False,
                highlight=False,
                auto_scroll=False,
                max_lines=2000,
            )

            yield Static(
                "Ready",
                id="auto-status",
                markup=False,
            )

        yield Footer()

    def on_mount(self):

        self.action_refresh_automation()

    def status(self, message: str):

        self.query_one(
            "#auto-status",
            Static,
        ).update(message)

    def set_busy(self, value: bool):

        self.busy = value

        for button in self.query(Button):

            button.disabled = value

        self.query_one(
            "#auto-interval",
            Input,
        ).disabled = value

    def show_output(self, output: str):

        results = self.query_one(
            "#auto-results",
            RichLog,
        )

        results.clear()

        for line in output.splitlines():

            results.write(Text(line))

        results.scroll_home(animate=False)

    def action_back(self):

        if not self.busy:

            self.app.pop_screen()

    def action_refresh_automation(self):

        self.launch("status")

    def launch(
        self,
        action: str,
        minutes: int | None = None,
    ):

        if self.busy:
            return

        self.set_busy(True)

        self.status("Communicating with systemd...")

        self.execute(action, minutes)

    @work
    async def execute(
        self,
        action: str,
        minutes: int | None,
    ):

        try:

            if action == "status":

                output = await self.controller.status()

                self.show_output(output)

                self.status("Status refreshed.")

            elif action == "logs":

                output = await self.controller.logs()

                self.show_output(
                    output or "No service logs found."
                )

                self.status("Showing recent service logs.")

            else:

                if action == "interval":

                    message = (
                        await self.controller.change_interval(
                            minutes
                        )
                    )

                else:

                    message = (
                        await self.controller.perform(action)
                    )

                # The action may have succeeded even if
                # the subsequent status refresh fails.
                try:

                    output = await self.controller.status()

                    self.show_output(output)

                    self.status(message)

                except Exception as error:

                    self.status(
                        f"{message}\n"
                        f"Status refresh failed: {error}"
                    )

        except Exception as error:

            self.show_output(str(error))

            self.status(
                "Operation failed. Inspect the error "
                "and refresh status."
            )

        finally:

            self.set_busy(False)

    def request_action(self, action: str):

        if self.busy:
            return

        title, message = CONFIRMATIONS[action]

        def confirmed(approved: bool):

            if approved:

                self.launch(action)

            else:

                self.status("Action cancelled.")

        self.app.push_screen(
            ConfirmDialog(
                title,
                message,
                confirm_label="Confirm",
            ),
            callback=confirmed,
        )

    def request_interval(self):

        if self.busy:
            return

        value = self.query_one(
            "#auto-interval",
            Input,
        ).value

        try:

            minutes = validate_interval(
                int(value.strip())
            )

        except (TypeError, ValueError) as error:

            self.status(f"Invalid interval: {error}")

            return

        message = (
            f"Set the sorting interval to "
            f"{minutes} minute(s)?\n\n"
            "An active timer will be restarted. "
            "A paused timer will remain paused.\n\n"
            "The running sorting service will not "
            "be terminated."
        )

        def confirmed(approved: bool):

            if approved:

                self.launch(
                    "interval",
                    minutes,
                )

            else:

                self.status("Interval change cancelled.")

        self.app.push_screen(
            ConfirmDialog(
                "Change sorting interval",
                message,
                confirm_label="Set interval",
            ),
            callback=confirmed,
        )

    def on_input_submitted(
        self,
        event: Input.Submitted,
    ):

        if event.input.id == "auto-interval":

            event.stop()

            self.request_interval()

    def on_button_pressed(
        self,
        event: Button.Pressed,
    ):

        event.stop()

        if self.busy:
            return

        match event.button.id:

            case "auto-pause":
                self.request_action("pause")

            case "auto-resume":
                self.request_action("resume")

            case "auto-enable":
                self.request_action("enable")

            case "auto-disable":
                self.request_action("disable")

            case "auto-run-now":
                self.request_action("run-now")

            case "auto-set-interval":
                self.request_interval()

            case "auto-refresh":
                self.action_refresh_automation()

            case "auto-logs":
                self.launch("logs")

            case "auto-back":
                self.action_back()
