import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from collections import defaultdict

SESSION_COOKIE_NAME = (os.environ.get("BIBLIOTECA_SESSION_COOKIE") or "").strip() or "ml_session"
SESSION_TTL_SECONDS = 30 * 24 * 3600
LOGIN_RATE_WINDOW_SECONDS = 300
LOGIN_RATE_MAX_FAILURES = 8
PBKDF2_ITERATIONS = 260000


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("ascii"),
        PBKDF2_ITERATIONS,
    ).hex()
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt}${dk}"


def verify_password(candidate: str, stored: str) -> bool:
    if not isinstance(candidate, str) or not candidate or not stored:
        return False
    if stored.startswith("pbkdf2_sha256$"):
        parts = stored.split("$")
        if len(parts) != 4:
            return False
        _, iters_s, salt, expected_hex = parts
        try:
            iters = int(iters_s)
            if iters < 10000:
                return False
        except ValueError:
            return False
        dk = hashlib.pbkdf2_hmac(
            "sha256",
            candidate.encode("utf-8"),
            salt.encode("ascii"),
            iters,
        ).hex()
        return hmac.compare_digest(dk, expected_hex)
    return hmac.compare_digest(candidate.encode("utf-8"), stored.encode("utf-8"))


class AuthManager:
    def __init__(self):
        self.strict_read_only = False
        self.open_registration = False
        self.admin_secret = ""
        self.viewer_secret = ""
        self.explicit_session_secret = ""
        self.session_key = secrets.token_bytes(32)
        self._has_stable_key = False
        self._key_lock = threading.Lock()
        self.config_ver = "open"
        self.user_store = None
        self._rate_lock = threading.Lock()
        self._failures = defaultdict(list)

    def bind_user_store(self, user_store):
        self.user_store = user_store
        self.refresh_session_key()

    def refresh_session_key(self):
        with self._key_lock:
            if self.explicit_session_secret:
                self.session_key = hashlib.sha256(
                    b"ml-sess-v1:" + self.explicit_session_secret.encode("utf-8")
                ).digest()
                self._has_stable_key = True
                return
            store_sec = ""
            store_err = False
            if self.user_store is not None:
                try:
                    store_sec = self.user_store.get_or_create_session_secret()
                except Exception:
                    store_sec = ""
                    store_err = True
            if store_sec:
                self.session_key = hashlib.sha256(b"ml-sess-v2:" + store_sec.encode("utf-8")).digest()
                self._has_stable_key = True
            elif store_err and self._has_stable_key:
                # Never replace a valid session key with random bytes on transient SQLite error
                return
            elif self.admin_secret or self.viewer_secret:
                seed = f"{self.admin_secret}\0{self.viewer_secret}".encode("utf-8")
                self.session_key = hashlib.sha256(b"ml-sess-v1:" + seed).digest()
                self._has_stable_key = True
            elif not self._has_stable_key:
                self.session_key = secrets.token_bytes(32)

    def configure(
        self,
        *,
        strict_read_only: bool = False,
        admin_secret: str = "",
        viewer_secret: str = "",
        session_secret: str = "",
        open_registration: bool = False,
    ):
        self.strict_read_only = bool(strict_read_only)
        self.open_registration = bool(open_registration) and not self.strict_read_only
        self.admin_secret = "" if self.strict_read_only else (admin_secret or "").strip()
        self.viewer_secret = (viewer_secret or "").strip()
        self.explicit_session_secret = (session_secret or "").strip()
        ver_src = f"{int(self.strict_read_only)}|{self.admin_secret}|{self.viewer_secret}".encode("utf-8")
        self.config_ver = hashlib.sha256(ver_src).hexdigest()[:12]
        self._has_stable_key = False
        self.refresh_session_key()
        with self._rate_lock:
            self._failures.clear()

    @property
    def has_admin_password(self) -> bool:
        return bool(self.admin_secret) and not self.strict_read_only

    @property
    def has_viewer_password(self) -> bool:
        return bool(self.viewer_secret)

    @property
    def accounts_enabled(self) -> bool:
        return bool(self.user_store is not None and self.user_store.has_users())

    def _sign_payload(self, payload: dict) -> str:
        raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        b64 = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
        sig = hmac.new(self.session_key, b64.encode("ascii"), hashlib.sha256).digest()
        sig_b64 = base64.urlsafe_b64encode(sig).decode("ascii").rstrip("=")
        return f"{b64}.{sig_b64}"

    def _decode_signed_payload(self, token: str):
        if not token or "." not in token:
            return None
        try:
            b64, sig_b64 = token.split(".", 1)
            expected = hmac.new(self.session_key, b64.encode("ascii"), hashlib.sha256).digest()
            expected_b64 = base64.urlsafe_b64encode(expected).decode("ascii").rstrip("=")
            if not hmac.compare_digest(sig_b64, expected_b64):
                return None
            padded = b64 + "=" * (-len(b64) % 4)
            payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
            if int(payload.get("exp") or 0) <= int(time.time()):
                return None
            return payload
        except Exception:
            return None

    def sign_session(self, role: str) -> str:
        payload = {
            "sid": secrets.token_hex(16),
            "role": role,
            "exp": int(time.time()) + SESSION_TTL_SECONDS,
            "ver": self.config_ver,
        }
        return self._sign_payload(payload)

    def sign_user_session(self, user: dict) -> str:
        self.refresh_session_key()
        payload = {
            "sid": secrets.token_hex(16),
            "uid": user["id"],
            "role": user["role"],
            "tv": int(user.get("token_version") or 1),
            "exp": int(time.time()) + SESSION_TTL_SECONDS,
        }
        return self._sign_payload(payload)

    def revoke_session(self, token: str) -> None:
        """Invalidate only this browser, including across restarts. Never store cookies."""
        payload = self._decode_signed_payload(token)
        if payload and self.user_store:
            self.user_store.revoke_session(hashlib.sha256(token.encode()).hexdigest(), int(payload["exp"]))

    def verify_session_info(self, token: str):
        """Return (role, user_dict_or_None) or (None, None) if invalid."""
        payload = self._decode_signed_payload(token)
        if not payload:
            return None, None
        uid = payload.get("uid")
        digest = hashlib.sha256(token.encode()).hexdigest()
        if uid:
            if self.user_store is None:
                return None, None
            user = self.user_store.get_user_by_id(uid, session_digest=digest)
            if not user or not user.get("is_active"):
                return None, None
            if int(payload.get("tv") or 0) != int(user.get("token_version") or 1):
                return None, None
            return user["role"], user

        if payload.get("ver") != self.config_ver:
            return None, None
        if self.user_store and self.user_store.is_session_revoked(digest):
            return None, None
        role = payload.get("role")
        if role not in ("admin", "viewer"):
            return None, None
        if role == "admin" and not self.has_admin_password:
            return None, None
        if role == "viewer" and not self.has_viewer_password:
            return None, None
        return role, None

    def verify_session(self, token: str):
        role, _ = self.verify_session_info(token)
        return role

    def resolve_state(self, cookie_token: str) -> dict:
        session_role, session_user = self.verify_session_info(cookie_token) if cookie_token else (None, None)
        if self.user_store is not None:
            summary = self.user_store.get_auth_summary()
            accounts = summary["has_users"]
            has_admin_account = summary["has_admin"]
            public_libs = summary["public_libraries"] if accounts else []
        else:
            accounts = False
            has_admin_account = False
            public_libs = []

        primary_public = any(u["is_primary"] for u in public_libs)
        if self.strict_read_only:
            can_write = False
            is_admin = False
            can_manage_users = False
            can_read = session_role is not None or (
                not self.has_viewer_password and (not accounts or primary_public)
            )
            role = session_role or ("readonly" if can_read else "guest")
            admin_login_available = False
            login_available = self.has_viewer_password or accounts
        elif session_user is not None:
            can_read = True
            can_write = True
            is_admin = session_user["role"] == "admin"
            can_manage_users = is_admin
            role = session_user["role"]
            admin_login_available = True
            login_available = True
        elif session_role == "admin":
            can_read = True
            can_write = True
            is_admin = True
            can_manage_users = True
            role = "admin"
            admin_login_available = self.has_admin_password or accounts
            login_available = True
        elif session_role == "viewer":
            can_read = True
            can_write = False
            is_admin = False
            can_manage_users = False
            role = "viewer"
            admin_login_available = self.has_admin_password or accounts
            login_available = True
        elif accounts or self.has_admin_password or self.has_viewer_password:
            can_write = False
            is_admin = False
            can_manage_users = False
            can_read = not self.has_viewer_password and (not accounts or primary_public)
            role = "guest"
            admin_login_available = self.has_admin_password or accounts
            login_available = accounts or self.has_admin_password or self.has_viewer_password
        else:
            can_write = can_read = is_admin = can_manage_users = False
            role = "setup"
            admin_login_available = False
            login_available = False

        safe_user = None
        if session_user is not None:
            safe_user = {
                "id": session_user["id"],
                "username": session_user["username"],
                "display_name": session_user["display_name"],
                "role": session_user["role"],
                "is_primary": bool(session_user["is_primary"]),
                "library_public": bool(session_user["library_public"]),
                "public_prefs": dict(session_user.get("public_prefs") or {}),
            }

        return {
            "read_only": not can_write,
            "strict_read_only": self.strict_read_only,
            "can_read": can_read,
            "can_write": can_write,
            "is_admin": is_admin,
            "can_manage_users": can_manage_users,
            "role": role,
            "authenticated": session_role is not None,
            "requires_login": not can_read,
            "admin_login_available": admin_login_available,
            "login_available": login_available,
            "viewer_login_required": self.has_viewer_password,
            "accounts_enabled": accounts,
            "needs_admin_setup": not self.strict_read_only and not has_admin_account and (role == "setup" or can_manage_users),
            "registration_open": self.open_registration and has_admin_account,
            "legacy_login": self.has_viewer_password or self.has_admin_password,
            "can_sync": is_admin and (not session_user or bool(session_user["is_primary"])),
            "user": safe_user,
            "public_libraries": [] if (self.has_viewer_password and session_role is None) else public_libs,
        }

    def authenticate(self, password: str):
        if not isinstance(password, str) or not password:
            return None
        if self.has_admin_password and verify_password(password, self.admin_secret):
            return "admin"
        if self.has_viewer_password and verify_password(password, self.viewer_secret):
            return "viewer"
        return None

    def authenticate_account(self, username: str, password: str):
        if self.user_store is None:
            return None
        return self.user_store.authenticate_user(username, password)

    def _prune_failures_locked(self, now: float):
        if len(self._failures) > 256:
            stale = [
                k for k, v in self._failures.items()
                if not v or (now - v[-1]) >= LOGIN_RATE_WINDOW_SECONDS
            ]
            for k in stale:
                self._failures.pop(k, None)

    def check_rate_limit(self, client_key: str) -> int:
        now = time.monotonic()
        with self._rate_lock:
            stamps = [t for t in self._failures.get(client_key, []) if now - t < LOGIN_RATE_WINDOW_SECONDS]
            if stamps:
                self._failures[client_key] = stamps
            else:
                self._failures.pop(client_key, None)
            self._prune_failures_locked(now)
            if len(stamps) >= LOGIN_RATE_MAX_FAILURES:
                return max(1, int(LOGIN_RATE_WINDOW_SECONDS - (now - stamps[0])))
        return 0

    def record_failure(self, client_key: str):
        now = time.monotonic()
        with self._rate_lock:
            stamps = [t for t in self._failures.get(client_key, []) if now - t < LOGIN_RATE_WINDOW_SECONDS]
            stamps.append(now)
            self._failures[client_key] = stamps
            self._prune_failures_locked(now)

    def clear_failures(self, client_key: str):
        with self._rate_lock:
            self._failures.pop(client_key, None)


def parse_bool_env(val: str) -> bool:
    return str(val or "").strip().lower() in ("1", "true", "yes", "on")


def load_auth_config(args, secrets_path: str, load_json_fn) -> dict:
    sec = load_json_fn(secrets_path, {}) if os.path.isfile(secrets_path) else {}
    if not isinstance(sec, dict):
        sec = {}

    strict_ro = bool(args.read_only) or parse_bool_env(os.environ.get("BIBLIOTECA_READ_ONLY", "")) or bool(sec.get("read_only"))
    admin_secret = (
        args.admin_password
        or os.environ.get("BIBLIOTECA_ADMIN_PASSWORD", "")
        or sec.get("admin_password_hash")
        or sec.get("admin_password")
        or ""
    )
    viewer_secret = (
        args.viewer_password
        or os.environ.get("BIBLIOTECA_VIEWER_PASSWORD", "")
        or sec.get("viewer_password_hash")
        or sec.get("viewer_password")
        or ""
    )
    session_secret = os.environ.get("BIBLIOTECA_SESSION_SECRET", "") or sec.get("session_secret") or ""
    return {
        "strict_read_only": strict_ro,
        "admin_secret": str(admin_secret),
        "viewer_secret": str(viewer_secret),
        "session_secret": str(session_secret),
        "open_registration": parse_bool_env(os.environ.get("BIBLIOTECA_OPEN_REGISTRATION", sec.get("open_registration", False))),
    }
