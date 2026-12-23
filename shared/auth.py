"""Login gate for the ChronoGaze app.

Accounts live in db/users.json as {username: "pbkdf2_sha256$<iter>$<salt>$<hash>"};
plain passwords are never stored. There is no sign-up page: add an account with

    .venv/Scripts/python.exe -m shared.auth add <username>

which asks for the password without echoing it.

Security level: salted PBKDF2-SHA256 hashes, constant-time comparison, one
generic error message, and a short lockout after repeated failures per
username. The login lasts for the browser session (a page refresh logs out).

Device lock (a setting per account, whatever its role): a web page cannot read a device's MAC
address, so each browser gets a random device token in a long-lived cookie
instead. The first successful login of such an account binds it to that
token (stored hashed in db/devices.json); later logins from a browser with a
different token are refused. The admin can reset the binding with Release token.

Roles: every account is an Administrator, a VIP or a User (ROLES), kept in
db/roles.json as {username: {"role": ..., "device_locked": bool}}. An entry without
"device_locked" (written before the lock was separate from the role) is locked when the
role is User. Names the file does not list fall back to ADMINS (Administrator),
DEVICE_LOCKED (User) or DEFAULT_ROLE. Administrator > Manage Account creates accounts,
renames them (role, lock and device move along) and changes the role and the lock.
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
from shared.sky import CENTRE, full_sky
from shared.theme import TOKENS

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
DEVICE_MSG = "Use another device (the first device you logged in with) to log in."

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
    """{"role", "admin": bool, "device_locked": bool} of an account. The lock is its own setting;
    an account that has none yet is locked when it is a User."""
    role = role_of(username, path)
    entry = (_load_roles(path).get(username) if username else None) or {}
    return {"role": role, "admin": role == ROLE_ADMIN,
            "device_locked": bool(entry.get("device_locked", role == ROLE_USER))}


def _save_roles(roles: dict, path: Path | None = None) -> None:
    rp = path or ROLES_PATH
    rp.parent.mkdir(parents=True, exist_ok=True)
    rp.write_text(json.dumps(roles, indent=2) + "\n", encoding="utf-8")


def admins(path: Path | None = None, users_path: Path | None = None) -> list[str]:
    return [u for u in load_users(users_path or USERS_PATH) if role_of(u, path) == ROLE_ADMIN]


def set_role(username: str, role: str, path: Path | None = None, users_path: Path | None = None) -> None:
    """Give an account a role; its device lock stays as it is. Refuses an unknown role and taking the role away from the last
    Administrator (ValueError with a message for the user)."""
    if role not in ROLES:
        raise ValueError(f"Unknown role: {role}")
    if role_of(username, path) == ROLE_ADMIN and role != ROLE_ADMIN \
            and admins(path, users_path) == [username]:
        raise ValueError("This is the last Administrator, so its role can't be changed.")
    locked = roles_of(username, path)["device_locked"]
    roles = _load_roles(path)
    roles[username] = {"role": role, "device_locked": locked}
    _save_roles(roles, path)


def set_device_lock(username: str, locked: bool, path: Path | None = None,
                    devices_path: Path | None = None) -> None:
    """Turn the account's 1-device lock on or off, for any role. A change forgets the
    registered device, so after turning it on the next login registers one."""
    now = roles_of(username, path)
    if now["device_locked"] == bool(locked):
        return
    roles = _load_roles(path)
    roles[username] = {"role": now["role"], "device_locked": bool(locked)}
    _save_roles(roles, path)
    reset_device(username, devices_path)


def create_account(username: str, password: str, role: str, users_path: Path = USERS_PATH,
                   roles_path: Path | None = None, device_locked: bool | None = None) -> str:
    """New account with a hashed password, a role and the 1-device lock on or off (None:
    on for a User only). Returns the username; raises ValueError
    with a message for the user when the name is empty, taken or the password too short."""
    name = username.strip()
    if not name:
        raise ValueError("Enter a username.")
    if any(ch.isspace() for ch in name):
        raise ValueError("A username can't contain spaces.")
    if name in load_users(users_path):
        raise ValueError(f"The username {name} is already taken.")
    if len(password or "") < MIN_PASSWORD:
        raise ValueError(f"A password has at least {MIN_PASSWORD} characters.")
    if role not in ROLES:
        raise ValueError(f"Unknown role: {role}")
    add_user(name, password, users_path)
    roles = _load_roles(roles_path)
    roles[name] = {"role": role, "device_locked": role == ROLE_USER if device_locked is None else bool(device_locked)}
    _save_roles(roles, roles_path)
    return name


def is_admin(username: str | None) -> bool:
    return bool(username) and roles_of(username)["admin"]


def is_device_locked(username: str) -> bool:
    return roles_of(username)["device_locked"]


def device_locked_users() -> list[str]:
    """Accounts with the device lock."""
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
    role, device lock and registered device move with a rename. Returns the new username; raises
    ValueError with a message for the user when the change is not allowed."""
    new = new.strip()
    if not new:
        raise ValueError("Enter a username.")
    if any(ch.isspace() for ch in new):
        raise ValueError("A username can't contain spaces.")
    users = load_users(users_path)
    if old not in users:
        raise ValueError(f"There is no account {old}.")
    if new != old and new in users:
        raise ValueError(f"The username {new} is already taken.")
    if password and len(password) < MIN_PASSWORD:
        raise ValueError(f"A password has at least {MIN_PASSWORD} characters.")
    stored = hash_password(password) if password else users[old]
    users = {(new if k == old else k): (stored if k == old else v) for k, v in users.items()}   # keeps the order
    users_path.parent.mkdir(parents=True, exist_ok=True)
    users_path.write_text(json.dumps(users, indent=2) + "\n", encoding="utf-8")
    if new != old:
        kept = roles_of(old, roles_path)
        overrides = _load_roles(roles_path)
        overrides.pop(old, None)
        if old in ADMINS or old in DEVICE_LOCKED:
            overrides[old] = {"role": DEFAULT_ROLE}   # the old name must not get a default role back
        overrides[new] = {"role": kept["role"], "device_locked": kept["device_locked"]}
        _save_roles(overrides, roles_path)
        devices = load_devices(devices_path)
        if old in devices:
            devices[new] = devices.pop(old)
            _save_devices(devices, devices_path)
    return new


LOGIN_CSS = f"""<style>
[data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"], [data-testid="stHeader"], [data-testid="stToolbar"] {{ display:none; }}
[data-testid="stMain"] {{ background:radial-gradient(120% 90% at 50% 45%, {TOKENS["card"]}, {TOKENS["bg"]} 62%); }}
[data-testid="stMain"] [data-testid="stMainBlockContainer"] {{ position:relative; --logo:clamp(120px, 27dvh, 210px);
  max-width:360px; padding:max(20px, calc(50dvh - var(--logo) / 2 - 152px)) 20px 20px; }}
[data-testid="stMainBlockContainer"] > [data-testid="stVerticalBlock"] {{ gap:0; }}
[data-testid="stElementContainer"]:has(> .stMarkdown style) {{ position:absolute; }}
.cg-sky {{ position:fixed; inset:0; width:100vw; height:100dvh; pointer-events:none; }}
/* the sky turns slowly around the logo, the scattered stars slower than the constellations */
.cg-turn {{ transform-box:view-box; transform-origin:{CENTRE[0]}px {CENTRE[1]}px; will-change:transform; animation:cg-turn 240s linear infinite; }}
.cg-turn.far {{ animation-duration:420s; }}
@keyframes cg-turn {{ from {{ transform:scale(var(--near, 1)); }} to {{ transform:scale(var(--near, 1)) rotate(-360deg); }} }}
@media (max-aspect-ratio:3/4) {{ .cg-turn {{ --near:.66; transform:scale(.66); }} }}   /* a phone shows only the middle: bring the constellations closer */
@media (prefers-reduced-motion:reduce) {{ .cg-turn {{ animation:none; }} }}
.cg-login {{ position:relative; text-align:center; padding-bottom:18px; }}
.cg-login img {{ display:block; margin:0 auto 6px; width:var(--logo); height:var(--logo); }}
.cg-login h1 {{ font-size:26px; font-weight:600; line-height:1.3; padding:0; margin:0; color:{TOKENS["accent"]}; }}
.cg-login [data-testid="stHeaderActionElements"] {{ display:none; }}   /* its unseen link icon pushed the name to the left */
[data-testid="stForm"] {{ position:relative; background:{TOKENS["card"]}; border-color:{TOKENS["line"]}; border-radius:8px; padding:18px; }}
[data-testid="stForm"] label p {{ color:{TOKENS["muted"]}; }}
[data-testid="stForm"] [data-testid="stTextInputRootElement"] {{ background-color:{TOKENS["bg"]}; }}
.st-key-cg_dev_in {{ display:none !important; }}
</style>"""


def require_login() -> str:
    """Show the login page and stop the script until the user signs in.

    Returns the signed-in username.
    """
    import streamlit as st

    user = st.session_state.get("auth_user")
    if user:
        return user

    import streamlit.components.v1 as components
    from shared.workspace import picture

    st.markdown(LOGIN_CSS, unsafe_allow_html=True)
    components.html(DEVICE_JS, height=0)
    st.markdown(f'{full_sky(moving=True)}<div class="cg-login"><img src="{picture("logo-dial.webp")}" '
                'alt="ChronoGaze logo: a telescope in front of a clock"><h1>ChronoGaze</h1></div>', unsafe_allow_html=True)
    with st.form("login", border=True):
        username = st.text_input("Username", autocomplete="username")
        password = st.text_input("Password", type="password", autocomplete="current-password")
        form_token = st.text_input("device", key="cg_dev_in", label_visibility="collapsed")
        submitted = st.form_submit_button("Log in", type="primary", width="stretch")

    if submitted:
        name = username.strip()
        wait = locked_for(name)
        if wait > 0:
            log_event(name, "Login diblokir", "terlalu banyak percobaan gagal", client_ip())
            st.error(f"Too many failed attempts. Try again in {int(wait) + 1} seconds.")
        elif name and password and check_login(name, password):
            device = check_device(name, valid_token(form_token) or device_token())
            if device == "other":
                log_event(name, "Login ditolak", "device lain", client_ip())
                st.error(DEVICE_MSG)
            elif device == "missing":
                log_event(name, "Login ditolak", "browser tanpa token device (cookie)", client_ip())
                st.error("Your device was not recognised yet. Wait a moment and press Log in again. If this stays, "
                         "turn on JavaScript and cookies in this browser.")
            else:
                if device == "bound":
                    log_event(name, "Device didaftarkan", "device pertama untuk akun ini", client_ip())
                st.session_state["auth_user"] = name
                log_event(name, "Login", ip=client_ip())
                st.rerun()
        else:
            if name:
                log_event(name, "Login gagal", "username atau password salah", client_ip())
            st.error("Wrong username or password.")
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
    if pw != getpass.getpass("Repeat password: "):
        sys.exit("The passwords are not the same.")
    add_user(sys.argv[2], pw)
    print(f"Account {sys.argv[2]} saved in {USERS_PATH}")
