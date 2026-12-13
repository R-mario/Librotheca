"""Small HTTP fixture. Never exercise writes on a developer's real library."""
import http.cookiejar
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def session():
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def setup_owner(opener, base):
    req = urllib.request.Request(
        base + "/api/auth/setup-admin",
        data=json.dumps({"username": "owner", "password": "owner-test-2026"}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with opener.open(req, timeout=10) as response:
        return json.load(response)


class TestServer:
    __test__ = False

    def __init__(self, *, args=(), env=None, copy_db=False, sample=False):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name)
        db_path = self.path / "library.db"
        if copy_db:
            source = sqlite3.connect((ROOT / "data/library.db").as_uri() + "?mode=ro", uri=True)
            dest = sqlite3.connect(db_path)
            try:
                source.backup(dest)
            finally:
                dest.close()
                source.close()
        if sample:
            from users import init_empty_library_db
            init_empty_library_db(str(db_path))
            conn = sqlite3.connect(db_path)
            conn.execute("INSERT INTO books(id,title,author,shelf,private_notes) VALUES(?,?,?,?,?)",
                         ("test:1", "Libro de prueba", "Autora", "read", "Nota privada"))
            conn.commit()
            conn.close()
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        self.base = f"http://127.0.0.1:{port}"
        isolated = {k: v for k, v in os.environ.items() if not k.startswith("BIBLIOTECA_")}
        isolated.update(BIBLIOTECA_DATA_DIR=self.temp.name, BIBLIOTECA_SECRETS_PATH=str(self.path / "secrets.json"))
        isolated.update(env or {})
        self.env = isolated
        command = [sys.executable, str(ROOT / "app/server.py"), "--host", "127.0.0.1", "--port", str(port),
                   "--no-browser", *args]
        self.proc = subprocess.Popen(command, env=isolated, stdout=subprocess.DEVNULL)
        for _ in range(100):
            if self.proc.poll() is not None:
                break
            try:
                with urllib.request.urlopen(self.base + "/api/auth/status", timeout=1) as r:
                    if r.status == 200:
                        return
            except OSError:
                time.sleep(0.06)
        self.close()
        raise RuntimeError("Test server failed to start")

    def close(self):
        self.proc.terminate()
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.temp.cleanup()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
