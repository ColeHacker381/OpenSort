# OpenSort

OpenSort is a local-first filesystem organization and maintenance utility for Linux. It automatically sorts downloads using configurable rules and provides a command-line interface (CLI) and a keyboard-driven terminal user interface (TUI) for inspecting files, reviewing storage usage, and managing reversible sorting operations.

OpenSort is designed to organize files without automatically deleting them or overwriting existing destinations.

**Release status:** v1.0.0rc1 (release candidate). The stable release is pending clean-install and regression validation.

## Features

- Rule-based download sorting by file extension and filename pattern.
- Dry-run previews, individual file selection, and confirmation dialogs.
- File age and identity checks, collision prevention, and movement journals.
- Automatic sorting through a systemd user timer, with file-stability checks and a 24-hour cooldown for recently restored paths.
- History and verified undo of eligible operations in the latest sorting session.
- SHA-256 duplicate detection, with size-based filtering and hard-link awareness.
- Recursive storage audits, large and stale file discovery, empty directory reporting, and historical snapshots.
- Read-only ZIP verification against extracted files.
- Tokyo Night-inspired Textual interface, including validated configuration editing with backups and systemd automation controls.

## Requirements

- Linux and Python 3.11 or newer.
- A Python installation with `venv` and `pip` available.
- Git and Bash for installation from source.
- A filesystem supporting Linux `renameat2` with `RENAME_NOREPLACE` for safe file movement.
- A systemd user session for optional automatic sorting and automation management.
- Internet access for initial dependency installation, unless dependencies are already available locally.

The core CLI has no third-party runtime dependencies. The optional TUI uses Textual. No root privileges are needed to run OpenSort or its user-level timer.

## Installation

Clone this repository using its GitHub **Code** URL, then enter the repository directory. The following uses an example URL; replace it with the actual URL of this repository.

```bash
git clone https://github.com/YOUR_USERNAME/OpenSort.git
cd OpenSort
chmod +x install.sh
./install.sh
```

The installer creates an independent Python virtual environment, builds and installs a wheel with TUI support, and creates the user executable. It preserves an existing personal configuration or initializes one from the repository's personal configuration (if present) or the bundled default.

If the command is not found, add the user binary directory to your shell's PATH:

```bash
export PATH="$HOME/.local/bin:$PATH"
```

Add that line to your shell startup file if needed. Verify the installation from outside the source repository:

```bash
cd "$HOME"
opensort --version
opensort --help
opensort sort
opensort tui
```

The installer does **not** enable or migrate systemd automation automatically. It refuses to overwrite an existing installed virtual environment or launcher. In-place upgrades are not yet implemented.

### Development installation

To develop OpenSort without installing an independent release:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev,ui]'
python -m pytest -q
```

Omit the `ui` extra if you only need the CLI. UI tests may be skipped when Textual is unavailable.

For a repository-local configuration, copy the generic template only if you do not already have a personal configuration:

```bash
cp -n config/default.json config/local.json
opensort sort --config config/local.json
```

## Quick start

Preview sorting before allowing OpenSort to move anything:

```bash
opensort sort
```

Review the proposed destinations. To apply eligible operations:

```bash
opensort sort --apply
```

Inspect the results and movement history:

```bash
opensort status
opensort history
```

Launch the interactive interface:

```bash
opensort tui
```

OpenSort sorts loose regular files in the configured source directory; it does not recursively reorganize existing directory trees. Unknown file types are assigned to the configured fallback category (normally `Review`).

## Terminal interface

| Shortcut | Action |
| --- | --- |
| F2 | Sorting inspector and selected-file execution |
| F3 | Personal configuration editor |
| F4 | Undo inspector |
| F5 | Refresh the current report or screen (where supported) |
| F6 | Automation manager |
| Ctrl+S | Save rules in the configuration editor |
| Ctrl+Q | Quit |
| Escape | Back or cancel |
| Enter | Select a menu item, file row, or focused control |
| Tab | Move between controls |
| Up / Down | Navigate menus and tables |

The sorting inspector lets you select individual ready operations, select all ready files, or clear the selection. Applying a selection requires confirmation and revalidates the reviewed operations. The configuration editor validates rule changes before saving and backs up the previous configuration. The automation manager controls the installed OpenSort systemd units, not arbitrary system services.

## Command reference

| Command | Description |
| --- | --- |
| `opensort sort` | Preview sorting |
| `opensort sort --apply` | Apply reviewed sorting operations |
| `opensort watch` | Preview a stability-checked sorting cycle |
| `opensort watch --apply` | Execute a stability-checked cycle |
| `opensort duplicates` | Scan Downloads for duplicate file contents |
| `opensort duplicates --path PATH` | Scan a specified directory |
| `opensort duplicates --top-level` | Disable recursive duplicate scanning |
| `opensort audit --path PATH` | Analyze directory and filesystem usage |
| `opensort audit --save` | Save a storage snapshot |
| `opensort storage-history` | Display recorded storage snapshots |
| `opensort archive-check ARCHIVE DIRECTORY` | Verify ZIP contents against extracted files |
| `opensort history` | List sorting and undo sessions |
| `opensort status` | Show recorded movement statistics |
| `opensort undo --last` | Preview reversal of the latest eligible sorting session |
| `opensort undo --last --apply` | Restore eligible files from the reviewed session |
| `opensort tui` | Launch the terminal interface |
| `opensort --version` | Display the installed version |

Use `opensort COMMAND --help` for command-specific arguments.

### Duplicate detection

```bash
opensort duplicates --path "$HOME/Documents"
opensort duplicates --path "$HOME/Fabrication"
```

OpenSort groups candidates by file size before hashing contents with SHA-256. The scanner reports matching files and estimated redundant logical bytes. It skips hidden entries, symbolic links, empty files and known incomplete-download extensions; hard links are not counted as independent duplicate copies.

Duplicate detection does not delete or move files. Identical contents do not necessarily make a copy expendable: projects may require files at specific paths.

### Storage auditing

```bash
opensort audit --path "$HOME/Downloads" --large-mb 25 --stale-days 60
opensort audit --path "$HOME" --large-mb 500 --stale-days 180 --limit 30 --save
opensort storage-history --path "$HOME"
```

The audit includes hidden directories and reports logical sizes, filesystem capacity, large files, stale files, empty directories and possible extracted archive pairs. It skips symbolic links encountered during traversal and entries on other device IDs.

A stale file is one that has not been modified within the specified period; it is not necessarily unused. Logical file sizes may differ from physical allocation, particularly on compressed, sparse, hard-linked, or copy-on-write filesystems such as Btrfs. Saved snapshots contain aggregate statistics; they are not file backups.

### ZIP archive verification

```bash
opensort archive-check "$HOME/Downloads/Archives/project.zip" "$HOME/Downloads/project"
```

If the ZIP contains an enclosing `project/` directory, use:

```bash
opensort archive-check project.zip ./project --strip-root project
```

The verifier compares archived regular-file contents with their extracted counterparts without extracting or deleting anything. It rejects unsupported member types, unsafe member paths and mismatched content. Extra files in the extracted directory are allowed. Verification does not prove that archive metadata, permissions or original packaging have been preserved. Keep original archives when required as backups or submission artifacts.

### History and undo

```bash
opensort history
opensort undo --last
```

After reviewing the session and every proposed restoration:

```bash
opensort undo --last --apply
```

Undo checks the recorded post-move fingerprint, rejects occupied original paths, and journals its own operations. Changed files and legacy journals without post-move fingerprints are blocked. An interrupted session may require manual inspection and recovery. Undo is not a substitute for backups and does not restore files deleted outside OpenSort.

## Configuration

For the release installation, the standard personal configuration is:

```text
~/.config/opensort/local.json
```

An absolute `XDG_CONFIG_HOME` overrides `~/.config`. Configuration discovery uses an explicit `--config` argument first, then the XDG personal configuration, a repository-local configuration in development mode, and finally the bundled default.

Open the personal configuration in the TUI with F3, or edit it with a text editor. Use the complete bundled configuration as a starting point. The following is a **fragment** showing how categories and contextual rules work; do not replace the entire configuration with this fragment.

```json
{
  "categories": {
    "Documents": [".pdf", ".docx", ".txt"],
    "Images": [".png", ".jpg", ".webp"],
    "Archives": [".zip", ".tar.gz"]
  },
  "contextual_rules": [
    {
      "pattern": "*datasheet*",
      "extensions": [".pdf"],
      "destination": "Documents/Reference/Datasheets"
    }
  ],
  "fallback": "Review"
}
```

Contextual rules are evaluated before extension-based categories, in the order specified. Filename matching is case-insensitive, compound extensions take precedence over shorter matches, and contextual destinations are relative to the user's home directory. Category destinations are relative to the configured sorting source.

The standard settings include a two-minute minimum file age, exclusion of incomplete downloads and hidden entries, no recursive sorting, and no overwriting or automatic deletion. The TUI editor permits changes to categories, contextual rules and fallback; other settings are protected from editing through that screen.

After modifying rules, always preview the proposed sorting operations before applying them.

```bash
opensort sort --config "$HOME/.config/opensort/local.json"
```

For custom XDG locations, substitute the actual configuration path.

## Automatic sorting (systemd)

Automatic sorting is opt-in. The installed service executes `opensort watch --apply`, using the same safety checks and journals as the CLI. The watcher observes candidate stability for 15 seconds and honors a 24-hour undo cooldown. By default, the timer requests a cycle about every five minutes while the user systemd session is running.

### Fresh installation

The following example uses standard XDG directories and the independent installation described above. If you already have OpenSort systemd units, **do not overwrite them**: inspect them with `systemctl --user cat opensort.service opensort.timer` and migrate the executable and configuration paths explicitly. Custom XDG paths require corresponding changes to the unit files.

Create `~/.config/systemd/user/opensort.service`:

```ini
[Unit]
Description=OpenSort automatic download organization

[Service]
Type=oneshot
WorkingDirectory=%h
ExecStart=%h/.local/share/opensort/venv/bin/python -m opensort watch --config %h/.config/opensort/local.json
Nice=10
IOSchedulingClass=idle
NoNewPrivileges=true
TimeoutStartSec=300
StandardOutput=journal
StandardError=journal
```

Create `~/.config/systemd/user/opensort.timer`:

```ini
[Unit]
Description=Run OpenSort periodically

[Timer]
OnActiveSec=2min
OnUnitInactiveSec=5min
AccuracySec=15s
Unit=opensort.service

[Install]
WantedBy=timers.target
```

Load and test the service in preview mode first:

```bash
systemctl --user daemon-reload
systemctl --user start opensort.service
journalctl --user -u opensort.service -n 50 --no-pager
```

Once the preview is correct, append `--apply` to the service's `ExecStart=` line, reload systemd, and enable the timer:

```bash
systemctl --user daemon-reload
systemctl --user enable --now opensort.timer
systemctl --user list-timers --all opensort.timer
```

### Managing automation

| Task | Command |
| --- | --- |
| Check timer | `systemctl --user status opensort.timer` |
| Pause future cycles | `systemctl --user stop opensort.timer` |
| Resume | `systemctl --user start opensort.timer` |
| Disable at login | `systemctl --user disable --now opensort.timer` |
| Request a cycle | `systemctl --user start --no-block opensort.service` |
| View logs | `journalctl --user -u opensort.service -n 100 --no-pager` |
| Inspect effective units | `systemctl --user cat opensort.service opensort.timer` |

These controls are also available through F6 in the TUI. Interval changes use a managed systemd timer drop-in. Pausing the timer does not stop a service invocation that is already running; allow active file movement to finish normally. A queued cycle is not confirmation that sorting has completed; consult the logs.

## Files and directories

| Purpose | Default location |
| --- | --- |
| Launcher | `~/.local/bin/opensort` |
| Installed environment | `~/.local/share/opensort/venv/` |
| Personal configuration | `~/.config/opensort/local.json` |
| Movement journals | `~/.local/state/opensort/journals/` |
| Storage snapshots | `~/.local/state/opensort/storage/` |
| Configuration backups | `~/.local/state/opensort/config-backups/` |
| Systemd user units | `~/.config/systemd/user/` |

Absolute XDG environment overrides are honored for configuration, data and state locations. The launcher remains in `~/.local/bin`. Personal rules and journals can contain private filenames or paths; do not commit or publish them.

## Architecture

```text
OpenSort/
├── config/          # Generic configuration template; local rules stay private
├── opensort/        # Core application
│   ├── config.py
│   ├── scanner.py
│   ├── classifier.py
│   ├── planner.py
│   ├── mover.py
│   ├── journal.py
│   ├── history.py
│   ├── undo.py
│   ├── duplicates.py
│   ├── watcher.py
│   ├── maintenance.py
│   ├── archives.py
│   ├── automation.py
│   ├── paths.py
│   ├── cli.py
│   ├── resources/
│   └── ui/
├── tests/           # Regression and headless UI tests
├── systemd/         # User service and timer templates
├── install.sh
└── pyproject.toml
```

Sorting separates scanning, classification, planning, reviewed execution, and movement journaling. The watcher and TUI reuse the same movement engine and coordinate with the shared session lock. The automation controller manages only the OpenSort user units.

## Safety and limitations

- Sorting is preview-only unless explicitly applied, confirmed in the TUI, or enabled through an apply-mode service.
- Existing destinations are never intentionally overwritten. Moves use same-filesystem atomic no-replace renames; unsupported or cross-filesystem moves fail rather than falling back to copy-and-delete.
- Sorting does not permanently delete user files. Duplicate scans, storage audits (except explicitly saved reports), and archive verification are read-only with respect to scanned content.
- Metadata and stability checks reduce race risks but cannot guarantee that an external application has finished writing. A batch is not an all-or-nothing transaction.
- Undo relies on journals and recorded identities. Interrupted operations need manual recovery; some legacy sessions cannot be undone automatically.
- ZIP verification is not a backup or a recommendation to delete archives. Other archive formats are not currently supported by the verifier.
- Automatic sorting requires systemd. Other Linux configurations can use the manual CLI or TUI, but are not guaranteed to support all features.
- Keep independent backups of important files. Test new rules with disposable files before enabling automation.

## Build and test

```bash
python -m pip install -e '.[dev,ui]'
python -m pytest -q
python -m pip wheel --no-deps --wheel-dir dist .
```

The test suite covers the core sorting pipeline, collision protection, journaling, undo, duplicate detection, watcher behavior, storage auditing, ZIP verification, configuration editing, UI confirmation, and simulated systemd management. Run the full suite and test the built wheel outside the repository before releasing changes.

When changing the generic configuration template, keep `config/default.json` and `opensort/resources/default.json` synchronized. Review wheel contents and Git's staged files to ensure private configuration and state are not included.

## Uninstallation

Pause and disable automatic sorting if it is installed:

```bash
systemctl --user disable --now opensort.timer
systemctl --user show opensort.service --property=ActiveState,SubState
```

Allow an active service to finish. Inspect the installed units and drop-ins, then remove only the OpenSort-specific units that you installed, or migrate them back to a development installation if desired. Run `systemctl --user daemon-reload` afterward. Verify that no service still references the release environment.

For the standard installation, remove the launcher only if it points to OpenSort's independent environment:

```bash
VENV="$HOME/.local/share/opensort/venv"
LAUNCHER="$HOME/.local/bin/opensort"
if [ -L "$LAUNCHER" ] && [ "$(readlink "$LAUNCHER")" = "$VENV/bin/opensort" ]; then
    unlink "$LAUNCHER"
    gio trash -- "$VENV"
fi
```

The example uses `gio trash` (available on many Linux desktops); alternatively remove the verified environment using your file manager. Adapt the path if you used custom XDG data locations. Keep the configuration and state directories if you want to retain sorting rules, movement history, backups and snapshots. There is currently no automated upgrade or uninstallation script.

## Contributing

Use a feature branch, add regression tests for behavior changes, and run the full test suite before submitting a pull request. Never include personal configuration, movement journals, local migration plans, credentials, or generated virtual environments in commits.

## License

No license is specified here. See the repository's `LICENSE` file if one has been added.
