import logging
from pathlib import Path
import subprocess
import tempfile

import pytest

from backend.app.gpg_decrypt import KmyDecryptError, decode_kmy, detect_source


def test_xml_passes_through_and_pgp_uses_stdin_stdout(monkeypatch):
    xml_data = b"\xef\xbb\xbf<?xml version='1.0'?><KMYMONEY/>"
    assert decode_kmy(xml_data) == (xml_data, "xml")
    calls = {}

    def fake_run(cmd, **kw):
        calls["cmd"], calls["kw"] = cmd, kw
        return subprocess.CompletedProcess(cmd, 0, stdout=b"<KMYMONEY/>", stderr=b"")

    monkeypatch.setattr(subprocess, "run", fake_run)
    out, fmt = decode_kmy(b"\xc1\xc0\x01secret")
    assert (out, fmt) == (b"<KMYMONEY/>", "pgp")
    assert calls["cmd"] == ["gpg", "--quiet", "--decrypt"]
    assert calls["kw"]["input"] == b"\xc1\xc0\x01secret"
    assert calls["kw"].get("shell", False) is False
    assert calls["kw"]["stdout"] == subprocess.PIPE
    assert calls["kw"]["stderr"] == subprocess.PIPE


def test_decrypt_error_is_generic_and_never_includes_stderr(monkeypatch, caplog):
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **k: subprocess.CompletedProcess(
            a[0], 2, b"secret-stdout", b"secret-payload"
        ),
    )
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(KmyDecryptError) as e:
            decode_kmy(b"\xc1\xc0\x01")
    assert "secret-payload" not in str(e.value)
    assert "secret-stdout" not in str(e.value)
    assert "pinentry" in str(e.value)
    assert ".kmy" in str(e.value)
    assert "secret-payload" not in caplog.text
    assert "secret-stdout" not in caplog.text


def test_detect_source_recognizes_kmy_xml_and_defaults_to_pgp():
    assert detect_source(b"<KMYMONEY/>") == "xml"
    assert detect_source(b"  \n<KMYMONEY><ACCOUNTS/></KMYMONEY>") == "xml"
    assert detect_source(b"\xef\xbb\xbf<?xml version='1.0'?><KMYMONEY/>") == "xml"
    assert detect_source(b" \n\xef\xbb\xbf\t<?xml version='1.0'?>\n<KMYMONEY/>") == "xml"
    assert detect_source(b"<?xml version='1.0'?><NOTKMYMONEY/>") == "pgp"
    assert detect_source(b"<NOTKMYMONEY/>") == "pgp"
    assert detect_source(b"<KMYMONEY_OTHER/>") == "pgp"
    assert detect_source(b"\xc1\xc0\x01secret") == "pgp"
    assert detect_source(b"-----BEGIN PGP MESSAGE-----") == "pgp"
    assert detect_source(b"") == "pgp"


def test_detect_source_recognizes_kmymoney_file_root_and_real_header():
    real_header = (
        b'<?xml version="1.0" encoding="UTF-8"?>\n'
        b"<!DOCTYPE KMYMONEY-FILE>\n"
        b"<KMYMONEY-FILE><ACCOUNTS/><TRANSACTIONS/></KMYMONEY-FILE>"
    )
    assert detect_source(real_header) == "xml"
    assert decode_kmy(real_header) == (real_header, "xml")

    assert detect_source(b"<KMYMONEY-FILE/>") == "xml"
    assert detect_source(b"  \n<KMYMONEY-FILE><ACCOUNTS/></KMYMONEY-FILE>") == "xml"
    assert detect_source(b"\xef\xbb\xbf<?xml version='1.0'?><KMYMONEY-FILE/>") == "xml"
    assert detect_source(b"<?xml version='1.0'?><KMYMONEY-FILE/>") == "xml"
    assert detect_source(b"<KMYMONEY-FILE_OTHER/>") == "pgp"
    assert detect_source(b"<?xml version='1.0'?><!DOCTYPE foo><foo/>") == "pgp"
    assert detect_source(b"<KMYMONEY-FILE-EXTRA/>") == "pgp"


def test_xml_passes_through_unchanged_with_whitespace_and_bom():
    xml_data = b"\xef\xbb\xbf  <?xml version='1.0'?>\n<KMYMONEY/>"
    assert decode_kmy(xml_data) == (xml_data, "xml")


def test_pgp_subprocess_uses_timeout_and_allowlisted_environment(monkeypatch):
    for key, value in {
        "DISPLAY": ":99",
        "WAYLAND_DISPLAY": "wayland-1",
        "XDG_RUNTIME_DIR": "/run/user/1000",
        "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1000/bus",
        "GPG_TTY": "/dev/pts/3",
        "GPG_AGENT_INFO": "/run/user/1000/gnupg/S.gpg-agent:123:1",
        "PATH": "/usr/bin:/bin",
        "HOME": "/home/tester",
        "UNRELATED_SECRET_TOKEN": "do-not-pass",
    }.items():
        monkeypatch.setenv(key, value)
    calls = {}

    def fake_run(cmd, **kw):
        calls["kw"] = kw
        return subprocess.CompletedProcess(cmd, 0, stdout=b"<KMYMONEY/>", stderr=b"")

    monkeypatch.setattr(subprocess, "run", fake_run)
    decode_kmy(b"\xc1\xc0\x01secret", timeout_s=7.5)
    assert calls["kw"]["timeout"] == 7.5
    env = calls["kw"]["env"]
    assert env == {
        "DISPLAY": ":99",
        "WAYLAND_DISPLAY": "wayland-1",
        "XDG_RUNTIME_DIR": "/run/user/1000",
        "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1000/bus",
        "GPG_TTY": "/dev/pts/3",
        "GPG_AGENT_INFO": "/run/user/1000/gnupg/S.gpg-agent:123:1",
        "PATH": "/usr/bin:/bin",
        "HOME": "/home/tester",
    }


def test_pgp_timeout_raises_generic_error_without_secrets(monkeypatch):
    def timeout_run(cmd, **kw):
        raise subprocess.TimeoutExpired(
            cmd, kw["timeout"], output=b"secret-timeout-out", stderr=b"secret-timeout-err"
        )

    monkeypatch.setattr(subprocess, "run", timeout_run)
    with pytest.raises(KmyDecryptError) as e:
        decode_kmy(b"\xc1\xc0\x01secret", timeout_s=1.0)
    message = str(e.value)
    assert "secret" not in message
    assert "pinentry" in message
    assert ".kmy" in message
    assert e.value.__suppress_context__ is True


def test_gpg_os_error_raises_generic_error(monkeypatch):
    def missing_gpg(*a, **k):
        raise FileNotFoundError("gpg missing secret-path")

    monkeypatch.setattr(subprocess, "run", missing_gpg)
    with pytest.raises(KmyDecryptError) as e:
        decode_kmy(b"\xc1\xc0\x01secret")
    message = str(e.value)
    assert "secret" not in message
    assert "pinentry" in message
    assert ".kmy" in message


def test_decrypted_result_must_be_kmy_xml(monkeypatch):
    for decrypted in (b"not xml secret-payload", b"<OTHER>secret-payload</OTHER>", b""):
        monkeypatch.setattr(
            subprocess,
            "run",
            lambda *a, _out=decrypted, **k: subprocess.CompletedProcess(
                a[0], 0, stdout=_out, stderr=b"secret-stderr"
            ),
        )
        with pytest.raises(KmyDecryptError) as e:
            decode_kmy(b"\xc1\xc0\x01secret")
        assert "secret" not in str(e.value)
        assert "pinentry" in str(e.value)


def test_rejects_xml_like_but_not_kmy_without_invoking_gpg(monkeypatch):
    def forbidden(*a, **k):
        raise AssertionError("gpg must not be invoked for non-KMyMoney XML")

    monkeypatch.setattr(subprocess, "run", forbidden)
    for payload in (
        b"<?xml version='1.0'?><NOTKMYMONEY/>",
        b"  <html><body>secret</body></html>",
        b"<KMYMONEY_OTHER><KMYMONEY/></KMYMONEY_OTHER>",
    ):
        with pytest.raises(KmyDecryptError) as e:
            decode_kmy(payload)
        assert "secret" not in str(e.value)


def test_rejects_empty_and_oversized_inputs_without_invoking_gpg(monkeypatch):
    def forbidden(*a, **k):
        raise AssertionError("gpg must not be invoked for invalid input size")

    monkeypatch.setattr(subprocess, "run", forbidden)
    with pytest.raises(KmyDecryptError):
        decode_kmy(b"")
    with pytest.raises(KmyDecryptError) as e:
        decode_kmy(bytes(128 * 1024 * 1024 + 1))
    assert "128" in str(e.value)


def test_pgp_path_never_writes_disk_or_temp_files(monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError("PGP decode must not touch disk or temp files")

    monkeypatch.setattr(Path, "write_bytes", boom)
    monkeypatch.setattr(Path, "write_text", boom)
    monkeypatch.setattr(tempfile, "NamedTemporaryFile", boom)
    monkeypatch.setattr(tempfile, "mkstemp", boom)
    monkeypatch.setattr(tempfile, "TemporaryFile", boom)
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **k: subprocess.CompletedProcess(
            a[0], 0, stdout=b"<KMYMONEY/>", stderr=b""
        ),
    )
    assert decode_kmy(b"\xc1\xc0\x01secret") == (b"<KMYMONEY/>", "pgp")
