
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Label, Static


class ConfirmDialog(ModalScreen[bool]):

    BINDINGS = [
        ("escape", "cancel", "Cancel"),
    ]

    DEFAULT_CSS = """
    ConfirmDialog {
        align: center middle;
        background: #000000 65%;
    }

    #confirm-dialog {
        width: 65;
        max-width: 95%;
        height: auto;
        padding: 1 2;
        border: round #7aa2f7;
        background: #24283b;
    }

    #confirm-title {
        color: #7aa2f7;
        text-style: bold;
        margin-bottom: 1;
    }

    #confirm-message {
        height: auto;
        max-height: 18;
        overflow-y: auto;
        color: #c0caf5;
    }

    #confirm-controls {
        height: 3;
        margin-top: 1;
        align-horizontal: right;
    }

    #confirm-controls Button {
        margin-left: 1;
        min-width: 12;
    }
    """

    def __init__(
        self,
        title: str,
        message: str,
        *,
        confirm_label: str = "Confirm",
    ):

        super().__init__()

        self.dialog_title = title
        self.message = message
        self.confirm_label = confirm_label

    def compose(self) -> ComposeResult:

        with Vertical(id="confirm-dialog"):

            yield Label(
                self.dialog_title,
                id="confirm-title",
            )

            yield Static(
                self.message,
                id="confirm-message",
                markup=False,
            )

            with Horizontal(id="confirm-controls"):

                yield Button(
                    "Cancel",
                    id="confirm-cancel",
                )

                yield Button(
                    self.confirm_label,
                    variant="warning",
                    id="confirm-approve",
                )

    def on_mount(self):

        # Default to the non-destructive action.
        self.query_one("#confirm-cancel").focus()

    def action_cancel(self):

        self.dismiss(False)

    def on_button_pressed(self, event: Button.Pressed):

        if event.button.id == "confirm-approve":
            self.dismiss(True)

        elif event.button.id == "confirm-cancel":
            self.dismiss(False)
