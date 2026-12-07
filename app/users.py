import json
import os
import re
import secrets
import shutil
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

from auth import hash_password, verify_password

USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{1,30}[a-z0-9]$")
MIN_PASSWORD_LEN = 6
MAX_PASSWORD_LEN = 256

LIBRARY_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS books (
    id TEXT PRIMARY KEY,
    goodreads_id TEXT,
    title TEXT NOT NULL,
    original_title TEXT,
    author TEXT NOT NULL,
    additional_authors TEXT,
    author_country TEXT,
    author_country_code TEXT,
    author_gender TEXT,
    language TEXT,
    language_source TEXT,
    isbn TEXT,
    isbn13 TEXT,
    publisher TEXT,
    binding TEXT,
    platform TEXT,
    shelf TEXT NOT NULL,
    custom_shelves TEXT,
    my_rating INTEGER DEFAULT 0,
    decimal_rating REAL,
    average_rating REAL,
    rating_delta REAL,
    pages INTEGER,
    year_published INTEGER,
    original_pub_year INTEGER,
    date_read TEXT,
    date_added TEXT,
    date_started TEXT,
    read_count INTEGER DEFAULT 0,
    my_review TEXT,
    private_notes TEXT,
    synopsis TEXT,
    primary_genre TEXT,
    genres TEXT,
    is_fiction INTEGER,
    cover_path TEXT,
    kobo_percent_read REAL,
    reading_seconds INTEGER DEFAULT 0,
    pages_per_hour REAL,
    highlight_count INTEGER DEFAULT 0,
    note_count INTEGER DEFAULT 0,
    highlight_density REAL DEFAULT 0,
    sources TEXT,
    hc_book_id INTEGER,
    hc_slug TEXT,
    hc_rating REAL,
    hc_ratings_count INTEGER DEFAULT 0,
    hc_user_book_id INTEGER,
    hc_user_rating REAL,
    hc_user_status TEXT,
    hc_moods TEXT,
    ol_rating REAL,
    ol_ratings_count INTEGER DEFAULT 0,
    gb_rating REAL,
    gb_ratings_count INTEGER DEFAULT 0,
    consensus_rating REAL,
    progress_count INTEGER DEFAULT 0,
    series_name TEXT,
    series_position REAL,
    series_total INTEGER,
    series_catalog TEXT
);

CREATE TABLE IF NOT EXISTS highlights (
    id TEXT PRIMARY KEY,
    book_id TEXT NOT NULL REFERENCES books(id),
    source TEXT NOT NULL,
    quote TEXT NOT NULL,
    note TEXT,
    color TEXT,
    color_hex TEXT,
    chapter TEXT,
    page_number INTEGER,
    page_is_estimated INTEGER DEFAULT 0,
    book_progress REAL,
    created_at TEXT,
    source_url TEXT,
    is_favorite INTEGER DEFAULT 0,
    tags TEXT DEFAULT '[]',
    last_reviewed_at TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS app_meta (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS progress_updates (
    id TEXT PRIMARY KEY,
    book_id TEXT NOT NULL REFERENCES books(id),
    source TEXT NOT NULL,
    page INTEGER,
    percent INTEGER,
    note_text TEXT,
    created_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_books_shelf ON books(shelf);
CREATE INDEX IF NOT EXISTS idx_books_genre ON books(primary_genre);
CREATE INDEX IF NOT EXISTS idx_books_date_read ON books(date_read);
CREATE INDEX IF NOT EXISTS idx_hl_book ON highlights(book_id);
CREATE INDEX IF NOT EXISTS idx_hl_color ON highlights(color);
CREATE INDEX IF NOT EXISTS idx_hl_source ON highlights(source);
CREATE INDEX IF NOT EXISTS idx_prog_book ON progress_updates(book_id);

CREATE VIRTUAL TABLE IF NOT EXISTS highlights_fts USING fts5(
    highlight_id UNINDEXED,
    book_id UNINDEXED,
    book_title,
    author,
    quote,
    note,
    chapter
);
"""


def _now_utc_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def normalize_username(raw: str) -> str:
    return (raw or "").strip().lower()


def validate_username(raw: str) -> Tuple[str, Optional[str]]:
    u = normalize_username(raw)
    if not u:
        return "", "El nombre de usuario es obligatorio"
    if len(u) < 3 or len(u) > 32:
        return "", "El usuario debe tener entre 3 y 32 caracteres"
    if not USERNAME_RE.match(u):
        return "", "El usuario solo puede contener letras minúsculas, números, puntos, guiones y guion bajo"
    return u, None


def validate_password(password: str) -> Optional[str]:
    if not isinstance(password, str) or len(password) < MIN_PASSWORD_LEN:
        return f"La contraseña debe tener al menos {MIN_PASSWORD_LEN} caracteres"
    if len(password) > MAX_PASSWORD_LEN:
        return "La contraseña es demasiado larga"
    return None


def init_empty_library_db(db_path: str, owner_label: str = "") -> None:
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    if os.path.isfile(db_path) and os.path.getsize(db_path) > 0:
        return
    conn = sqlite3.connect(db_path, timeout=15.0)
    try:
        conn.execute("PRAGMA journal_mode=DELETE")
        conn.executescript(LIBRARY_SCHEMA_SQL)
        meta = {
            "generated_at": _now_utc_iso(),
            "user_library": True,
            "owner_label": owner_label,
        }
        conn.execute(
            "INSERT OR REPLACE INTO app_meta (key, value) VALUES (?, ?)",
            ("pipeline_meta", json.dumps(meta, ensure_ascii=False)),
        )
        conn.commit()
    finally:
        conn.close()


def get_library_stats(db_path: str) -> Dict[str, int]:
    if not db_path or not os.path.isfile(db_path):
        return {"books": 0, "read_books": 0, "highlights": 0}
    try:
        conn = sqlite3.connect(db_path, timeout=5.0)
        try:
            books = conn.execute("SELECT COUNT(*) FROM books").fetchone()[0]
            read_books = conn.execute("SELECT COUNT(*) FROM books WHERE shelf = 'read'").fetchone()[0]
            highlights = conn.execute("SELECT COUNT(*) FROM highlights").fetchone()[0]
            return {"books": int(books), "read_books": int(read_books), "highlights": int(highlights)}
        finally:
            conn.close()
    except Exception:
        return {"books": 0, "read_books": 0, "highlights": 0}


def _row_to_user(row, include_secret: bool = False) -> Optional[Dict]:
    if row is None:
        return None
    d = {
        "id": row["id"],
        "username": row["username"],
        "display_name": row["display_name"] or row["username"],
        "role": row["role"],
        "is_active": bool(row["is_active"]),
        "is_primary": bool(row["is_primary"]),
        "library_public": bool(row["library_public"]),
        "token_version": int(row["token_version"] or 1),
        "created_at": row["created_at"] or "",
        "last_login_at": row["last_login_at"] or "",
    }
    if include_secret:
        d["password_hash"] = row["password_hash"]
    return d


def _invite_status(inv: Dict) -> str:
    if inv.get("revoked"):
        return "revoked"
    exp = (inv.get("expires_at") or "").strip()
    if exp:
        try:
            exp_dt = datetime.fromisoformat(exp.replace("Z", "+00:00"))
            if exp_dt.tzinfo is None:
                exp_dt = exp_dt.replace(tzinfo=timezone.utc)
            if exp_dt <= datetime.now(timezone.utc):
                return "expired"
        except Exception:
            pass
    max_uses = int(inv.get("max_uses") or 0)
    uses = int(inv.get("uses_count") or 0)
    if max_uses > 0 and uses >= max_uses:
        return "exhausted"
    return "active"


def _row_to_invite(row) -> Optional[Dict]:
    if row is None:
        return None
    d = {
        "code": row["code"],
        "label": row["label"] or "",
        "role": row["role"] or "user",
        "max_uses": int(row["max_uses"] if row["max_uses"] is not None else 1),
        "uses_count": int(row["uses_count"] or 0),
        "expires_at": row["expires_at"] or "",
        "revoked": bool(row["revoked"]),
        "created_by": row["created_by"] or "",
        "created_at": row["created_at"] or "",
    }
    d["status"] = _invite_status(d)
    return d


class UserStore:
    def __init__(self, db_path: str, data_dir: str, users_data_dir: Optional[str] = None):
        self.db_path = db_path
        self.data_dir = data_dir
        self.users_data_dir = users_data_dir or os.path.join(data_dir, "users")
        self._lock = threading.Lock()
        self._initialized = False

    def configure(self, db_path: str, data_dir: str, users_data_dir: Optional[str] = None):
        with self._lock:
            self.db_path = db_path
            self.data_dir = data_dir
            self.users_data_dir = users_data_dir or os.path.join(data_dir, "users")
            self._initialized = False

    def _connect(self, create_if_missing: bool = True) -> Optional[sqlite3.Connection]:
        if not create_if_missing and not os.path.isfile(self.db_path):
            return None
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        conn = sqlite3.connect(self.db_path, timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=15000")
        if not self._initialized:
            with self._lock:
                if not self._initialized:
                    try:
                        mode_row = conn.execute("PRAGMA journal_mode").fetchone()
                        if mode_row and str(mode_row[0]).lower() == "wal":
                            conn.execute("PRAGMA journal_mode=DELETE")
                    except Exception:
                        pass
                    conn.executescript("""
                        CREATE TABLE IF NOT EXISTS users (
                            id TEXT PRIMARY KEY,
                            username TEXT UNIQUE NOT NULL,
                            display_name TEXT NOT NULL,
                            password_hash TEXT NOT NULL,
                            role TEXT NOT NULL DEFAULT 'user',
                            is_active INTEGER NOT NULL DEFAULT 1,
                            is_primary INTEGER NOT NULL DEFAULT 0,
                            library_public INTEGER NOT NULL DEFAULT 0,
                            token_version INTEGER NOT NULL DEFAULT 1,
                            created_at TEXT NOT NULL,
                            last_login_at TEXT DEFAULT ''
                        );

                        CREATE TABLE IF NOT EXISTS invitations (
                            code TEXT PRIMARY KEY,
                            label TEXT DEFAULT '',
                            role TEXT NOT NULL DEFAULT 'user',
                            max_uses INTEGER NOT NULL DEFAULT 1,
                            uses_count INTEGER NOT NULL DEFAULT 0,
                            expires_at TEXT DEFAULT '',
                            revoked INTEGER NOT NULL DEFAULT 0,
                            created_by TEXT NOT NULL DEFAULT '',
                            created_at TEXT NOT NULL
                        );

                        CREATE TABLE IF NOT EXISTS invitation_redemptions (
                            id TEXT PRIMARY KEY,
                            code TEXT NOT NULL,
                            user_id TEXT NOT NULL,
                            redeemed_at TEXT NOT NULL
                        );

                        CREATE TABLE IF NOT EXISTS store_meta (
                            key TEXT PRIMARY KEY,
                            value TEXT
                        );

                        CREATE INDEX IF NOT EXISTS idx_users_username ON users(username);
                        CREATE INDEX IF NOT EXISTS idx_redemptions_code ON invitation_redemptions(code);
                    """)
                    conn.commit()
                    self._initialized = True
        return conn

    def get_or_create_session_secret(self) -> str:
        conn = self._connect(create_if_missing=False)
        if conn is None:
            return ""
        try:
            row = conn.execute("SELECT value FROM store_meta WHERE key = 'session_secret'").fetchone()
            if row and row["value"]:
                return row["value"]
            sec = secrets.token_hex(32)
            conn.execute(
                "INSERT OR REPLACE INTO store_meta (key, value) VALUES ('session_secret', ?)",
                (sec,),
            )
            conn.commit()
            return sec
        finally:
            conn.close()

    def ensure_session_secret(self) -> str:
        conn = self._connect(create_if_missing=True)
        try:
            row = conn.execute("SELECT value FROM store_meta WHERE key = 'session_secret'").fetchone()
            if row and row["value"]:
                return row["value"]
            sec = secrets.token_hex(32)
            conn.execute(
                "INSERT OR REPLACE INTO store_meta (key, value) VALUES ('session_secret', ?)",
                (sec,),
            )
            conn.commit()
            return sec
        finally:
            conn.close()

    def count_users(self) -> int:
        conn = self._connect(create_if_missing=False)
        if conn is None:
            return 0
        try:
            return int(conn.execute("SELECT COUNT(*) FROM users").fetchone()[0])
        except Exception:
            return 0
        finally:
            conn.close()

    def has_users(self) -> bool:
        return self.count_users() > 0

    def has_admin(self) -> bool:
        conn = self._connect(create_if_missing=False)
        if conn is None:
            return False
        try:
            row = conn.execute(
                "SELECT 1 FROM users WHERE role = 'admin' AND is_active = 1 LIMIT 1"
            ).fetchone()
            return row is not None
        except Exception:
            return False
        finally:
            conn.close()

    def get_user_by_id(self, user_id: str) -> Optional[Dict]:
        if not user_id:
            return None
        conn = self._connect(create_if_missing=False)
        if conn is None:
            return None
        try:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            return _row_to_user(row)
        finally:
            conn.close()

    def get_user_by_username(self, username: str) -> Optional[Dict]:
        u = normalize_username(username)
        if not u:
            return None
        conn = self._connect(create_if_missing=False)
        if conn is None:
            return None
        try:
            row = conn.execute("SELECT * FROM users WHERE username = ?", (u,)).fetchone()
            return _row_to_user(row)
        finally:
            conn.close()

    def get_primary_user(self) -> Optional[Dict]:
        conn = self._connect(create_if_missing=False)
        if conn is None:
            return None
        try:
            row = conn.execute("SELECT * FROM users WHERE is_primary = 1 LIMIT 1").fetchone()
            return _row_to_user(row)
        finally:
            conn.close()

    def list_public_libraries(self) -> List[Dict]:
        conn = self._connect(create_if_missing=False)
        if conn is None:
            return []
        try:
            rows = conn.execute("""
                SELECT * FROM users
                WHERE is_active = 1 AND library_public = 1
                ORDER BY is_primary DESC, display_name COLLATE NOCASE ASC
            """).fetchall()
            out = []
            for r in rows:
                u = _row_to_user(r)
                out.append({
                    "id": u["id"],
                    "username": u["username"],
                    "display_name": u["display_name"],
                    "is_primary": u["is_primary"],
                })
            return out
        finally:
            conn.close()

    def list_users(self, include_stats: bool = True) -> List[Dict]:
        conn = self._connect(create_if_missing=False)
        if conn is None:
            return []
        try:
            rows = conn.execute("""
                SELECT * FROM users
                ORDER BY is_primary DESC, CASE WHEN role='admin' THEN 0 ELSE 1 END, created_at ASC
            """).fetchall()
            users = [_row_to_user(r) for r in rows]
        finally:
            conn.close()
        if include_stats:
            for u in users:
                st = self.resolve_storage(u)
                u["stats"] = get_library_stats(st["db_path"])
        return users

    def resolve_storage(self, user: Optional[Dict]) -> Dict:
        if user is None or user.get("is_primary"):
            return {
                "db_path": os.path.join(self.data_dir, "library.db"),
                "manual_edits_path": os.path.join(self.data_dir, "manual_edits.json"),
                "highlight_meta_path": os.path.join(self.data_dir, "highlight_meta.json"),
                "sync_vault": True,
                "is_primary": True,
                "user_id": user["id"] if user else None,
            }
        uid = user["id"]
        udir = os.path.join(self.users_data_dir, uid)
        db_path = os.path.join(udir, "library.db")
        if not os.path.isfile(db_path):
            init_empty_library_db(db_path, owner_label=user.get("display_name") or user.get("username") or "")
        return {
            "db_path": db_path,
            "manual_edits_path": os.path.join(udir, "manual_edits.json"),
            "highlight_meta_path": os.path.join(udir, "highlight_meta.json"),
            "sync_vault": False,
            "is_primary": False,
            "user_id": uid,
        }

    def create_user(
        self,
        username: str,
        password: str,
        *,
        display_name: str = "",
        role: str = "user",
        is_primary: bool = False,
        library_public: bool = False,
    ) -> Tuple[Optional[Dict], Optional[str]]:
        uname, err = validate_username(username)
        if err:
            return None, err
        perr = validate_password(password)
        if perr:
            return None, perr
        if role not in ("admin", "user"):
            return None, "Rol inválido"
        dname = (display_name or "").strip()[:80] or uname
        uid = f"usr_{secrets.token_hex(8)}"
        pw_hash = hash_password(password)
        now = _now_utc_iso()

        conn = self._connect(create_if_missing=True)
        try:
            conn.execute("BEGIN IMMEDIATE")
            exists = conn.execute("SELECT 1 FROM users WHERE username = ?", (uname,)).fetchone()
            if exists:
                conn.rollback()
                return None, "Ese nombre de usuario ya existe"
            if is_primary:
                has_prim = conn.execute("SELECT 1 FROM users WHERE is_primary = 1").fetchone()
                if has_prim:
                    is_primary = False
            conn.execute(
                """
                INSERT INTO users (
                    id, username, display_name, password_hash, role,
                    is_active, is_primary, library_public, token_version, created_at, last_login_at
                ) VALUES (?, ?, ?, ?, ?, 1, ?, ?, 1, ?, '')
                """,
                (uid, uname, dname, pw_hash, role, 1 if is_primary else 0, 1 if library_public else 0, now),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
            user = _row_to_user(row)
        except sqlite3.IntegrityError:
            try:
                conn.rollback()
            except Exception:
                pass
            return None, "Ese nombre de usuario ya existe"
        finally:
            conn.close()

        if user and not user["is_primary"]:
            self.resolve_storage(user)
        self.ensure_session_secret()
        return user, None

    def bootstrap_primary_admin(
        self,
        username: str,
        password: str,
        display_name: str = "",
        library_public: bool = True,
    ) -> Tuple[Optional[Dict], Optional[str]]:
        if self.has_admin():
            return None, "Ya existe una cuenta de administrador configurada"
        return self.create_user(
            username,
            password,
            display_name=display_name or username,
            role="admin",
            is_primary=True,
            library_public=library_public,
        )

    def authenticate_user(self, username: str, password: str) -> Optional[Dict]:
        uname = normalize_username(username)
        if not uname or not isinstance(password, str) or not password:
            return None
        conn = self._connect(create_if_missing=False)
        if conn is None:
            return None
        try:
            row = conn.execute("SELECT * FROM users WHERE username = ?", (uname,)).fetchone()
            if not row or not row["is_active"]:
                return None
            if not verify_password(password, row["password_hash"]):
                return None
            now = _now_utc_iso()
            conn.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (now, row["id"]))
            conn.commit()
            updated = conn.execute("SELECT * FROM users WHERE id = ?", (row["id"],)).fetchone()
            return _row_to_user(updated)
        finally:
            conn.close()

    def verify_user_password(self, user_id: str, password: str) -> bool:
        if not user_id or not password:
            return False
        conn = self._connect(create_if_missing=False)
        if conn is None:
            return False
        try:
            row = conn.execute("SELECT password_hash, is_active FROM users WHERE id = ?", (user_id,)).fetchone()
            if not row or not row["is_active"]:
                return False
            return verify_password(password, row["password_hash"])
        finally:
            conn.close()

    def update_user(
        self,
        user_id: str,
        *,
        display_name=None,
        role=None,
        is_active=None,
        library_public=None,
        password=None,
    ) -> Tuple[Optional[Dict], Optional[str]]:
        conn = self._connect(create_if_missing=False)
        if conn is None:
            return None, "Usuario no encontrado"
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            if not row:
                conn.rollback()
                return None, "Usuario no encontrado"

            cur = _row_to_user(row)
            sets = []
            params = []
            bump_tv = False

            if display_name is not None:
                dn = str(display_name).strip()[:80]
                if not dn:
                    conn.rollback()
                    return None, "El nombre visible no puede estar vacío"
                sets.append("display_name = ?")
                params.append(dn)

            if role is not None:
                if role not in ("admin", "user"):
                    conn.rollback()
                    return None, "Rol inválido"
                if cur["is_primary"] and role != "admin":
                    conn.rollback()
                    return None, "El propietario principal debe mantener el rol de administrador"
                if cur["role"] == "admin" and role != "admin":
                    other_admins = conn.execute(
                        "SELECT COUNT(*) FROM users WHERE role = 'admin' AND is_active = 1 AND id != ?",
                        (user_id,),
                    ).fetchone()[0]
                    if other_admins < 1:
                        conn.rollback()
                        return None, "Debe haber al menos un administrador activo"
                sets.append("role = ?")
                params.append(role)
                if role != cur["role"]:
                    bump_tv = True

            if is_active is not None:
                new_active = bool(is_active)
                if not new_active:
                    if cur["is_primary"]:
                        conn.rollback()
                        return None, "No se puede desactivar el propietario principal"
                    if cur["role"] == "admin":
                        other_admins = conn.execute(
                            "SELECT COUNT(*) FROM users WHERE role = 'admin' AND is_active = 1 AND id != ?",
                            (user_id,),
                        ).fetchone()[0]
                        if other_admins < 1:
                            conn.rollback()
                            return None, "Debe haber al menos un administrador activo"
                    bump_tv = True
                sets.append("is_active = ?")
                params.append(1 if new_active else 0)

            if library_public is not None:
                sets.append("library_public = ?")
                params.append(1 if bool(library_public) else 0)

            if password is not None:
                perr = validate_password(password)
                if perr:
                    conn.rollback()
                    return None, perr
                sets.append("password_hash = ?")
                params.append(hash_password(password))
                bump_tv = True

            if not sets:
                conn.rollback()
                return cur, None

            if bump_tv:
                sets.append("token_version = token_version + 1")

            params.append(user_id)
            conn.execute(f"UPDATE users SET {', '.join(sets)} WHERE id = ?", params)
            conn.commit()
            updated = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            return _row_to_user(updated), None
        finally:
            conn.close()

    def delete_user(self, user_id: str) -> Tuple[bool, Optional[str]]:
        conn = self._connect(create_if_missing=False)
        if conn is None:
            return False, "Usuario no encontrado"
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            if not row:
                conn.rollback()
                return False, "Usuario no encontrado"
            if row["is_primary"]:
                conn.rollback()
                return False, "No se puede eliminar la cuenta principal"
            if row["role"] == "admin":
                other_admins = conn.execute(
                    "SELECT COUNT(*) FROM users WHERE role = 'admin' AND is_active = 1 AND id != ?",
                    (user_id,),
                ).fetchone()[0]
                if other_admins < 1:
                    conn.rollback()
                    return False, "Debe quedar al menos un administrador activo"
            conn.execute("DELETE FROM invitation_redemptions WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
            conn.commit()
        finally:
            conn.close()

        # Remove isolated user storage directory safely
        try:
            base_real = os.path.realpath(self.users_data_dir)
            target_real = os.path.realpath(os.path.join(self.users_data_dir, user_id))
            if os.path.commonpath([base_real, target_real]) == base_real and target_real != base_real:
                if os.path.isdir(target_real):
                    shutil.rmtree(target_real, ignore_errors=True)
        except Exception:
            pass
        return True, None

    # --- Invitations ---

    def create_invitation(
        self,
        created_by: str,
        *,
        label: str = "",
        role: str = "user",
        max_uses: int = 1,
        expires_in_days: Optional[int] = 7,
    ) -> Tuple[Optional[Dict], Optional[str]]:
        if role not in ("user", "admin"):
            return None, "Rol de invitación inválido"
        try:
            mu = int(max_uses)
        except (TypeError, ValueError):
            return None, "Número de usos inválido"
        if mu < 0 or mu > 1000:
            return None, "Usos máximos debe estar entre 0 (ilimitado) y 1000"

        expires_at = ""
        if expires_in_days not in (None, "", 0, "0"):
            try:
                days = int(expires_in_days)
                if days < 1 or days > 3650:
                    return None, "Los días de validez deben estar entre 1 y 3650"
                exp_dt = datetime.now(timezone.utc) + timedelta(days=days)
                expires_at = exp_dt.replace(microsecond=0).isoformat().replace("+00:00", "Z")
            except (TypeError, ValueError):
                return None, "Caducidad inválida"

        code = secrets.token_urlsafe(9)
        now = _now_utc_iso()
        clean_label = (label or "").strip()[:100]

        conn = self._connect(create_if_missing=True)
        try:
            conn.execute(
                """
                INSERT INTO invitations (code, label, role, max_uses, uses_count, expires_at, revoked, created_by, created_at)
                VALUES (?, ?, ?, ?, 0, ?, 0, ?, ?)
                """,
                (code, clean_label, role, mu, expires_at, created_by or "admin", now),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM invitations WHERE code = ?", (code,)).fetchone()
            return _row_to_invite(row), None
        finally:
            conn.close()

    def list_invitations(self) -> List[Dict]:
        conn = self._connect(create_if_missing=False)
        if conn is None:
            return []
        try:
            rows = conn.execute("SELECT * FROM invitations ORDER BY created_at DESC").fetchall()
            red_rows = conn.execute("""
                SELECT r.code, r.redeemed_at, u.username, u.display_name
                FROM invitation_redemptions r
                LEFT JOIN users u ON u.id = r.user_id
                ORDER BY r.redeemed_at DESC
            """).fetchall()
            by_code: Dict[str, List[Dict]] = {}
            for rr in red_rows:
                by_code.setdefault(rr["code"], []).append({
                    "username": rr["username"] or "(eliminado)",
                    "display_name": rr["display_name"] or rr["username"] or "(eliminado)",
                    "redeemed_at": rr["redeemed_at"] or "",
                })
            out = []
            for r in rows:
                inv = _row_to_invite(r)
                inv["redemptions"] = by_code.get(inv["code"], [])
                out.append(inv)
            return out
        finally:
            conn.close()

    def validate_invitation(self, code: str) -> Tuple[Optional[Dict], Optional[str]]:
        clean = (code or "").strip()
        if not clean:
            return None, "Introduce un código de invitación"
        conn = self._connect(create_if_missing=False)
        if conn is None:
            return None, "Invitación no válida"
        try:
            row = conn.execute("SELECT * FROM invitations WHERE code = ?", (clean,)).fetchone()
            if not row:
                return None, "Invitación no válida"
            inv = _row_to_invite(row)
            st = inv["status"]
            if st == "revoked":
                return None, "Esta invitación ha sido revocada"
            if st == "expired":
                return None, "Esta invitación ha caducado"
            if st == "exhausted":
                return None, "Esta invitación ya alcanzó su límite de usos"
            return inv, None
        finally:
            conn.close()

    def revoke_invitation(self, code: str) -> bool:
        clean = (code or "").strip()
        if not clean:
            return False
        conn = self._connect(create_if_missing=False)
        if conn is None:
            return False
        try:
            cur = conn.execute("UPDATE invitations SET revoked = 1 WHERE code = ?", (clean,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()

    def delete_invitation(self, code: str) -> bool:
        clean = (code or "").strip()
        if not clean:
            return False
        conn = self._connect(create_if_missing=False)
        if conn is None:
            return False
        try:
            conn.execute("DELETE FROM invitation_redemptions WHERE code = ?", (clean,))
            cur = conn.execute("DELETE FROM invitations WHERE code = ?", (clean,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()

    def redeem_invitation(
        self,
        code: str,
        username: str,
        password: str,
        display_name: str = "",
    ) -> Tuple[Optional[Dict], Optional[str]]:
        clean_code = (code or "").strip()
        if not clean_code:
            return None, "Código de invitación obligatorio"
        uname, uerr = validate_username(username)
        if uerr:
            return None, uerr
        perr = validate_password(password)
        if perr:
            return None, perr
        dname = (display_name or "").strip()[:80] or uname
        uid = f"usr_{secrets.token_hex(8)}"
        pw_hash = hash_password(password)
        now = _now_utc_iso()

        conn = self._connect(create_if_missing=False)
        if conn is None:
            return None, "Invitación no válida"
        try:
            conn.execute("BEGIN IMMEDIATE")
            inv_row = conn.execute("SELECT * FROM invitations WHERE code = ?", (clean_code,)).fetchone()
            if not inv_row:
                conn.rollback()
                return None, "Invitación no válida"
            inv = _row_to_invite(inv_row)
            if inv["status"] == "revoked":
                conn.rollback()
                return None, "Esta invitación ha sido revocada"
            if inv["status"] == "expired":
                conn.rollback()
                return None, "Esta invitación ha caducado"
            if inv["status"] == "exhausted":
                conn.rollback()
                return None, "Esta invitación ya alcanzó su límite de usos"

            exists = conn.execute("SELECT 1 FROM users WHERE username = ?", (uname,)).fetchone()
            if exists:
                conn.rollback()
                return None, "Ese nombre de usuario ya está registrado"

            role = inv["role"] if inv["role"] in ("user", "admin") else "user"
            conn.execute(
                """
                INSERT INTO users (
                    id, username, display_name, password_hash, role,
                    is_active, is_primary, library_public, token_version, created_at, last_login_at
                ) VALUES (?, ?, ?, ?, ?, 1, 0, 0, 1, ?, ?)
                """,
                (uid, uname, dname, pw_hash, role, now, now),
            )
            conn.execute(
                "UPDATE invitations SET uses_count = uses_count + 1 WHERE code = ?",
                (clean_code,),
            )
            conn.execute(
                "INSERT INTO invitation_redemptions (id, code, user_id, redeemed_at) VALUES (?, ?, ?, ?)",
                (f"red_{secrets.token_hex(8)}", clean_code, uid, now),
            )
            conn.commit()
            user_row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
            user = _row_to_user(user_row)
        except sqlite3.IntegrityError:
            try:
                conn.rollback()
            except Exception:
                pass
            return None, "Ese nombre de usuario ya está registrado"
        finally:
            conn.close()

        if user:
            self.resolve_storage(user)
            self.ensure_session_secret()
        return user, None
