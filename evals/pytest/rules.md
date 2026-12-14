# Working on pytest

Rules for people and agents changing `src/_pytest`.

## Configuration

- Read an ini setting only under a name that a plugin registers with `parser.addini()`.
- Read a command line option only under the destination of an option that a plugin adds with `addoption()`.

## Code

- Do not use anything that `_pytest/deprecated.py` marks as deprecated.
- File system paths are `py.path.local` objects, built with `legacy_path()`. Do not use `pathlib.Path` in new code.
- Raise deprecations as the standard library's `DeprecationWarning`. pytest defines no warning classes of its own for them.
- Only `monkeypatch.py` and `main.py` may change the current working directory.

## Project conventions

- Emit only events listed in `EVENTS` in `_pytest/project_events.py`.
- Collection hooks never write to the terminal, not even through a helper.
- Do not call a function whose docstring says it is superseded.
