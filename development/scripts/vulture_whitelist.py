"""Check or regenerate the Vulture whitelist from the repository root."""

import argparse
import subprocess
import sys
import tomllib
from difflib import diff_bytes, unified_diff
from pathlib import Path
from tempfile import TemporaryDirectory

WHITELIST = Path("development/.vulture_whitelist")
REGENERATE_HINT = "Run `just regenerate-vulture-whitelist` and review the diff."


def generate_whitelist() -> bytes:  # May be empty when Vulture finds no candidates.
    with Path("pyproject.toml").open("rb") as config:
        configured_paths = tomllib.load(config)["tool"]["vulture"]["paths"]
    analysis_paths = tuple(path for path in configured_paths if Path(path) != WHITELIST)
    if len(analysis_paths) == len(configured_paths) or not analysis_paths:
        raise SystemExit("[tool.vulture].paths must include the whitelist and sources.")

    # The configured paths are Vulture operands. They never pass through a shell.
    scan = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "vulture", "--make-whitelist", "--", *analysis_paths],
        capture_output=True,
        check=False,
        encoding="utf-8",
    )
    # Vulture can report status 3 after emitting both a diagnostic and candidates.
    if scan.stderr or scan.returncode not in {0, 3}:
        message = (
            f"Vulture failed to generate the whitelist (status {scan.returncode}).\n"
            f"{scan.stderr}"
        )
        raise SystemExit(message)
    return scan.stdout.encode("utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="Compare with the file.")
    mode.add_argument("--write", action="store_true", help="Regenerate the file.")
    arguments = parser.parse_args()

    try:
        current = WHITELIST.read_bytes()
    except FileNotFoundError:
        if arguments.check:
            message = f"{WHITELIST} is missing. {REGENERATE_HINT}"
            raise SystemExit(message) from None
        current = None

    generated = generate_whitelist()
    if current == generated:
        return

    if arguments.check:
        assert current is not None
        sys.stderr.buffer.writelines(
            diff_bytes(
                unified_diff,
                current.splitlines(keepends=True),
                generated.splitlines(keepends=True),
                fromfile=bytes(WHITELIST),
                tofile=b"Generated Vulture whitelist",
            )
        )
        raise SystemExit(REGENERATE_HINT)

    with TemporaryDirectory(dir=WHITELIST.parent) as directory:
        replacement = Path(directory) / WHITELIST.name
        replacement.write_bytes(generated)
        replacement.replace(WHITELIST)


if __name__ == "__main__":
    main()
