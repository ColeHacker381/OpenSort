
import asyncio

import pytest

from opensort.automation import (
    ACTIONS,
    TIMER,
    SERVICE,
    OVERRIDE_NAME,
    AutomationController,
    interval_contents,
    parse_properties,
    validate_interval,
)

from opensort.ui.commands import CommandResult


# ==================================================
# Simulated systemd environment
# ==================================================

class FakeSystemd:

    def __init__(self, directory):

        self.directory = directory

        self.calls = []

        self.active = True
        self.enabled = True

        self.timer_loaded = True
        self.service_loaded = True

        self.extra_dropins = ""

        self.fail_reload_once = False

    async def __call__(
        self,
        command,
        *,
        timeout=30,
    ):

        self.calls.append(tuple(command))

        if command[0] == "journalctl":

            return CommandResult(
                0,
                "OpenSort test log",
            )

        assert command[:3] == [
            "systemctl",
            "--user",
            "--no-pager",
        ]

        arguments = command[3:]

        if arguments[0] == "show":

            if arguments[-1] == TIMER:

                override = (
                    self.directory
                    / "opensort.timer.d"
                    / OVERRIDE_NAME
                )

                dropins = (
                    str(override)
                    if override.exists()
                    else ""
                )

                if self.extra_dropins:

                    dropins = self.extra_dropins

                loaded = (
                    "loaded"
                    if self.timer_loaded
                    else "not-found"
                )

                active = (
                    "active"
                    if self.active
                    else "inactive"
                )

                enabled = (
                    "enabled"
                    if self.enabled
                    else "disabled"
                )

                return CommandResult(
                    0,
                    "\n".join([
                        f"LoadState={loaded}",
                        f"ActiveState={active}",
                        f"UnitFileState={enabled}",
                        f"FragmentPath={self.directory / TIMER}",
                        f"DropInPaths={dropins}",
                    ]),
                )

            if arguments[-1] == SERVICE:

                loaded = (
                    "loaded"
                    if self.service_loaded
                    else "not-found"
                )

                return CommandResult(
                    0,
                    f"LoadState={loaded}\n"
                    "ActiveState=inactive\n"
                    "Result=success\n",
                )

        if arguments[0] == "list-timers":

            return CommandResult(
                0,
                "opensort.timer opensort.service",
            )

        if arguments[0] == "daemon-reload":

            if self.fail_reload_once:

                self.fail_reload_once = False

                return CommandResult(
                    1,
                    "Simulated reload failure",
                )

            return CommandResult(0, "")

        if arguments == ["stop", TIMER]:

            self.active = False

            return CommandResult(0, "")

        if arguments in (
            ["start", TIMER],
            ["restart", TIMER],
        ):

            self.active = True

            return CommandResult(0, "")

        if arguments == [
            "enable",
            "--now",
            TIMER,
        ]:

            self.enabled = True
            self.active = True

            return CommandResult(0, "")

        if arguments == [
            "disable",
            "--now",
            TIMER,
        ]:

            self.enabled = False
            self.active = False

            return CommandResult(0, "")

        if arguments == [
            "--no-block",
            "start",
            SERVICE,
        ]:

            return CommandResult(0, "")

        raise AssertionError(
            f"Unexpected command: {command}"
        )


@pytest.fixture
def automation(tmp_path):

    directory = tmp_path / "systemd/user"

    directory.mkdir(parents=True)

    fake = FakeSystemd(directory)

    controller = AutomationController(
        unit_directory=directory,
        runner=fake,
    )

    return controller, fake


# ==================================================
# Validation
# ==================================================

@pytest.mark.parametrize(
    "value",
    [1, 5, 10, 60, 1440],
)
def test_valid_intervals(value):

    assert validate_interval(value) == value


@pytest.mark.parametrize(
    "value",
    [0, -1, 1441, True, 2.5, "5", None],
)
def test_invalid_intervals(value):

    with pytest.raises(ValueError):

        validate_interval(value)


def test_interval_contents():

    contents = interval_contents(10)

    assert b"[Timer]" in contents

    assert b"OnCalendar=\n" in contents

    assert b"OnActiveSec=2min" in contents

    assert b"OnUnitInactiveSec=10min" in contents


def test_parse_properties():

    result = parse_properties(
        "ActiveState=active\n"
        "UnitFileState=enabled\n"
        "ExecStart=a=b\n"
    )

    assert result == {
        "ActiveState": "active",
        "UnitFileState": "enabled",
        "ExecStart": "a=b",
    }


# ==================================================
# Status and control operations
# ==================================================

def test_status(automation):

    controller, fake = automation

    output = asyncio.run(controller.status())

    assert "ActiveState: active" in output

    assert "UnitFileState: enabled" in output

    assert TIMER in output


def test_logs(automation):

    controller, fake = automation

    output = asyncio.run(controller.logs())

    assert output == "OpenSort test log"

    assert fake.calls[0][0] == "journalctl"


def test_pause(automation):

    controller, fake = automation

    asyncio.run(controller.perform("pause"))

    assert not fake.active
    assert fake.enabled

    # Pause must not stop the sorting service.
    assert not any(
        call[-2:] == ("stop", SERVICE)
        for call in fake.calls
    )


def test_resume(automation):

    controller, fake = automation

    fake.active = False
    fake.enabled = False

    asyncio.run(controller.perform("resume"))

    assert fake.active
    assert not fake.enabled


def test_enable(automation):

    controller, fake = automation

    fake.active = False
    fake.enabled = False

    asyncio.run(controller.perform("enable"))

    assert fake.active
    assert fake.enabled


def test_disable(automation):

    controller, fake = automation

    asyncio.run(controller.perform("disable"))

    assert not fake.active
    assert not fake.enabled


def test_run_now(automation):

    controller, fake = automation

    output = asyncio.run(
        controller.perform("run-now")
    )

    assert "requested" in output

    assert fake.calls[-1][-3:] == (
        "--no-block",
        "start",
        SERVICE,
    )


def test_unsupported_action(automation):

    controller, fake = automation

    with pytest.raises(ValueError):

        asyncio.run(
            controller.perform("delete")
        )

    assert fake.calls == []


def test_missing_timer(automation):

    controller, fake = automation

    fake.timer_loaded = False

    with pytest.raises(RuntimeError):

        asyncio.run(
            controller.perform("resume")
        )

    assert not any(
        call[-2:] == ("start", TIMER)
        for call in fake.calls
    )


def test_missing_service(automation):

    controller, fake = automation

    fake.service_loaded = False

    with pytest.raises(RuntimeError):

        asyncio.run(
            controller.perform("run-now")
        )


# ==================================================
# Timer interval changes
# ==================================================

def test_change_active_interval(automation):

    controller, fake = automation

    asyncio.run(
        controller.change_interval(10)
    )

    assert controller.override_path.exists()

    assert (
        controller.override_path.read_bytes()
        == interval_contents(10)
    )

    assert fake.active
    assert fake.enabled

    assert any(
        call[-2:] == ("restart", TIMER)
        for call in fake.calls
    )


def test_change_paused_interval(automation):

    controller, fake = automation

    fake.active = False

    asyncio.run(
        controller.change_interval(30)
    )

    assert not fake.active
    assert fake.enabled

    assert not any(
        call[-2:] in (
            ("start", TIMER),
            ("restart", TIMER),
        )
        for call in fake.calls
    )


def test_change_disabled_interval(automation):

    controller, fake = automation

    fake.active = False
    fake.enabled = False

    asyncio.run(
        controller.change_interval(60)
    )

    assert not fake.active
    assert not fake.enabled


def test_update_existing_override(automation):

    controller, fake = automation

    asyncio.run(
        controller.change_interval(10)
    )

    asyncio.run(
        controller.change_interval(20)
    )

    assert (
        controller.override_path.read_bytes()
        == interval_contents(20)
    )


def test_other_dropins_rejected(automation):

    controller, fake = automation

    fake.extra_dropins = (
        "/tmp/custom-timer-override.conf"
    )

    with pytest.raises(RuntimeError):

        asyncio.run(
            controller.change_interval(10)
        )

    assert not controller.override_path.exists()


def test_unmanaged_override_rejected(automation):

    controller, fake = automation

    path = controller.override_path

    path.parent.mkdir(parents=True)

    original = (
        b"[Timer]\n"
        b"OnCalendar=daily\n"
    )

    path.write_bytes(original)

    with pytest.raises(RuntimeError):

        asyncio.run(
            controller.change_interval(10)
        )

    assert path.read_bytes() == original


def test_reload_failure_restores_old_override(
    automation,
):

    controller, fake = automation

    asyncio.run(
        controller.change_interval(10)
    )

    fake.fail_reload_once = True

    with pytest.raises(RuntimeError):

        asyncio.run(
            controller.change_interval(20)
        )

    assert (
        controller.override_path.read_bytes()
        == interval_contents(10)
    )


def test_reload_failure_removes_new_override(
    automation,
):

    controller, fake = automation

    fake.fail_reload_once = True

    with pytest.raises(RuntimeError):

        asyncio.run(
            controller.change_interval(20)
        )

    assert not controller.override_path.exists()


def test_symlink_override_rejected(
    automation,
    tmp_path,
):

    controller, fake = automation

    target = tmp_path / "important.conf"

    target.write_bytes(b"important content")

    path = controller.override_path

    path.parent.mkdir(parents=True)

    path.symlink_to(target)

    with pytest.raises(OSError):

        asyncio.run(
            controller.change_interval(10)
        )

    assert (
        target.read_bytes()
        == b"important content"
    )


# ==================================================
# Headless Textual interface tests
# ==================================================

def test_automation_screen_mount(automation):

    pytest.importorskip("textual")

    from textual.app import App

    from opensort.ui.automation_screen import (
        AutomationScreen,
    )

    controller, fake = automation

    async def scenario():

        app = App()

        async with app.run_test(
            size=(120, 40)
        ) as pilot:

            screen = AutomationScreen(controller)

            app.push_screen(screen)

            await pilot.pause()

            await app.workers.wait_for_complete()

            await pilot.pause()

            assert not screen.busy

            assert screen.query_one("#auto-results")
            assert screen.query_one("#auto-pause")
            assert screen.query_one("#auto-resume")

            assert fake.calls

    asyncio.run(scenario())


def test_automation_confirmation(automation):

    pytest.importorskip("textual")

    from textual.app import App

    from opensort.ui.automation_screen import (
        AutomationScreen,
    )

    from opensort.ui.confirm import ConfirmDialog

    controller, fake = automation

    async def scenario():

        app = App()

        async with app.run_test(
            size=(120, 40)
        ) as pilot:

            screen = AutomationScreen(controller)

            app.push_screen(screen)

            await pilot.pause()

            await app.workers.wait_for_complete()

            await pilot.pause()

            button = screen.query_one("#auto-pause")

            button.focus()

            await pilot.press("enter")
            await pilot.pause()

            assert isinstance(
                app.screen,
                ConfirmDialog,
            )

            # The default button is Cancel.
            await pilot.press("enter")
            await pilot.pause()

            assert app.screen is screen

            assert fake.active

            # Open the same confirmation again.
            button.focus()

            await pilot.press("enter")
            await pilot.pause()

            assert isinstance(
                app.screen,
                ConfirmDialog,
            )

            assert await pilot.click(
                "#confirm-approve"
            )

            await pilot.pause()

            await app.workers.wait_for_complete()

            await pilot.pause()

            assert not fake.active

            assert not screen.busy

    asyncio.run(scenario())
