import shared.auth as auth
from shared.auth import attempts_left, check_login, hash_password, locked_for, verify_password


def test_hash_roundtrip_and_salted():
    h1, h2 = hash_password("rahasia kita"), hash_password("rahasia kita")
    assert h1 != h2                       # different salts
    assert verify_password("rahasia kita", h1)
    assert not verify_password("rahasia  kita", h1)
    assert not verify_password("x", "garbage")


def test_check_login_and_lockout(monkeypatch):
    monkeypatch.setattr(auth, "_fails", {})
    users = {"0811": hash_password("benar")}
    assert check_login(" 0811 ", "benar", users)
    assert not check_login("0811", "salah", users)
    assert not check_login("tidakada", "benar", users)
    for _ in range(auth.MAX_FAILS - 1):
        check_login("0811", "salah", users)
    assert locked_for("0811") > 0
    assert locked_for("0811", now=10**12) == 0      # lockout expires


def test_attempts_left_counts_down_to_the_lockout(monkeypatch):
    monkeypatch.setattr(auth, "_fails", {})
    users = {"0811": hash_password("benar")}
    assert attempts_left("0811") == auth.MAX_FAILS
    check_login("0811", "salah", users)
    assert attempts_left("0811") == auth.MAX_FAILS - 1
    assert attempts_left("0811", now=10**12) == auth.MAX_FAILS     # old failures expire
    check_login("0811", "benar", users)
    assert attempts_left("0811") == auth.MAX_FAILS                  # a good login clears them


def test_real_accounts_file_holds_only_hashes():
    users = auth.load_users()
    assert len(users) >= 3
    assert all(v.startswith("pbkdf2_sha256$") for v in users.values())


def test_device_lock(tmp_path, monkeypatch):
    from shared.auth import check_device, load_devices, reset_device
    monkeypatch.setattr(auth, "DEVICE_LOCKED", {"locked"})
    db = tmp_path / "devices.json"
    a, b = "a" * 32, "b" * 32
    assert check_device("free", "", db) == "ok"           # accounts without the lock
    assert check_device("locked", "", db) == "missing"
    assert check_device("locked", a, db) == "bound"       # first device recorded
    assert a not in db.read_text()                        # only its hash is stored
    assert check_device("locked", a, db) == "ok"
    assert check_device("locked", b, db) == "other"
    reset_device("locked", db)
    assert load_devices(db) == {}
    assert check_device("locked", b, db) == "bound"


def test_update_account_renames_and_keeps_roles_and_device(tmp_path, monkeypatch):
    from shared.auth import (add_user, check_login, load_devices, load_users, roles_of, update_account,
                             _save_devices)
    monkeypatch.setattr(auth, "ADMINS", {"boss"})
    monkeypatch.setattr(auth, "DEVICE_LOCKED", {"boss"})
    users, devices, roles = tmp_path / "users.json", tmp_path / "devices.json", tmp_path / "roles.json"
    add_user("boss", "secret1", users)
    add_user("other", "secret2", users)
    _save_devices({"boss": {"device": "h", "since": "x"}}, devices)
    assert update_account("boss", " chief ", None, users, devices, roles) == "chief"
    assert list(load_users(users)) == ["chief", "other"]                    # same place in the list
    assert check_login("chief", "secret1", load_users(users))               # password kept
    assert roles_of("chief", roles) == {"admin": True, "device_locked": True}
    assert roles_of("boss", roles) == {"admin": False, "device_locked": False}
    assert load_devices(devices) == {"chief": {"device": "h", "since": "x"}}
    update_account("chief", "chief", "newpass", users, devices, roles)      # password only
    assert check_login("chief", "newpass", load_users(users))


def test_update_account_refuses_bad_changes(tmp_path):
    import pytest
    from shared.auth import add_user, update_account
    users = tmp_path / "users.json"
    add_user("a", "secret1", users)
    add_user("b", "secret2", users)
    for new, pw in [("", None), ("x y", None), ("b", None), ("a", "123")]:
        with pytest.raises(ValueError):
            update_account("a", new, pw, users, tmp_path / "d.json", tmp_path / "r.json")
