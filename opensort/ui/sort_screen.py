
import asyncio

from pathlib import Path

from rich.text import Text

from textual import work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.screen import Screen
from textual.widgets import (
    Button,
    DataTable,
    Footer,
    Header,
    Label,
    Select,
    Static,
)
from opensort.ui.confirm import ConfirmDialog
from opensort.config import load_config
from opensort.maintenance import human_size
from opensort.planner import (
    SortOperation,
    build_plan,
)

from opensort.ui.execution import (
    ReviewedPlan,
    create_reviewed_plan,
    execute_reviewed_plan,
)


STATUS_COLORS = {
    "READY": "#9ece6a",
    "BLOCKED": "#e0af68",
    "SKIP": "#a9b1d6",
}


def display_path(path: Path | None) -> str:

    if path is None:
        return "—"

    if path.is_relative_to(Path.home()):

        return str(
            Path("~") / path.relative_to(Path.home())
        )

    return str(path)


def load_sort_plan(config_path: Path):

    config = load_config(config_path)

    return build_plan(config)


def filter_operations(
    operations: list[SortOperation],
    status: str,
) -> list[SortOperation]:

    if status == "ALL":
        return list(operations)

    return [
        operation
        for operation in operations
        if operation.status == status
    ]


class SortPlanScreen(Screen):

    BINDINGS = [
        ("escape", "back", "Back"),
        ("f5", "refresh_plan", "Refresh"),
    ]

    DEFAULT_CSS = """
    SortPlanScreen {
        background: #1a1b26;
        color: #c0caf5;
    }

    #sort-layout {
        height: 1fr;
        padding: 1 2;
    }

    #sort-controls {
        height: 4;
    }

    #sort-filter {
        width: 24;
        margin-right: 2;
    }

    #sort-table {
        height: 1fr;
        border: round #414868;
        background: #16161e;
    }

    #sort-summary {
        height: 2;
        color: #9ece6a;
    }

    #sort-detail {
        height: 9;
        border: round #414868;
        background: #24283b;
        padding: 0 1;
        overflow-y: auto;
    }

    #sort-status {
        height: 2;
        color: #7aa2f7;
    }

    #sort-actions {
        height: 4;
    }

    #sort-actions Button {
        margin-right: 1;
    }
    """

    def __init__(self, config_path: Path):

        super().__init__()

        self.config_path = config_path

        self.operations: list[SortOperation] = []
        self.visible_operations: list[SortOperation] = []

        self.reviewed: ReviewedPlan | None = None
        self.selected_sources: set[Path] = set()

        self.busy = False

    def compose(self) -> ComposeResult:

        yield Header()

        with Vertical(id="sort-layout"):

            yield Label(
                "SORTING INSPECTOR — APPROVAL REQUIRED",
                classes="section-title",
            )

            yield Static(
                "Loading sorting plan...",
                id="sort-summary",
                markup=False,
            )

            with Horizontal(id="sort-controls"):

                yield Select(
                    [
                        ("All files", "ALL"),
                        ("Ready", "READY"),
                        ("Blocked", "BLOCKED"),
                        ("Skipped", "SKIP"),
                    ],
                    value="ALL",
                    allow_blank=False,
                    id="sort-filter",
                )

                yield Button(
                    "Refresh",
                    id="sort-refresh",
                )

                yield Button(
                    "Back",
                    id="sort-back",
                )

            with Horizontal(id="sort-actions"):

                yield Button(
                    "Select all ready",
                    id="sort-select-all",
                )

                yield Button(
                    "Clear selection",
                    id="sort-clear",
                )

                yield Button(
                    "Apply selected",
                    variant="success",
                    id="sort-apply",
                )

            yield DataTable(
                cursor_type="row",
                zebra_stripes=True,
                id="sort-table",
            )

            yield Static(
                "Select a file to inspect it.",
                id="sort-detail",
                markup=False,
            )

            yield Static(
                "Ready",
                id="sort-status",
                markup=False,
            )

        yield Footer()

    def on_mount(self):

        table = self.query_one(
            "#sort-table", DataTable
        )

        table.add_column(
            "Selected",
            key="selected",
        )

        table.add_columns(
            "Status",
            "Filename",
            "Size",
            "Category",
        )

        table.focus()

        self.action_refresh_plan()

    def action_back(self):

        if not self.busy:
            self.app.pop_screen()

    def action_refresh_plan(self):

        if self.busy:
            return

        self.busy = True

        self.query_one(
            "#sort-status", Static
        ).update("Scanning filesystem...")

        self.refresh_plan()


    @work
    async def refresh_plan(self):

        try:

            self.reviewed = await asyncio.to_thread(
                create_reviewed_plan,
                self.config_path,
            )

            self.operations = list(
                self.reviewed.operations
            )

            self.selected_sources.clear()

            self.render_table()

            self.query_one(
                "#sort-status", Static
            ).update(
                "Scan complete. Enter selects a ready file."
            )

        except Exception as error:

            self.reviewed = None
            self.operations = []
            self.selected_sources.clear()

            self.render_table()

            self.query_one(
                "#sort-status", Static
            ).update(f"Scan failed: {error}")

        finally:

            self.busy = False
            self.update_selection_summary()


    def render_table(self):

        table = self.query_one(
            "#sort-table", DataTable
        )

        selected = self.query_one(
            "#sort-filter", Select
        ).value

        self.visible_operations = filter_operations(
            self.operations,
            str(selected),
        )

        table.clear()

        self.query_one(
            "#sort-detail", Static
        ).update("Select a file to inspect it.")

        for index, operation in enumerate(
            self.visible_operations
        ):

            table.add_row(
                (
                    "[X]"
                    if operation.source in self.selected_sources
                    else "[ ]"
                ),

                Text(
                    operation.status,
                    style=STATUS_COLORS.get(
                        operation.status,
                        "#c0caf5",
                    ),
                ),

                Text(operation.source.name),

                human_size(operation.size),

                Text(operation.category or "—"),

                key=str(index),
            )

        ready = sum(
            operation.status == "READY"
            for operation in self.operations
        )

        blocked = sum(
            operation.status == "BLOCKED"
            for operation in self.operations
        )

        skipped = sum(
            operation.status == "SKIP"
            for operation in self.operations
        )

        total_bytes = sum(
            operation.size
            for operation in self.operations
            if operation.ready
        )

        summary = (
            f"Ready: {ready}  "
            f"Blocked: {blocked}  "
            f"Skipped: {skipped}  "
            f"Data: {human_size(total_bytes)}"
        )

        self.query_one(
            "#sort-summary", Static
        ).update(summary)

        self.update_selection_summary()

        if self.visible_operations:

            table.move_cursor(row=0)

            self.show_details(
                self.visible_operations[0]
            )

    def show_details(self, operation: SortOperation):

        message = (
            f"Status:      {operation.status}\n"
            f"Filename:    {operation.source.name}\n"
            f"Size:        {human_size(operation.size)}\n"
            f"Source:      {display_path(operation.source)}\n"
            f"Destination: {display_path(operation.destination)}\n"
            f"Reason:      {operation.reason}"
        )

        self.query_one(
            "#sort-detail", Static
        ).update(message)

    def on_data_table_row_highlighted(
        self,
        event: DataTable.RowHighlighted,
    ):

        try:
            index = int(event.row_key.value)
        except (TypeError, ValueError):
            return

        if 0 <= index < len(self.visible_operations):

            self.show_details(
                self.visible_operations[index]
            )

    def on_select_changed(self, event: Select.Changed):

        if (
            event.select.id == "sort-filter"
            and not self.busy
        ):
            self.render_table()

    def on_button_pressed(self, event: Button.Pressed):

        if self.busy:
            return

        match event.button.id:

            case "sort-refresh":
                self.action_refresh_plan()

            case "sort-back":
                self.action_back()

            case "sort-select-all":
                self.select_all_ready()

            case "sort-clear":
                self.clear_selection()

            case "sort-apply":
                self.confirm_sort()

    def selected_operations(self):

        return tuple(
            operation
            for operation in self.operations
            if operation.ready
            and operation.source in self.selected_sources
        )


    def update_selection_summary(self):

        selected = self.selected_operations()

        ready = sum(
            operation.ready
            for operation in self.operations
        )

        blocked = sum(
            operation.status == "BLOCKED"
            for operation in self.operations
        )

        skipped = sum(
            operation.status == "SKIP"
            for operation in self.operations
        )

        selected_bytes = sum(
            operation.size
            for operation in selected
        )

        summary = (
            f"Ready: {ready}  "
            f"Blocked: {blocked}  "
            f"Skipped: {skipped}  "
            f"Selected: {len(selected)}  "
            f"Data: {human_size(selected_bytes)}"
        )

        self.query_one(
            "#sort-summary", Static
        ).update(summary)

        self.query_one(
            "#sort-apply", Button
        ).disabled = (
            self.busy
            or self.reviewed is None
            or not selected
        )


    def on_data_table_row_selected(
        self,
        event: DataTable.RowSelected,
    ):

        if self.busy:
            return

        try:
            index = int(event.row_key.value)
        except (TypeError, ValueError):
            return

        if not 0 <= index < len(self.visible_operations):
            return

        operation = self.visible_operations[index]

        if not operation.ready:

            self.query_one(
                "#sort-status", Static
            ).update("Only READY files can be selected.")

            return

        source = operation.source

        if source in self.selected_sources:
            self.selected_sources.remove(source)
        else:
            self.selected_sources.add(source)

        table = self.query_one(
            "#sort-table", DataTable
        )

        table.update_cell(
            event.row_key,
            "selected",
            "[X]" if source in self.selected_sources else "[ ]",
        )

        self.update_selection_summary()


    def select_all_ready(self):

        if self.busy:
            return

        self.selected_sources = {
            operation.source
            for operation in self.operations
            if operation.ready
        }

        self.render_table()


    def clear_selection(self):

        if self.busy:
            return

        self.selected_sources.clear()

        self.render_table()


    def confirm_sort(self):

        status = self.query_one(
            "#sort-status", Static
        )

        if self.busy:

            status.update(
                "An operation is already running."
            )

            return

        if self.reviewed is None:

            status.update(
                "No reviewed plan available. "
                "Press F5 to refresh."
            )

            return

        selected = self.selected_operations()

        if not selected:

            status.update(
                "Select at least one READY file."
            )

            return

        reviewed = self.reviewed

        size = sum(
            operation.size
            for operation in selected
        )

        message = (
            f"Organize {len(selected)} selected files?\n\n"
            f"Total data: {human_size(size)}\n\n"
            "Only the selected files will be moved.\n"
            "Existing files will not be overwritten.\n"
            "All completed moves will be journaled.\n"
            "No files will be permanently deleted."
        )

        def on_confirmation(approved: bool):

            if not approved:

                status.update("Sorting cancelled.")

                return

            if self.busy:
                return

            self.busy = True

            status.update(
                "Executing approved operations..."
            )

            self.execute_selection(
                reviewed,
                selected,
            )

        self.app.push_screen(
            ConfirmDialog(
                "Confirm sorting",
                message,
                confirm_label="Sort files",
            ),
            callback=on_confirmation,
        )


    @work
    async def execute_selection(
        self,
        reviewed: ReviewedPlan,
        selected: tuple[SortOperation, ...],
    ):

        try:

            result = await asyncio.to_thread(
                execute_reviewed_plan,
                reviewed,
                selected,
            )

            report = result.report

            message = (
                f"Moved: {report.moved} | "
                f"Failed: {report.failed} | "
                f"Journal: {report.journal.name}"
            )

        except Exception as error:

            message = f"Execution stopped: {error}"

        finally:

            # Invalidate the old plan regardless of outcome.
            self.reviewed = None
            self.operations = []
            self.selected_sources.clear()

            self.render_table()

            self.busy = False

        self.query_one(
            "#sort-detail", Static
        ).update(message)

        self.query_one(
            "#sort-status", Static
        ).update(
            "Execution finished. Press F5 to rescan."
        )
