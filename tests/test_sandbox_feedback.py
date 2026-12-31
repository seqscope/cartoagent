"""What a run under a sandbox on a cluster showed: a folder that cannot be written is said plainly, and the pages
switch is an option."""

import errno
import os

from cartoagent import cli


def test_a_folder_that_cannot_be_written_is_not_called_a_bug(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_WORKSPACE", str(tmp_path))
    target = tmp_path / "personal" / "x"
    said = cli._cannot_write(OSError(errno.EROFS, "Read-only file system", str(target)))
    assert said.startswith(f"cannot write {target}: the file system is read-only. Nothing is wrong with the command")
    assert "CARTOAGENT_WORKSPACE" in said and "cartoagent doctor" in said
    other = cli._cannot_write(PermissionError(errno.EACCES, "Permission denied", "/somewhere/else/file"))
    assert "permission was refused" in other and "CARTOAGENT_WORKSPACE" not in other
    assert cli._cannot_write(FileNotFoundError(errno.ENOENT, "No such file", "/x")) is None


def test_the_error_reaches_the_user_as_exit_4(monkeypatch):
    from cartoagent.commands import doctor

    def boom(args):
        raise OSError(errno.EROFS, "Read-only file system", "/net/ro/personal/x")
    monkeypatch.setattr(doctor, "cmd_doctor", boom)
    code, payload = cli.invoke(["doctor", "--offline"])
    assert code == 4 and payload["error"] == "CannotWrite" and "read-only" in payload["message"]


def test_no_pages_is_an_option_and_lasts_one_command(monkeypatch):
    monkeypatch.delenv("CARTOAGENT_PAGES", raising=False)
    seen = {}
    from cartoagent.commands import doctor
    monkeypatch.setattr(doctor, "cmd_doctor", lambda args: seen.update(pages=os.environ.get("CARTOAGENT_PAGES")) or {})
    code, _ = cli.invoke(["--no-pages", "doctor", "--offline"])
    assert code == 0 and seen["pages"] == "off" and "CARTOAGENT_PAGES" not in os.environ


def test_doctor_says_when_a_folder_cannot_be_written(tmp_path):
    from cartoagent.commands import doctor
    assert doctor._can_write(tmp_path) == (True, None)
    assert doctor._can_write(tmp_path / "not" / "there" / "yet") == (True, None)
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        if os.access(locked, os.W_OK):      # running as root: nothing is refused
            return
        ok, why = doctor._can_write(locked)
        assert ok is False and why
    finally:
        locked.chmod(0o700)


