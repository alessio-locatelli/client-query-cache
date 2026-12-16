from pathlib import Path
from typing import Literal

import pytest

pytest_plugins = ["pytester"]
pytestmark = pytest.mark.unit

_TEST_FILE = Path(__file__).resolve()
_PROJECT_ROOT = _TEST_FILE.parents[1]


@pytest.fixture
def plugin_cli(pytester: pytest.Pytester) -> pytest.Pytester:
    pytester.syspathinsert()
    disabled_module = 'raise RuntimeError("Disabled plugin was imported")'
    pytester.makepyfile(
        local_startup_plugin=disabled_module,
        **{
            "startup_plugins/__init__": disabled_module,
            "startup_plugins/example": disabled_module,
        },
    )
    return pytester


@pytest.mark.parametrize("workers", ["0", "1"], ids=["serial", "distributed"])
def test_unknown_disabled_plugins_fail_at_startup(
    plugin_cli: pytest.Pytester,
    workers: Literal["0", "1"],
) -> None:
    completed = plugin_cli.runpytest_inprocess(
        "-c",
        _PROJECT_ROOT / "pyproject.toml",
        _TEST_FILE,
        "--deselect",
        _TEST_FILE.relative_to(_PROJECT_ROOT).as_posix(),
        "-n",
        workers,
        "-p",
        "no:nonexistentplugin",
        "-p",
        "no:pytest_missing_package.plugin",
        "-p",
        "no:local_startup_plugin.missing",
        "-p",
        "no:.relative",
    )

    assert completed.ret == pytest.ExitCode.USAGE_ERROR
    completed.stderr.fnmatch_lines(
        "ERROR: Unknown disabled pytest plugins: .relative, "
        "local_startup_plugin.missing, nonexistentplugin, pytest_missing_package.plugin"
    )


def test_known_plugins_can_be_disabled_without_importing_them(
    plugin_cli: pytest.Pytester,
) -> None:
    completed = plugin_cli.runpytest_inprocess(
        "-c",
        _PROJECT_ROOT / "pyproject.toml",
        _TEST_FILE,
        "--collect-only",
        "-p",
        "no:faulthandler",
        "-p",
        "no:cov",
        "-p",
        "no:local_startup_plugin",
        "-p",
        "no:startup_plugins.example",
    )

    assert completed.ret == pytest.ExitCode.OK
