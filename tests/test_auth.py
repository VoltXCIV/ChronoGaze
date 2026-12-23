import shared.auth as auth
from shared.auth import check_login, hash_password, locked_for, verify_password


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
    monkeypatch.setattr(auth, "ADMINS", set())
    monkeypatch.setattr(auth, "DEVICE_LOCKED", {"boss"})
    users, devices, roles = tmp_path / "users.json", tmp_path / "devices.json", tmp_path / "roles.json"
    add_user("boss", "secret1", users)
    add_user("other", "secret2", users)
    _save_devices({"boss": {"device": "h", "since": "x"}}, devices)
    assert update_account("boss", " chief ", None, users, devices, roles) == "chief"
    assert list(load_users(users)) == ["chief", "other"]                    # same place in the list
    assert check_login("chief", "secret1", load_users(users))               # password kept
    assert roles_of("chief", roles) == {"role": "User", "admin": False, "device_locked": True}
    assert roles_of("boss", roles)["role"] == "VIP"                         # old name: no default role back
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


def test_roles_create_account_and_set_role(tmp_path, monkeypatch):
    import pytest
    from shared.auth import check_login, create_account, load_users, role_of, set_role
    monkeypatch.setattr(auth, "ADMINS", {"boss"})
    monkeypatch.setattr(auth, "DEVICE_LOCKED", {"locked"})
    users, roles = tmp_path / "users.json", tmp_path / "roles.json"
    auth.add_user("boss", "secret1", users)
    assert role_of("boss", roles) == "Administrator" and role_of("locked", roles) == "User"
    assert role_of("someone", roles) == "VIP"                                # default
    roles.write_text('{"old": {"admin": false, "device_locked": true}}')     # pre-role entry
    assert role_of("old", roles) == "User"
    assert create_account(" newbie ", "abcd", "User", users, roles) == "newbie"
    assert check_login("newbie", "abcd", load_users(users)) and role_of("newbie", roles) == "User"
    for args in [("newbie", "abcd", "User"), ("x y", "abcd", "VIP"), ("z", "123", "VIP"), ("z", "abcd", "Boss")]:
        with pytest.raises(ValueError):
            create_account(*args, users, roles)
    set_role("newbie", "VIP", roles, users)
    assert role_of("newbie", roles) == "VIP"
    with pytest.raises(ValueError):                                          # last Administrator
        set_role("boss", "VIP", roles, users)
    set_role("newbie", "Administrator", roles, users)
    set_role("boss", "VIP", roles, users)                                    # now there is another one
    assert role_of("boss", roles) == "VIP"


def test_device_lock_is_separate_from_the_role(tmp_path, monkeypatch):
    from shared.auth import (check_device, create_account, load_devices, load_users, roles_of, set_device_lock,
                             set_role, update_account)
    users, roles, db = tmp_path / "users.json", tmp_path / "roles.json", tmp_path / "devices.json"
    monkeypatch.setattr(auth, "ROLES_PATH", roles)
    a, b = "a" * 32, "b" * 32
    roles.write_text('{"u": {"role": "User"}, "v": {"role": "VIP"}}')        # entries from before the setting
    assert roles_of("u")["device_locked"] and not roles_of("v")["device_locked"]
    set_device_lock("v", True, roles, db)                                    # a VIP can be locked
    assert roles_of("v") == {"role": "VIP", "admin": False, "device_locked": True}
    assert check_device("v", a, db) == "bound" and check_device("v", b, db) == "other"
    set_device_lock("v", True, roles, db)                                    # no change: device kept
    assert check_device("v", a, db) == "ok"
    set_role("v", "User", roles, users)
    set_role("v", "VIP", roles, users)                                       # a role change leaves the lock alone
    assert roles_of("v")["device_locked"]
    set_device_lock("v", False, roles, db)
    assert load_devices(db) == {} and check_device("v", b, db) == "ok"
    set_device_lock("u", False, roles, db)                                   # a User can be free
    assert roles_of("u")["role"] == "User" and check_device("u", b, db) == "ok"
    create_account("vip", "abcd", "VIP", users, roles, device_locked=True)
    create_account("usr", "abcd", "User", users, roles, device_locked=False)
    assert roles_of("vip")["device_locked"] and not roles_of("usr")["device_locked"]
    update_account("vip", "vip2", None, users, db, roles)                    # the lock moves with a rename
    assert "vip2" in load_users(users) and roles_of("vip2")["device_locked"]
