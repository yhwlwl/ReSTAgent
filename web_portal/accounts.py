"""Local account store. Public routes never expose password hashes or session tokens."""
import argparse
import getpass
import hashlib
import re
import secrets
import sqlite3
import time
import uuid
import os
from pathlib import Path

ROOT = Path(os.environ.get("RESTAGENT_WEB_DATA", "./web-data")).resolve()
DB = ROOT / "accounts.sqlite3"

def connect():
    ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    db = sqlite3.connect(DB, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript("""
    CREATE TABLE IF NOT EXISTS users (
      id TEXT PRIMARY KEY, username TEXT UNIQUE COLLATE NOCASE NOT NULL,
      password_hash TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('admin','member')),
      active INTEGER NOT NULL DEFAULT 1, created INTEGER NOT NULL
    );
    CREATE TABLE IF NOT EXISTS sessions (
      digest TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
      expires INTEGER NOT NULL
    );
    CREATE INDEX IF NOT EXISTS user_sessions ON sessions(user_id);
    """)
    return db

def password_hash(password):
    if not isinstance(password, str) or not 10 <= len(password) <= 128:
        raise ValueError("密码须为 10–128 个字符")
    salt = secrets.token_bytes(16)
    key = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return salt.hex() + ":" + key.hex()

def verify(password, encoded):
    if not isinstance(password, str) or not 1 <= len(password) <= 128:
        return False
    try:
        salt, key = encoded.split(":")
        v = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1, dklen=32)
        return secrets.compare_digest(v.hex(), key)
    except (ValueError, TypeError):
        return False

def create(username, password=None, role="member", encoded=None):
    username = str(username).strip()
    if not re.fullmatch(r"[\w.-]{2,40}", username, re.UNICODE):
        raise ValueError("用户名须为 2–40 位文字、数字、点、下划线或连字符")
    if role not in ("admin","member"):
        raise ValueError("无效角色")
    pwd = encoded or password_hash(password)
    if not re.fullmatch(r"[a-f0-9]{32}:[a-f0-9]{64}", pwd):
        raise ValueError("无效密码哈希")
    uid = uuid.uuid4().hex
    with connect() as db:
        try:
            db.execute("INSERT INTO users VALUES(?,?,?,?,?,?)", (uid, username, pwd, role, 1, int(time.time())))
        except sqlite3.IntegrityError:
            raise ValueError("用户名已存在") from None
    return uid

def lookup(username):
    with connect() as db:
        return db.execute("SELECT * FROM users WHERE username=?", (str(username).strip(),)).fetchone()

def by_id(uid):
    with connect() as db:
        return db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()

def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()

def session(user, remember=False):
    token = secrets.token_urlsafe(32)
    with connect() as db:
        db.execute("DELETE FROM sessions WHERE expires <= ?", (int(time.time()),))
        db.execute("INSERT INTO sessions VALUES(?,?,?)",
                   (digest(token), user["id"], int(time.time()) + (7*86400 if remember else 12*3600)))
    return token

def authenticate(token):
    if not re.fullmatch(r"[A-Za-z0-9_-]{40,60}", token or ""):
        return None
    with connect() as db:
        return db.execute("""SELECT u.* FROM users u JOIN sessions s ON s.user_id=u.id
            WHERE s.digest=? AND s.expires>? AND u.active=1""", (digest(token), int(time.time()))).fetchone()

def revoke(token):
    if token:
        with connect() as db:
            db.execute("DELETE FROM sessions WHERE digest=?", (digest(token),))

def change_password(uid, password):
    encoded = password_hash(password)
    with connect() as db:
        db.execute("UPDATE users SET password_hash=? WHERE id=?", (encoded, uid))
        db.execute("DELETE FROM sessions WHERE user_id=?", (uid,))

def set_active(uid, active):
    with connect() as db:
        db.execute("UPDATE users SET active=? WHERE id=?", (int(active), uid))
        if not active:
            db.execute("DELETE FROM sessions WHERE user_id=?", (uid,))

def public(user):
    return {k:user[k] for k in ("id","username","role","active")}

def list_users():
    with connect() as db:
        return [public(r) for r in db.execute("SELECT * FROM users ORDER BY created").fetchall()]

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("username")
    p.add_argument("--role", default="admin", choices=["admin","member"])
    p.add_argument("--hash", dest="encoded")
    a = p.parse_args()
    create(a.username, role=a.role, encoded=a.encoded, password=None if a.encoded else getpass.getpass("Password: "))
    print("Account created:", a.username)
