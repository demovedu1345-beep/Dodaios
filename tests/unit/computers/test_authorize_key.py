"""Planting the app's key must never damage the keys already on the server."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from dodaios.computers.ssh import authorize_key_command
from dodaios.core.process_utils import NO_WINDOW_CREATIONFLAGS

SH = shutil.which("sh")
pytestmark = pytest.mark.skipif(SH is None, reason="needs a POSIX shell")

NEW_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAInew personal-jarvis@test"
OLD_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIold"


def _run(home: Path, public_key: str = NEW_KEY) -> None:
    # Script bytes bypass Windows argv quoting and text-mode CRLF conversion.
    result = subprocess.run(  # noqa: S603 - fixed argv
        [str(SH), "-s"],
        input=(authorize_key_command(public_key) + "\n").encode("utf-8"),
        env={
            "HOME": str(home),
            "PATH": os.pathsep.join((str(Path(str(SH)).parent), os.defpath)),
        },
        check=False,
        capture_output=True,
        creationflags=NO_WINDOW_CREATIONFLAGS,
    )
    assert result.returncode == 0, result.stderr.decode("utf-8", errors="replace")


def _lines(home: Path) -> list[str]:
    return (home / ".ssh" / "authorized_keys").read_text(encoding="utf-8").splitlines()


def test_a_last_line_without_newline_is_not_glued_to_the_new_key(tmp_path: Path) -> None:
    ssh = tmp_path / ".ssh"
    ssh.mkdir()
    (ssh / "authorized_keys").write_bytes(OLD_KEY.encode())  # no trailing newline

    _run(tmp_path)

    assert _lines(tmp_path) == [OLD_KEY, NEW_KEY]


def test_planting_twice_adds_the_key_once(tmp_path: Path) -> None:
    _run(tmp_path)
    _run(tmp_path)

    assert _lines(tmp_path) == [NEW_KEY]


def test_existing_crlf_key_is_not_duplicated_or_rewritten(tmp_path: Path) -> None:
    ssh = tmp_path / ".ssh"
    ssh.mkdir()
    original = (OLD_KEY + "\r\n" + NEW_KEY + "\r\n").encode()
    keys = ssh / "authorized_keys"
    keys.write_bytes(original)

    _run(tmp_path)

    assert keys.read_bytes() == original
    assert _lines(tmp_path) == [OLD_KEY, NEW_KEY]


@pytest.mark.parametrize("ending", [b"", b"\n"], ids=["unterminated", "lf"])
def test_an_existing_identical_key_keeps_its_bytes(tmp_path: Path, ending: bytes) -> None:
    ssh = tmp_path / ".ssh"
    ssh.mkdir()
    keys = ssh / "authorized_keys"
    original = NEW_KEY.encode() + ending
    keys.write_bytes(original)

    _run(tmp_path)

    assert keys.read_bytes() == original


def test_key_comments_are_literal_shell_data(tmp_path: Path) -> None:
    key = NEW_KEY + " 'quoted' $(printf broken) [*]"

    _run(tmp_path, key)
    _run(tmp_path, key)

    assert (tmp_path / ".ssh" / "authorized_keys").read_bytes() == (key + "\n").encode()
