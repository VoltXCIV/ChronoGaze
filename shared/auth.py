"""Login gate for the ChronoGaze app.

Accounts live in db/users.json as {username: "pbkdf2_sha256$<iter>$<salt>$<hash>"};
plain passwords are never stored. There is no sign-up page: add an account with

    .venv/Scripts/python.exe -m shared.auth add <username>

which asks for the password without echoing it.

Security level: salted PBKDF2-SHA256 hashes, constant-time comparison, one
generic error message, and a short lockout after repeated failures per
username. The login lasts for the browser session (a page refresh logs out).

Device lock (DEVICE_LOCKED accounts): a web page cannot read a device's MAC
address, so each browser gets a random device token in a long-lived cookie
instead. The first successful login of such an account binds it to that
token (stored hashed in db/devices.json); later logins from a browser with a
different token are refused. The admin can reset the binding in Release Token.

Roles: every account is an Administrator, a VIP or a User (ROLES), kept in
db/roles.json as {username: {"role": ...}}. A User may only log in from its first
device (the device lock above); Administrator and VIP may use any device. Names the
file does not list fall back to ADMINS (Administrator), DEVICE_LOCKED (User) or
DEFAULT_ROLE. Administrator > Manage Account creates accounts, renames them (the role
and device move along) and changes roles.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import threading
import re
import time
from pathlib import Path

from shared.activity_log import STATE_DIR, log_event, now_wib
from shared.version import version_label

USERS_PATH = Path(__file__).resolve().parent.parent / "db" / "users.json"
ITERATIONS = 260_000
MAX_FAILS = 5          # failed attempts before a lockout
LOCK_SECONDS = 60      # lockout length
ADMINS = {"081318729725"}   # see the admin-only "User Log" menu
DEVICE_LOCKED = {"TheBillionaire", "test"}   # may only log in from the first device used
DEVICES_PATH = STATE_DIR / "devices.json"
ROLES_PATH = USERS_PATH.parent / "roles.json"
MIN_PASSWORD = 4
ROLE_ADMIN, ROLE_VIP, ROLE_USER = "Administrator", "VIP", "User"
ROLES = (ROLE_ADMIN, ROLE_VIP, ROLE_USER)
DEFAULT_ROLE = ROLE_VIP      # accounts listed nowhere (they had no limits before roles existed)
DEVICE_COOKIE = "cg_device"
DEVICE_MSG = "Gunakan device lain (device pertama anda) untuk login."

_fails: dict[str, list[float]] = {}   # username -> recent failure times (shared by all sessions)
_fails_lock = threading.Lock()


def hash_password(password: str, salt: str | None = None, iterations: int = ITERATIONS) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), iterations)
    return f"pbkdf2_sha256${iterations}${salt}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iterations, salt, _ = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        return hmac.compare_digest(hash_password(password, salt, int(iterations)), stored)
    except (ValueError, TypeError):
        return False


def load_users(path: Path = USERS_PATH) -> dict[str, str]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


_DUMMY = hash_password("not-a-real-password")


def locked_for(username: str, now: float | None = None) -> float:
    """Seconds left on this username's lockout (0 when it may try again)."""
    now = time.time() if now is None else now
    with _fails_lock:
        recent = [t for t in _fails.get(username, []) if now - t < LOCK_SECONDS]
        _fails[username] = recent
        if len(recent) >= MAX_FAILS:
            return LOCK_SECONDS - (now - recent[-MAX_FAILS])
    return 0.0


def attempts_left(username: str, now: float | None = None) -> int:
    """Failed attempts this username may still make before the lockout."""
    now = time.time() if now is None else now
    with _fails_lock:
        recent = [t for t in _fails.get(username, []) if now - t < LOCK_SECONDS]
    return max(0, MAX_FAILS - len(recent))


def check_login(username: str, password: str, users: dict[str, str] | None = None) -> bool:
    """True when the pair matches an account. Counts failures for the lockout."""
    users = load_users() if users is None else users
    username = username.strip()
    stored = users.get(username)
    # Hash even for unknown names so timing does not reveal which usernames exist.
    ok = verify_password(password, stored or _DUMMY) and stored is not None
    with _fails_lock:
        if ok:
            _fails.pop(username, None)
        else:
            _fails.setdefault(username, []).append(time.time())
    return ok


def _load_roles(path: Path | None = None) -> dict[str, dict]:
    try:
        return json.loads((path or ROLES_PATH).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def role_of(username: str | None, path: Path | None = None) -> str:
    """Administrator, VIP or User: db/roles.json if it lists the name, else the defaults.
    Entries written before roles existed ({"admin", "device_locked"}) are read as well."""
    entry = _load_roles(path).get(username) if username else None
    if entry is not None:
        if entry.get("role") in ROLES:
            return entry["role"]
        return ROLE_ADMIN if entry.get("admin") else ROLE_USER if entry.get("device_locked") else ROLE_VIP
    if username in ADMINS:
        return ROLE_ADMIN
    return ROLE_USER if username in DEVICE_LOCKED else DEFAULT_ROLE


def roles_of(username: str | None, path: Path | None = None) -> dict:
    """{"role", "admin": bool, "device_locked": bool} of an account (a User is device-locked)."""
    role = role_of(username, path)
    return {"role": role, "admin": role == ROLE_ADMIN, "device_locked": role == ROLE_USER}


def _save_roles(roles: dict, path: Path | None = None) -> None:
    rp = path or ROLES_PATH
    rp.parent.mkdir(parents=True, exist_ok=True)
    rp.write_text(json.dumps(roles, indent=2) + "\n", encoding="utf-8")


def admins(path: Path | None = None, users_path: Path | None = None) -> list[str]:
    return [u for u in load_users(users_path or USERS_PATH) if role_of(u, path) == ROLE_ADMIN]


def set_role(username: str, role: str, path: Path | None = None, users_path: Path | None = None) -> None:
    """Give an account a role. Refuses an unknown role and taking the role away from the last
    Administrator (ValueError with a message for the user)."""
    if role not in ROLES:
        raise ValueError(f"Role tidak dikenal: {role}")
    if role_of(username, path) == ROLE_ADMIN and role != ROLE_ADMIN \
            and admins(path, users_path) == [username]:
        raise ValueError("Ini Administrator terakhir: role-nya tidak bisa diturunkan.")
    roles = _load_roles(path)
    roles[username] = {"role": role}
    _save_roles(roles, path)


def create_account(username: str, password: str, role: str, users_path: Path = USERS_PATH,
                   roles_path: Path | None = None) -> str:
    """New account with a hashed password and a role. Returns the username; raises ValueError
    with a message for the user when the name is empty, taken or the password too short."""
    name = username.strip()
    if not name:
        raise ValueError("Username tidak boleh kosong.")
    if any(ch.isspace() for ch in name):
        raise ValueError("Username tidak boleh mengandung spasi.")
    if name in load_users(users_path):
        raise ValueError(f"Username {name} sudah dipakai akun lain.")
    if len(password or "") < MIN_PASSWORD:
        raise ValueError(f"Password minimal {MIN_PASSWORD} karakter.")
    if role not in ROLES:
        raise ValueError(f"Role tidak dikenal: {role}")
    add_user(name, password, users_path)
    roles = _load_roles(roles_path)
    roles[name] = {"role": role}
    _save_roles(roles, roles_path)
    return name


def is_admin(username: str | None) -> bool:
    return bool(username) and roles_of(username)["admin"]


def is_device_locked(username: str) -> bool:
    return roles_of(username)["device_locked"]


def device_locked_users() -> list[str]:
    """Accounts with the device lock (role User)."""
    return sorted(u for u in load_users() if is_device_locked(u))


def client_ip() -> str:
    import streamlit as st

    try:
        ip = st.context.ip_address
        return ip if isinstance(ip, str) else ""
    except Exception:
        return ""


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def load_devices(path: Path | None = None) -> dict[str, dict]:
    try:
        return json.loads((path or DEVICES_PATH).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def _save_devices(devices: dict, path: Path | None = None) -> None:
    path = path or DEVICES_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(devices, indent=2) + "\n", encoding="utf-8")


def check_device(username: str, token: str, path: Path | None = None) -> str:
    """For a device-locked account: "bound" (first device, now recorded), "ok"
    (same device), "other" (a different device) or "missing" (no device token).
    Accounts without the lock always give "ok"."""
    if not is_device_locked(username):
        return "ok"
    if not token:
        return "missing"
    devices = load_devices(path)
    known = devices.get(username)
    if known is None:
        devices[username] = {"device": _token_hash(token), "since": now_wib().strftime("%Y-%m-%d %H:%M:%S")}
        _save_devices(devices, path)
        return "bound"
    return "ok" if hmac.compare_digest(known["device"], _token_hash(token)) else "other"


def reset_device(username: str, path: Path | None = None) -> None:
    """Forget the account's device: its next login binds a new one."""
    devices = load_devices(path)
    if devices.pop(username, None) is not None:
        _save_devices(devices, path)


def device_token() -> str:
    """This browser's device token from its cookie ("" when there is none yet)."""
    import streamlit as st

    try:
        token = st.context.cookies.get(DEVICE_COOKIE, "")
    except Exception:
        return ""
    return valid_token(token)


def valid_token(token) -> str:
    return token if isinstance(token, str) and re.fullmatch(r"[0-9a-f]{32}", token) else ""


# Gives the browser a device token if it has none (kept in a cookie and in
# localStorage, renewed on every visit) and writes it into the login form's
# hidden "cg_dev_in" field, so the token reaches the server with the form
# itself; no reload and no cookie header needed.
DEVICE_JS = """<script>
(function () {
  const p = window.parent, name = "%s=", ok = v => /^[0-9a-f]{32}$/.test(v || "");
  let t = (p.document.cookie.split("; ").find(c => c.startsWith(name)) || "").slice(name.length);
  if (!ok(t)) { try { t = p.localStorage.getItem("cg_device"); } catch (e) {} }
  if (!ok(t)) {
    const a = new Uint8Array(16); p.crypto.getRandomValues(a);
    t = Array.from(a, b => b.toString(16).padStart(2, "0")).join("");
  }
  try { p.localStorage.setItem("cg_device", t); } catch (e) {}
  p.document.cookie = name + t + "; max-age=34560000; path=/; SameSite=Lax";
  function fill() {
    const inp = p.document.querySelector(".st-key-cg_dev_in input");
    if (!inp || inp.value === t) return;
    const setter = Object.getOwnPropertyDescriptor(p.HTMLInputElement.prototype, "value").set;
    setter.call(inp, t);
    inp.dispatchEvent(new Event("input", { bubbles: true }));
  }
  fill();
  setInterval(fill, 300);
})();
</script>""" % DEVICE_COOKIE


def add_user(username: str, password: str, path: Path = USERS_PATH) -> None:
    users = load_users(path)
    users[username.strip()] = hash_password(password)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(users, indent=2) + "\n", encoding="utf-8")


def update_account(old: str, new: str, password: str | None = None, users_path: Path = USERS_PATH,
                   devices_path: Path | None = None, roles_path: Path | None = None) -> str:
    """Rename `old` to `new` and/or set a new password (None or "" keeps it). The account's
    roles and registered device move with a rename. Returns the new username; raises
    ValueError with a message for the user when the change is not allowed."""
    new = new.strip()
    if not new:
        raise ValueError("Username tidak boleh kosong.")
    if any(ch.isspace() for ch in new):
        raise ValueError("Username tidak boleh mengandung spasi.")
    users = load_users(users_path)
    if old not in users:
        raise ValueError(f"Akun {old} tidak ditemukan.")
    if new != old and new in users:
        raise ValueError(f"Username {new} sudah dipakai akun lain.")
    if password and len(password) < MIN_PASSWORD:
        raise ValueError(f"Password minimal {MIN_PASSWORD} karakter.")
    stored = hash_password(password) if password else users[old]
    users = {(new if k == old else k): (stored if k == old else v) for k, v in users.items()}   # keeps the order
    users_path.parent.mkdir(parents=True, exist_ok=True)
    users_path.write_text(json.dumps(users, indent=2) + "\n", encoding="utf-8")
    if new != old:
        role = role_of(old, roles_path)
        overrides = _load_roles(roles_path)
        overrides.pop(old, None)
        if old in ADMINS or old in DEVICE_LOCKED:
            overrides[old] = {"role": DEFAULT_ROLE}   # the old name must not get a default role back
        overrides[new] = {"role": role}
        _save_roles(overrides, roles_path)
        devices = load_devices(devices_path)
        if old in devices:
            devices[new] = devices.pop(old)
            _save_devices(devices, devices_path)
    return new


LOGIN_CSS = """<style>
[data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"], [data-testid="stHeader"], [data-testid="stToolbar"] { display: none; }
[data-testid="stMainBlockContainer"], .block-container { max-width:none; padding:0 !important; }
.st-key-cg_dev_in { display: none !important; }
/* two halves filling the window: the pitch panel and the sign-in form */
.st-key-cg_login { min-height:100vh; display:grid !important; grid-template-columns:minmax(0,1.1fr) minmax(0,1fr); gap:0; }
.st-key-cg_login > div { width:auto !important; }
[data-testid="stMainBlockContainer"] > div { gap:0; }   /* the style and device-script elements above take no room */
.st-key-cg_login > div:has(.st-key-login_card) { align-self:center; justify-self:center; }
.st-key-cg_login [data-testid="stMarkdownContainer"]:has(.cg-pitch) { margin-bottom:0; }
.cg-pitch { position:relative; min-height:100vh; box-sizing:border-box; background:#12151b; border-right:1px solid #2a2f3a;
            padding:64px; display:flex; flex-direction:column; justify-content:space-between; gap:32px; overflow:hidden; }
.cg-brand { display:flex; align-items:center; gap:12px; font:700 22px 'Space Grotesk', Inter, sans-serif; color:#e9ecf1; }
.cg-brand i { width:34px; height:34px; border-radius:50%; background:radial-gradient(circle at 35% 30%,#f7da7a,#e8b931 55%,#a87c10); }
.cg-pitch svg { width:100%; height:auto; max-height:46vh; }
.cg-pitch h1 { font:700 40px/1.05 'Space Grotesk', Inter, sans-serif; letter-spacing:-.02em; margin:0 0 10px; padding:0; color:#e9ecf1; }
.cg-pitch p { color:#a3acba; font-size:17px; line-height:1.5; margin:0; max-width:520px; }
.cg-line { stroke-dasharray:900; animation:cgdraw 1.6s cubic-bezier(.4,0,.2,1) .2s both; }
.cg-ldot { transform-box:fill-box; transform-origin:center; animation:cgdot .4s ease-out both; }
.cg-orbit { transform-origin:300px 180px; animation:cgorbit 60s linear infinite; }
@keyframes cgdraw { from { stroke-dashoffset:900; } to { stroke-dashoffset:0; } }
@keyframes cgdot { from { opacity:0; transform:scale(0); } to { opacity:1; transform:none; } }
@keyframes cgorbit { to { transform:rotate(360deg); } }
@keyframes cgshake { 0%,100% { transform:none; } 20%,60% { transform:translateX(-6px); } 40%,80% { transform:translateX(6px); } }
.st-key-login_card { width:380px !important; max-width:calc(100vw - 48px); padding:64px 0;
                     animation:cg-view .3s ease-out both; }
.st-key-login_card [data-testid="stForm"] { border:0; padding:0; }
.st-key-login_card h2 { font:700 28px 'Space Grotesk', Inter, sans-serif; margin:0; padding:0; color:#e9ecf1; }
.cg-login-sub { color:#a3acba; font-size:14px; margin:4px 0 8px; }
.st-key-login_card label p { font-size:14px; font-weight:500; color:#e9ecf1; }
.st-key-login_card [data-baseweb="input"] { height:48px; border:1px solid #3a4150; border-radius:10px; background:#171a21; }
.st-key-login_card [data-baseweb="input"]:focus-within { border-color:#e8b931; box-shadow:0 0 0 3px #e8b93144; }
.st-key-login_card input { font-size:16px; }
.st-key-login_card button[kind="primaryFormSubmit"] { height:48px; border-radius:10px; }
.st-key-login_card button[kind="primaryFormSubmit"] p { font-size:16px; font-weight:700; }
.cg-login-err { color:#ff8a87; font-size:13px; font-weight:500; margin-top:-8px; animation:cg-view .25s ease-out both; }
.cg-login-note { display:flex; gap:10px; padding:12px 14px; border-radius:10px; background:#171a21; border:1px solid #2a2f3a;
                 font-size:13px; color:#a3acba; margin-top:8px; }
.cg-login-note b { color:#e8b931; }
.cg-ver { color:#6b7380; font-size:12px; text-align:center; margin-top:12px; }
@media (prefers-reduced-motion: reduce) {
  .st-key-login_card, .cg-line, .cg-ldot, .cg-orbit, .cg-login-err, .st-key-login_card [data-baseweb="input"] { animation:none !important; }
}
/* phones and narrow windows: the form first, the pitch panel below it without the picture */
@media (max-width: 860px) {
  .st-key-cg_login { grid-template-columns:1fr; }
  .st-key-cg_login > div:has(.st-key-login_card) { order:-1; }
  .st-key-login_card { padding:40px 0 24px; }
  .cg-pitch { min-height:0; border-right:0; border-top:1px solid #2a2f3a; padding:32px 24px; }
  .cg-pitch svg { display:none; }
  .cg-pitch h1 { font-size:28px; }
}
</style>"""

# The picture on the left: orbits with planets and a price line that draws itself, its swings
# marked, and a dashed line where the next swing is projected.
LOGIN_ART = """<svg viewBox="0 0 600 360" aria-hidden="true">
<circle cx="300" cy="180" r="150" fill="none" stroke="#2a2f3a" stroke-width="1.5"/>
<circle cx="300" cy="180" r="100" fill="none" stroke="#222733" stroke-width="1.5"/>
<g class="cg-orbit"><circle cx="300" cy="30" r="9" fill="#f7da7a"/><circle cx="150" cy="180" r="5" fill="#a3acba"/><circle cx="400" cy="255" r="6" fill="#5fd0c4"/></g>
<path class="cg-line" d="M20 260 L70 230 L110 245 L160 190 L205 205 L250 140 L300 160 L345 100 L390 130 L440 80 L490 110 L540 60 L580 75" fill="none" stroke="#e8b931" stroke-width="3" stroke-linejoin="round"/>
<circle class="cg-ldot" style="animation-delay:.6s" cx="205" cy="205" r="6" fill="#5b9cf5"/>
<circle class="cg-ldot" style="animation-delay:.85s" cx="345" cy="100" r="6" fill="#e8b931"/>
<circle class="cg-ldot" style="animation-delay:1s" cx="390" cy="130" r="6" fill="#5b9cf5"/>
<circle class="cg-ldot" style="animation-delay:1.2s" cx="540" cy="60" r="6" fill="#e8b931"/>
<line x1="560" y1="20" x2="560" y2="340" stroke="#e8b931" stroke-width="2" stroke-dasharray="6 6"/>
</svg>"""


def require_login() -> str:
    """Show the login page and stop the script until the user signs in.

    Returns the signed-in username.
    """
    import streamlit as st

    user = st.session_state.get("auth_user")
    if user:
        return user

    import streamlit.components.v1 as components

    st.markdown(LOGIN_CSS, unsafe_allow_html=True)
    components.html(DEVICE_JS, height=0)
    with st.container(key="cg_login"):
        st.markdown(
            f"<div class='cg-pitch'><div class='cg-brand'><i></i>ChronoGaze</div>{LOGIN_ART}"
            "<div><h1>Kapan swing berikutnya datang?</h1>"
            "<p>Proyeksi waktu swing saham BEI dan komoditas global dari Time Geometry dan siklus astronomi, "
            "lengkap dengan backtest.</p></div></div>",
            unsafe_allow_html=True)
        with st.container(key="login_card"):
            with st.form("login", border=False):
                st.markdown("<h2>Masuk</h2><div class='cg-login-sub'>Akun dibuat oleh administrator.</div>",
                            unsafe_allow_html=True)
                username = st.text_input("Username", autocomplete="username")
                password = st.text_input("Password", type="password", autocomplete="current-password")
                note = st.empty()   # a failed sign-in explains itself here, under the password
                form_token = st.text_input("device", key="cg_dev_in", label_visibility="collapsed")
                submitted = st.form_submit_button("Masuk", type="primary", width="stretch")
            st.markdown("<div class='cg-login-note'><b>i</b><span>Lupa password? Hubungi administrator.</span></div>"
                        f"<div class='cg-ver'>ChronoGaze {version_label()}</div>", unsafe_allow_html=True)

    def fail(msg: str) -> None:
        note.markdown(
            "<style>.st-key-login_card [data-testid='stTextInput']:has(input[type=password]) [data-baseweb='input'] "
            "{ border:1.5px solid #ef5350; animation:cgshake .4s ease-in-out; }</style>"
            f"<div class='cg-login-err' role='alert'>{msg}</div>", unsafe_allow_html=True)

    if submitted:
        name = username.strip()
        wait = locked_for(name)
        if wait > 0:
            log_event(name, "Login diblokir", "terlalu banyak percobaan gagal", client_ip())
            fail(f"Terlalu banyak percobaan gagal. Coba lagi dalam {int(wait) + 1} detik.")
        elif name and password and check_login(name, password):
            device = check_device(name, valid_token(form_token) or device_token())
            if device == "other":
                log_event(name, "Login ditolak", "device lain", client_ip())
                fail(DEVICE_MSG)
            elif device == "missing":
                log_event(name, "Login ditolak", "browser tanpa token device (cookie)", client_ip())
                fail("Device belum terbaca. Tunggu sebentar lalu klik Masuk lagi. Bila masih muncul, "
                         "pastikan JavaScript dan cookie aktif di browser ini.")
            else:
                if device == "bound":
                    log_event(name, "Device didaftarkan", "device pertama untuk akun ini", client_ip())
                st.session_state["auth_user"] = name
                log_event(name, "Login", ip=client_ip())
                st.rerun()
        else:
            if name:
                log_event(name, "Login gagal", "username atau password salah", client_ip())
            left = attempts_left(name) if name else MAX_FAILS
            fail("Username atau password salah."
                     + (f" Sisa {left} percobaan sebelum dikunci {LOCK_SECONDS // 60} menit." if name and left else ""))
    st.stop()


def logout() -> None:
    import streamlit as st

    user = st.session_state.get("auth_user")
    if user:
        log_event(user, "Logout", ip=client_ip())
    st.session_state.clear()   # the next user starts clean (no data, menu or results left over)


if __name__ == "__main__":
    import getpass
    import sys

    if len(sys.argv) != 3 or sys.argv[1] != "add":
        sys.exit("usage: python -m shared.auth add <username>")
    pw = getpass.getpass("Password: ")
    if pw != getpass.getpass("Ulangi password: "):
        sys.exit("Password tidak sama.")
    add_user(sys.argv[2], pw)
    print(f"Akun {sys.argv[2]} disimpan di {USERS_PATH}")
