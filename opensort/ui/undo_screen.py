
import asyncio

from rich.text import Text

from textual import work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.screen import Screen
from textual.widgets import (
    Button,
    Footer,
    Header,
    Label,
    RichLog,
    Static,
)

from opensort.maintenance import human_size

from opensort.undo import (
    build_undo_plan,
    execute_undo,
)

from opensort.ui.confirm import ConfirmDialog


class UndoScreen(Screen):

    BINDINGS = [
        ("escape", "back", "Back"),
        ("f5", "refresh_undo", "Refresh"),
    ]

    DEFAULT_CSS = """
    UndoScreen {
        background: #1a1b26;
        color: #c0caf5;
    }

    #undo-layout {
        height: 1fr;
        padding: 1 2;
    }

    #undo-summary {
        height: 4;
        color: #9ece6a;
    }

    #undo-results {
        height: 1fr;
        border: round #414868;
        background: #16161e;
        padding: 0 1;
    }

    #undo-controls {
        height: 4;
    }

    #undo-controls Button {
        margin-right: 1;
    }

    #undo-status {
        height: 3;
        color: #7aa2f7;
    }
    """

    def __init__(self):

        super().__init__()

        self.session = None
        self.operations = ()
        self.busy = False

    def compose(self) -> ComposeResult:

        yield Header()

        with Vertical(id="undo-layout"):

            yield Label(
                "UNDO INSPECTOR",
                classes="section-title",
            )

            yield Static(
                "Loading...",
                id="undo-summary",
                markup=False,
            )

            yield RichLog(
                id="undo-results",
                markup=False,
                highlight=False,
                wrap=True,
                auto_scroll=False,
            )

            with Horizontal(id="undo-controls"):

                yield Button(
                    "Refresh",
                    id="undo-refresh",
                )

                yield Button(
                    "Restore ready files",
                    variant="warning",
                    disabled=True,
                    id="undo-apply",
                )

                yield Button(
                    "Back",
                    id="undo-back",
                )

            yield Static(
                "Ready",
                id="undo-status",
                markup=False,
            )

        yield Footer()

    def on_mount(self):

        self.action_refresh_undo()

    def status(self, message):

        self.query_one(
            "#undo-status", Static
        ).update(message)

    def action_back(self):

        if not self.busy:
            self.app.pop_screen()

    def action_refresh_undo(self):

        if self.busy:
            return

        self.busy = True

        self.query_one(
            "#undo-apply", Button
        ).disabled = True

        self.status("Loading undo plan...")

        self.refresh_undo()

    @work
    async def refresh_undo(self):

        results = self.query_one(
            "#undo-results", RichLog
        )

        results.clear()

        self.session = None
        self.operations = ()

        try:

            session, operations = await asyncio.to_thread(
                build_undo_plan
            )

            self.session = session
            self.operations = tuple(operations)

            ready = [
                operation
                for operation in operations
                if operation.status == "READY"
            ]

            blocked = len(operations) - len(ready)

            size = sum(
                operation.size
                for operation in ready
            )

            self.query_one(
                "#undo-summary", Static
            ).update(
                f"Journal: {session.path.name}\n"
                f"Ready: {len(ready)} | "
                f"Blocked: {blocked} | "
                f"Data: {human_size(size)}"
            )

            for operation in operations:

                color = (
                    "#9ece6a"
                    if operation.status == "READY"
                    else "#e0af68"
                )

                results.write(
                    Text(
                        f"[{operation.status}] "
                        f"{operation.current}",
                        style=color,
                    )
                )

                results.write(
                    Text(f"    -> {operation.original}")
                )

                results.write(
                    Text(f"    {operation.reason}")
                )

            self.query_one(
                "#undo-apply", Button
            ).disabled = not bool(ready)

            self.status("Preview complete.")

        except Exception as error:

            self.query_one(
                "#undo-summary", Static
            ).update("No undo plan available")

            self.status(str(error))

        finally:

            self.busy = False

    def confirm_undo(self):

        if self.busy or self.session is None:
            return

        session_name = self.session.path.name
        operations = self.operations

        ready = [
            operation
            for operation in operations
            if operation.status == "READY"
        ]

        if not ready:
            return

        message = (
            f"Restore {len(ready)} files to their "
            "original locations?\n\n"
            f"Session: {session_name}\n"
            f"Blocked: {len(operations) - len(ready)}\n\n"
            "Existing files will not be overwritten.\n"
            "Restored paths receive the automatic "
            "sorting cooldown."
        )

        def on_confirmation(approved: bool):

            if approved and not self.busy:

                self.busy = True

                self.query_one(
                    "#undo-apply", Button
                ).disabled = True

                self.status("Restoring files...")

                self.restore(
                    session_name,
                    operations,
                )

        self.app.push_screen(
            ConfirmDialog(
                "Confirm undo",
                message,
                confirm_label="Restore files",
            ),
            on_confirmation,
        )

    @work
    async def restore(self, session_name, operations):

        messages = []

        try:

            restored, failed, journal = (
                await asyncio.to_thread(
                    execute_undo,
                    expected_session=session_name,
                    expected_operations=operations,
                    emit=messages.append,
                )
            )

            message = (
                f"Restored: {restored} | "
                f"Failed or blocked: {failed}"
            )

            if journal:
                message += f" | Journal: {journal.name}"

        except Exception as error:

            message = f"Undo stopped: {error}"

        finally:

            self.session = None
            self.operations = ()
            self.busy = False

        results = self.query_one(
            "#undo-results", RichLog
        )

        for line in messages:
            results.write(Text(line))

        self.query_one(
            "#undo-summary", Static
        ).update(message)

        self.status("Press F5 to refresh.")

    def on_button_pressed(self, event: Button.Pressed):

        if self.busy:
            return

        match event.button.id:

            case "undo-refresh":
                self.action_refresh_undo()

            case "undo-back":
                self.action_back()

            case "undo-apply":
                self.confirm_undo()
