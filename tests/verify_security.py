import http.cookiejar
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER_PY = os.path.join(PROJECT_ROOT, "app", "server.py")
sys.path.insert(0, os.path.join(PROJECT_ROOT, "app"))
from server import hash_password, verify_password  # noqa: E402


def _pick_free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _start_server(extra_args=None, extra_env=None):
    port = _pick_free_port()
    env = os.environ.copy()
    if extra_env:
        env.update(extra_env)
    cmd = [sys.executable, SERVER_PY, "--port", str(port), "--no-browser"] + (extra_args or [])
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    base = f"http://127.0.0.1:{port}"
    for _ in range(30):
        try:
            with urllib.request.urlopen(base + "/api/auth/status", timeout=2) as r:
                if r.status == 200:
                    return proc, base
        except Exception:
            time.sleep(0.2)
    out, err = proc.communicate(timeout=2)
    raise RuntimeError(f"Server failed to start on {port}: {out!r} {err!r}")


def _stop_server(proc):
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except Exception:
        proc.kill()


def _req(opener, method, url, body=None, headers=None):
    hdrs = dict(headers or {})
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with opener.open(req, timeout=30) as r:
            raw = r.read().decode("utf-8", errors="replace")
            return r.status, dict(r.headers.items()), raw
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        return e.code, dict(e.headers.items()), raw


def test_password_hashing():
    print("1. Probando PBKDF2 hashing y verificación ...")
    h = hash_password("clave-secreta-123")
    assert h.startswith("pbkdf2_sha256$260000$")
    assert verify_password("clave-secreta-123", h)
    assert not verify_password("otra-clave", h)
    assert verify_password("plano", "plano")
    assert not verify_password("malo", "plano")
    print("   OK")


def test_strict_read_only_and_hardening():
    print("2. Probando --read-only, path traversal, CSRF y cabeceras de seguridad ...")
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tf:
        json.dump({}, tf)
        empty_sec = tf.name
    proc, base = _start_server(["--read-only"], {"BIBLIOTECA_SECRETS_PATH": empty_sec})
    try:
        opener = urllib.request.build_opener()
        st, hdrs, raw = _req(opener, "GET", base + "/api/auth/status")
        assert st == 200
        assert hdrs.get("X-Content-Type-Options") == "nosniff"
        assert hdrs.get("X-Frame-Options") == "DENY"
        assert hdrs.get("Referrer-Policy") == "no-referrer"
        auth = json.loads(raw)
        assert auth["read_only"] is True
        assert auth["can_read"] is True
        assert auth["can_write"] is False
        assert auth["admin_login_available"] is False

        # Reads work and strip private_notes
        st, _, raw = _req(opener, "GET", base + "/api/library")
        assert st == 200
        lib = json.loads(raw)
        assert len(lib["books"]) >= 1
        assert all((b.get("private_notes") or "") == "" for b in lib["books"])
        sample_id = lib["books"][0]["id"]

        # Admin GET endpoints blocked
        for ep in ("/api/pipeline/status", "/api/covers/status", "/api/hardcover/diff", "/api/zlibrary/status"):
            st, _, _ = _req(opener, "GET", base + ep)
            assert st == 403, f"Expected 403 on {ep}, got {st}"

        # Write endpoints blocked
        st, _, _ = _req(opener, "POST", base + "/api/pipeline/run", {})
        assert st == 403
        st, _, _ = _req(opener, "POST", base + "/api/hardcover/pull", {})
        assert st == 403
        st, _, _ = _req(opener, "POST", base + "/api/books/" + urllib.parse.quote(sample_id) + "/zlibrary/search", {})
        assert st == 403
        st, _, _ = _req(opener, "POST", base + "/api/books/" + urllib.parse.quote(sample_id) + "/zlibrary/download", {"confirmed": True, "zl_id": "1", "zl_hash": "abc"})
        assert st == 403
        st, _, _ = _req(opener, "PATCH", base + "/api/books/" + urllib.parse.quote(sample_id), {"platform": "Kobo"})
        assert st == 403
        st, _, _ = _req(opener, "DELETE", base + "/api/highlights/fake-id")
        assert st == 403

        # Path traversal blocked
        st, _, _ = _req(opener, "GET", base + "/static/../server.py")
        assert st in (403, 404), f"Unexpected status on static traversal: {st}"
        st, _, _ = _req(opener, "GET", base + "/assets/../config/secrets.json")
        assert st in (403, 404), f"Unexpected status on assets traversal: {st}"
        st, _, _ = _req(opener, "GET", base + "/static/%2e%2e/server.py")
        assert st == 403, f"Expected 403 on encoded traversal, got {st}"
        print("   OK")
    finally:
        _stop_server(proc)
        os.unlink(empty_sec)


def test_admin_and_viewer_passwords():
    print("3. Probando viewer_password_hash + admin_password_hash, cookies, CSRF y rate limit ...")
    admin_hash = hash_password("AdminPass!2026")
    viewer_hash = hash_password("Amigos!2026")
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tf:
        json.dump(
            {
                "admin_password_hash": admin_hash,
                "viewer_password_hash": viewer_hash,
            },
            tf,
        )
        sec_path = tf.name

    proc, base = _start_server([], {"BIBLIOTECA_SECRETS_PATH": sec_path})
    try:
        # Guest (unauthenticated) cannot read API or assets, but can load shell & auth status
        guest = urllib.request.build_opener()
        st, _, raw = _req(guest, "GET", base + "/api/auth/status")
        assert st == 200
        a = json.loads(raw)
        assert a["requires_login"] is True
        assert a["can_read"] is False
        assert a["can_write"] is False

        st, _, _ = _req(guest, "GET", base + "/")
        assert st == 200
        st, _, _ = _req(guest, "GET", base + "/api/library")
        assert st == 401
        st, _, _ = _req(guest, "GET", base + "/assets/covers/nonexistent.jpg")
        assert st == 401

        # Cross-origin login attempt blocked by CSRF check
        st, _, _ = _req(
            guest,
            "POST",
            base + "/api/auth/login",
            {"password": "AdminPass!2026"},
            headers={"Origin": "https://evil.example"},
        )
        assert st == 403

        # Viewer login -> can read, cannot write
        viewer_jar = http.cookiejar.CookieJar()
        viewer = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(viewer_jar))
        st, hdrs, raw = _req(viewer, "POST", base + "/api/auth/login", {"password": "Amigos!2026"})
        assert st == 200
        assert "HttpOnly" in hdrs.get("Set-Cookie", "")
        assert "SameSite=Lax" in hdrs.get("Set-Cookie", "")
        av = json.loads(raw)
        assert av["role"] == "viewer" and av["can_read"] is True and av["can_write"] is False

        st, _, raw = _req(viewer, "GET", base + "/api/library")
        assert st == 200
        lib = json.loads(raw)
        assert len(lib["books"]) >= 1
        sample_id = lib["books"][0]["id"]

        st, _, _ = _req(viewer, "GET", base + "/api/hardcover/diff")
        assert st == 403
        st, _, _ = _req(viewer, "PATCH", base + "/api/books/" + urllib.parse.quote(sample_id), {"platform": "Kobo"})
        assert st == 403

        # Admin login -> can read and access admin endpoints + write/delete
        admin_jar = http.cookiejar.CookieJar()
        admin = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(admin_jar))
        st, _, raw = _req(admin, "POST", base + "/api/auth/login", {"password": "AdminPass!2026"})
        assert st == 200
        aa = json.loads(raw)
        assert aa["role"] == "admin" and aa["can_read"] is True and aa["can_write"] is True

        st, _, _ = _req(admin, "GET", base + "/api/hardcover/diff")
        assert st == 200
        st, _, _ = _req(admin, "GET", base + "/api/pipeline/status")
        assert st == 200
        st, _, _ = _req(admin, "GET", base + "/api/zlibrary/status")
        assert st == 200

        # Z-Library download MUST reject missing explicit confirmation
        st, _, raw = _req(
            admin,
            "POST",
            base + "/api/books/" + urllib.parse.quote(sample_id) + "/zlibrary/download",
            {"zl_id": "1", "zl_hash": "abc"},
        )
        assert st == 400, f"Expected 400 without confirmed=true, got {st}: {raw}"
        assert json.loads(raw).get("code") == "confirmation_required"

        # Cross-origin write even with admin cookie is blocked by CSRF check
        st, _, _ = _req(
            admin,
            "POST",
            base + "/api/books/" + urllib.parse.quote(sample_id) + "/highlights",
            {"quote": "No debería crearse"},
            headers={"Origin": "https://evil.example"},
        )
        assert st == 403

        # Logout clears access
        st, _, raw = _req(admin, "POST", base + "/api/auth/logout", {})
        assert st == 200
        al = json.loads(raw)
        assert al["authenticated"] is False and al["can_read"] is False
        st, _, _ = _req(admin, "GET", base + "/api/library")
        assert st == 401

        # Rate limiting after 8 failed attempts from same X-Forwarded-For IP
        for i in range(8):
            st, _, _ = _req(
                guest,
                "POST",
                base + "/api/auth/login",
                {"password": f"wrong-{i}"},
                headers={"X-Forwarded-For": "203.0.113.55"},
            )
            assert st == 401, f"Attempt {i} expected 401, got {st}"
        st, hdrs, _ = _req(
            guest,
            "POST",
            base + "/api/auth/login",
            {"password": "AdminPass!2026"},
            headers={"X-Forwarded-For": "203.0.113.55"},
        )
        assert st == 429, f"Expected 429 rate limit, got {st}"
        assert int(hdrs.get("Retry-After", "0")) > 0
        print("   OK")
    finally:
        _stop_server(proc)
        os.unlink(sec_path)


if __name__ == "__main__":
    test_password_hashing()
    test_strict_read_only_and_hardening()
    test_admin_and_viewer_passwords()
    print("\nTODAS LAS PRUEBAS DE SEGURIDAD PASARON CON EXITO.")
