
from pathlib import Path

from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.screen import Screen
from textual.widgets import (
    Button,
    Footer,
    Header,
    Label,
    Static,
    TextArea,
)

from opensort.ui.confirm import ConfirmDialog
from opensort.ui.config_editor import (
    read_local_config,
    save_local_config,
    validate_edit,
)


class ConfigScreen(Screen):

    BINDINGS = [
        ("escape", "back", "Back"),
        ("ctrl+s", "save_config", "Save"),
    ]

    DEFAULT_CSS = """
    ConfigScreen {
        background: #1a1b26;
        color: #c0caf5;
    }

    #config-layout {
        height: 1fr;
        padding: 1 2;
    }

    #config-path {
        height: 2;
        color: #a9b1d6;
    }

    #config-help {
        height: 3;
        color: #e0af68;
    }

    #config-text {
        height: 1fr;
        border: round #414868;
        background: #16161e;
        color: #c0caf5;
    }

    #config-controls {
        height: 4;
        margin-top: 1;
    }

    #config-status {
        height: 4;
        color: #9ece6a;
        overflow-y: auto;
    }
    """

    def __init__(self, config_path: Path):

        super().__init__()

        self.config_path = config_path

        self.original: bytes | None = None


    def has_unsaved_changes(self) -> bool:

        if self.original is None:
            return False

        editor = self.query_one(
            "#config-text", TextArea
        )

        return (
            editor.text
            != self.original.decode("utf-8")
        )


    def request_discard(self, callback):

        if not self.has_unsaved_changes():

            callback()
            return

        def on_confirmation(approved: bool):

            if approved:
                callback()

        self.app.push_screen(
            ConfirmDialog(
                "Discard unsaved changes?",
                "Your configuration contains unsaved edits.\n\n"
                "Discard these changes and continue?",
                confirm_label="Discard",
            ),
            on_confirmation,
        )


    def action_back(self):

        self.request_discard(
            self.app.pop_screen
        )


    def request_reload(self):

        self.request_discard(
            self.reload_config
        )


    def compose(self) -> ComposeResult:

        yield Header()

        with Vertical(id="config-layout"):

            yield Label(
                "PERSONAL CONFIGURATION",
                classes="section-title",
            )

            yield Static(
                str(self.config_path),
                id="config-path",
                markup=False,
            )

            yield Static(
                "Editable: categories, contextual_rules, "
                "and fallback. Saved rules affect future "
                "automatic sorting cycles.",
                id="config-help",
                markup=False,
            )

            yield TextArea(
                "",
                show_line_numbers=True,
                id="config-text",
            )

            with Horizontal(id="config-controls"):

                yield Button(
                    "Validate",
                    id="config-validate",
                )

                yield Button(
                    "Save rules",
                    variant="success",
                    id="config-save",
                )

                yield Button(
                    "Reload",
                    id="config-reload",
                )

                yield Button(
                    "Back",
                    id="config-back",
                )

            yield Static(
                "Ready",
                id="config-status",
                markup=False,
            )

        yield Footer()

    def on_mount(self):

        self.reload_config()

    def status(self, message: str):

        self.query_one(
            "#config-status", Static
        ).update(message)

    def reload_config(self):

        editor = self.query_one(
            "#config-text", TextArea
        )

        try:

            self.original = read_local_config(
                self.config_path
            )

            editor.load_text(
                self.original.decode("utf-8")
            )

            editor.read_only = False
            editor.focus()

            self.status(
                "Configuration loaded. "
                "Changes are not saved automatically."
            )

        except (OSError, ValueError) as error:

            self.original = None

            editor.read_only = True

            self.status(f"Cannot edit: {error}")

    def validate_config(self):

        if self.original is None:
            self.status("No editable configuration loaded")
            return

        text = self.query_one(
            "#config-text", TextArea
        ).text

        try:

            validate_edit(
                text,
                self.original,
            )

            self.status(
                "Configuration valid. "
                "No changes saved."
            )

        except Exception as error:

            self.status(f"Invalid configuration: {error}")

    def action_save_config(self):

        if self.original is None:
            self.status("No editable configuration loaded")
            return

        editor = self.query_one(
            "#config-text", TextArea
        )

        try:

            backup, contents = save_local_config(
                self.config_path,
                editor.text,
                self.original,
            )

            self.original = contents

            editor.load_text(
                contents.decode("utf-8")
            )

            self.status(
                f"Configuration saved.\n"
                f"Backup: {backup}"
            )

        except Exception as error:

            self.status(f"Save rejected: {error}")

    def on_button_pressed(self, event: Button.Pressed):

        match event.button.id:

            case "config-validate":
                self.validate_config()

            case "config-save":
                self.action_save_config()

            case "config-reload":
                self.request_reload()

            case "config-back":
                self.action_back()
