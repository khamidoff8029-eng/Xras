"""Xras backend API tests.

Covers: auth (login/me/brute force), tenant isolation, customers/managers,
branches, devices (incl. rotate-key), tracks, playlists, announcements,
schedules, and Windows Player API (X-Device-Key).
"""
import os
import time
import uuid
import requests
import pytest

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://xras-dashboard.preview.emergentagent.com").rstrip("/")
API = f"{BASE_URL}/api"

ADMIN = {"email": "khamidoff8029@gmail.com", "password": "Xras2026!"}
MGR_KAHVE = {"email": "ahmet@kahvedunyasi.com", "password": "Kahve2026!"}
MGR_MAVI = {"email": "ceren@mavi.com", "password": "Mavi2026!"}


def _login(creds):
    r = requests.post(f"{API}/auth/login", json=creds, timeout=15)
    assert r.status_code == 200, f"login failed for {creds['email']}: {r.status_code} {r.text}"
    return r.json()["access_token"]


def _h(tok):
    return {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}


@pytest.fixture(scope="session")
def admin_token():
    return _login(ADMIN)


@pytest.fixture(scope="session")
def kahve_token():
    return _login(MGR_KAHVE)


@pytest.fixture(scope="session")
def mavi_token():
    return _login(MGR_MAVI)


# ---------- auth ----------

class TestAuth:
    def test_admin_login(self):
        r = requests.post(f"{API}/auth/login", json=ADMIN, timeout=15)
        assert r.status_code == 200
        j = r.json()
        assert "access_token" in j and j["token_type"] == "bearer"
        assert j["user"]["role"] == "xras"
        assert j["user"]["email"] == ADMIN["email"]

    def test_me(self, admin_token):
        r = requests.get(f"{API}/auth/me", headers=_h(admin_token), timeout=10)
        assert r.status_code == 200
        assert r.json()["role"] == "xras"

    def test_wrong_password_401(self):
        r = requests.post(f"{API}/auth/login", json={"email": ADMIN["email"], "password": "wrong!"}, timeout=10)
        assert r.status_code == 401

    def test_manager_login_kahve(self):
        r = requests.post(f"{API}/auth/login", json=MGR_KAHVE, timeout=10)
        assert r.status_code == 200
        u = r.json()["user"]
        assert u["role"] == "manager"
        assert u["customer_id"] == "c_kahve"

    def test_manager_login_mavi(self):
        r = requests.post(f"{API}/auth/login", json=MGR_MAVI, timeout=10)
        assert r.status_code == 200
        assert r.json()["user"]["customer_id"] == "c_mavi"


# ---------- tenant isolation ----------

class TestTenantIsolation:
    def test_kahve_branches_only(self, kahve_token):
        r = requests.get(f"{API}/branches", headers=_h(kahve_token), timeout=10)
        assert r.status_code == 200
        rows = r.json()
        assert len(rows) == 3
        assert all(b["customer_id"] == "c_kahve" for b in rows)

    def test_kahve_devices_only(self, kahve_token):
        r = requests.get(f"{API}/devices", headers=_h(kahve_token), timeout=10)
        assert r.status_code == 200
        rows = r.json()
        assert len(rows) == 3
        assert all(d["customer_id"] == "c_kahve" for d in rows)
        assert all("api_key" not in d for d in rows)  # must not leak

    def test_kahve_playlists_only(self, kahve_token):
        r = requests.get(f"{API}/playlists", headers=_h(kahve_token), timeout=10)
        assert r.status_code == 200
        assert len(r.json()) == 2

    def test_kahve_announcements_only(self, kahve_token):
        r = requests.get(f"{API}/announcements", headers=_h(kahve_token), timeout=10)
        assert r.status_code == 200
        assert len(r.json()) == 2

    def test_kahve_schedules_only(self, kahve_token):
        r = requests.get(f"{API}/schedules", headers=_h(kahve_token), timeout=10)
        assert r.status_code == 200
        assert len(r.json()) == 2

    def test_kahve_tracks_only(self, kahve_token):
        r = requests.get(f"{API}/tracks", headers=_h(kahve_token), timeout=10)
        assert r.status_code == 200
        assert len(r.json()) == 4

    def test_manager_customers_403(self, kahve_token):
        r = requests.get(f"{API}/customers", headers=_h(kahve_token), timeout=10)
        assert r.status_code == 403

    def test_cross_tenant_patch_branch_404(self, kahve_token):
        # b_alsancak belongs to c_mavi
        r = requests.patch(f"{API}/branches/b_alsancak",
                           headers=_h(kahve_token),
                           json={"name": "hacked"}, timeout=10)
        assert r.status_code == 404

    def test_cross_tenant_patch_device_404(self, kahve_token, mavi_token):
        # get a mavi device id
        r = requests.get(f"{API}/devices", headers=_h(mavi_token), timeout=10)
        mavi_dev_id = r.json()[0]["id"]
        r2 = requests.patch(f"{API}/devices/{mavi_dev_id}",
                            headers=_h(kahve_token),
                            json={"volume": 10}, timeout=10)
        assert r2.status_code == 404

    def test_customer_id_stamping_ignored(self, kahve_token):
        # Try to create a branch for c_mavi using manager A token
        r = requests.post(f"{API}/branches",
                          headers=_h(kahve_token),
                          json={"name": "TEST_stamp", "customer_id": "c_mavi"}, timeout=10)
        assert r.status_code == 201
        b = r.json()
        assert b["customer_id"] == "c_kahve"
        # cleanup
        requests.delete(f"{API}/branches/{b['id']}", headers=_h(kahve_token), timeout=10)


# ---------- customers (admin) ----------

class TestCustomers:
    def test_list_customers(self, admin_token):
        r = requests.get(f"{API}/customers", headers=_h(admin_token), timeout=10)
        assert r.status_code == 200
        rows = r.json()
        assert len(rows) >= 4
        c = [x for x in rows if x["id"] == "c_kahve"][0]
        assert "branch_count" in c and "device_count" in c
        assert c["branch_count"] == 3
        assert c["manager_email"] == "ahmet@kahvedunyasi.com"

    def test_customer_crud(self, admin_token):
        payload = {"name": "TEST_Cust", "contact_email": "t@t.com"}
        r = requests.post(f"{API}/customers", headers=_h(admin_token), json=payload, timeout=10)
        assert r.status_code == 201
        cid = r.json()["id"]
        r2 = requests.patch(f"{API}/customers/{cid}", headers=_h(admin_token),
                            json={"name": "TEST_Cust2"}, timeout=10)
        assert r2.status_code == 200
        assert r2.json()["name"] == "TEST_Cust2"
        r3 = requests.delete(f"{API}/customers/{cid}", headers=_h(admin_token), timeout=10)
        assert r3.status_code == 200

    def test_create_manager_and_dupe(self, admin_token):
        email = f"TEST_mgr_{uuid.uuid4().hex[:8]}@x.com"
        r = requests.post(f"{API}/users/managers", headers=_h(admin_token),
                          json={"name": "TEST Mgr", "email": email,
                                "password": "Pass123!", "customer_id": "c_kahve"}, timeout=10)
        assert r.status_code == 201
        # duplicate email -> 409
        r2 = requests.post(f"{API}/users/managers", headers=_h(admin_token),
                           json={"name": "TEST Mgr", "email": email,
                                 "password": "Pass123!", "customer_id": "c_kahve"}, timeout=10)
        assert r2.status_code == 409
        # invalid customer -> 404
        r3 = requests.post(f"{API}/users/managers", headers=_h(admin_token),
                           json={"name": "TEST Mgr", "email": f"TEST_{uuid.uuid4().hex[:6]}@x.com",
                                 "password": "Pass123!", "customer_id": "nope"}, timeout=10)
        assert r3.status_code == 404


# ---------- branches ----------

class TestBranches:
    def test_branch_crud_and_delete_conflict(self, kahve_token):
        r = requests.post(f"{API}/branches", headers=_h(kahve_token),
                         json={"name": "TEST_br", "city": "İstanbul"}, timeout=10)
        assert r.status_code == 201
        bid = r.json()["id"]
        # create device attached
        rd = requests.post(f"{API}/devices", headers=_h(kahve_token),
                           json={"name": "TEST_dev", "branch_id": bid}, timeout=10)
        assert rd.status_code == 201
        did = rd.json()["id"]
        # delete branch should 409
        r_del = requests.delete(f"{API}/branches/{bid}", headers=_h(kahve_token), timeout=10)
        assert r_del.status_code == 409
        # remove device
        requests.delete(f"{API}/devices/{did}", headers=_h(kahve_token), timeout=10)
        r_del2 = requests.delete(f"{API}/branches/{bid}", headers=_h(kahve_token), timeout=10)
        assert r_del2.status_code == 200


# ---------- devices ----------

class TestDevices:
    def test_device_create_returns_key_once_and_list_hides(self, kahve_token):
        r = requests.post(f"{API}/devices", headers=_h(kahve_token),
                         json={"name": "TEST_dev_key"}, timeout=10)
        assert r.status_code == 201
        d = r.json()
        assert d["api_key"].startswith("xpk_")
        assert d["device_uid"].startswith("WIN-PLAYER-")
        did = d["id"]
        # list must not include api_key
        r2 = requests.get(f"{API}/devices", headers=_h(kahve_token), timeout=10)
        found = [x for x in r2.json() if x["id"] == did][0]
        assert "api_key" not in found
        # invalid volume
        rv = requests.patch(f"{API}/devices/{did}", headers=_h(kahve_token),
                            json={"volume": 200}, timeout=10)
        assert rv.status_code == 400
        rv2 = requests.patch(f"{API}/devices/{did}", headers=_h(kahve_token),
                             json={"volume": -1}, timeout=10)
        assert rv2.status_code == 400
        # rotate-key
        rk = requests.post(f"{API}/devices/{did}/rotate-key", headers=_h(kahve_token), timeout=10)
        assert rk.status_code == 200
        assert rk.json()["api_key"].startswith("xpk_")
        assert rk.json()["api_key"] != d["api_key"]
        # cleanup
        requests.delete(f"{API}/devices/{did}", headers=_h(kahve_token), timeout=10)

    def test_branch_already_has_device_409(self, kahve_token):
        # b_nis already has d1 attached
        r = requests.post(f"{API}/devices", headers=_h(kahve_token),
                         json={"name": "TEST_conflict", "branch_id": "b_nis"}, timeout=10)
        assert r.status_code == 409


# ---------- tracks / playlists ----------

class TestPlaylists:
    def test_playlist_get_ordered_tracks(self, kahve_token):
        r = requests.get(f"{API}/playlists/p_acoustic", headers=_h(kahve_token), timeout=10)
        assert r.status_code == 200
        j = r.json()
        assert [t["id"] for t in j["tracks"]] == ["t1", "t2", "t4"]

    def test_playlist_crud(self, kahve_token):
        r = requests.post(f"{API}/playlists", headers=_h(kahve_token),
                         json={"name": "TEST_pl", "track_ids": []}, timeout=10)
        assert r.status_code == 201
        pid = r.json()["id"]
        r2 = requests.patch(f"{API}/playlists/{pid}", headers=_h(kahve_token),
                           json={"name": "TEST_pl2", "track_ids": ["t1"]}, timeout=10)
        assert r2.status_code == 200
        assert r2.json()["track_ids"] == ["t1"]
        r3 = requests.delete(f"{API}/playlists/{pid}", headers=_h(kahve_token), timeout=10)
        assert r3.status_code == 200

    def test_track_crud_removes_from_playlist(self, kahve_token):
        # create track
        r = requests.post(f"{API}/tracks", headers=_h(kahve_token),
                         json={"title": "TEST_track"}, timeout=10)
        assert r.status_code == 201
        tid = r.json()["id"]
        # create playlist with track
        rp = requests.post(f"{API}/playlists", headers=_h(kahve_token),
                          json={"name": "TEST_pl_track", "track_ids": [tid]}, timeout=10)
        pid = rp.json()["id"]
        # delete track
        rd = requests.delete(f"{API}/tracks/{tid}", headers=_h(kahve_token), timeout=10)
        assert rd.status_code == 200
        # verify removed
        rp2 = requests.get(f"{API}/playlists/{pid}", headers=_h(kahve_token), timeout=10)
        assert tid not in rp2.json().get("track_ids", [])
        requests.delete(f"{API}/playlists/{pid}", headers=_h(kahve_token), timeout=10)


# ---------- announcements ----------

class TestAnnouncements:
    def test_announcement_crud(self, kahve_token):
        r = requests.post(f"{API}/announcements", headers=_h(kahve_token),
                         json={"name": "TEST_ann", "priority": 5,
                               "target_branch_ids": ["b_nis"]}, timeout=10)
        assert r.status_code == 201
        aid = r.json()["id"]
        r2 = requests.patch(f"{API}/announcements/{aid}", headers=_h(kahve_token),
                           json={"name": "TEST_ann2", "priority": 6,
                                 "target_branch_ids": []}, timeout=10)
        assert r2.status_code == 200
        r3 = requests.delete(f"{API}/announcements/{aid}", headers=_h(kahve_token), timeout=10)
        assert r3.status_code == 200

    def test_announcement_cross_tenant_branch_400(self, kahve_token):
        r = requests.post(f"{API}/announcements", headers=_h(kahve_token),
                         json={"name": "TEST_bad", "target_branch_ids": ["b_alsancak"]},
                         timeout=10)
        assert r.status_code == 400


# ---------- schedules ----------

class TestSchedules:
    def test_schedule_crud_and_validation(self, kahve_token):
        # invalid type
        r = requests.post(f"{API}/schedules", headers=_h(kahve_token),
                         json={"title": "TEST_s", "type": "bogus", "ref_id": "p_acoustic",
                               "start_time": "08:00"}, timeout=10)
        assert r.status_code == 400
        # invalid ref_id
        r2 = requests.post(f"{API}/schedules", headers=_h(kahve_token),
                          json={"title": "TEST_s", "type": "playlist", "ref_id": "nope",
                                "start_time": "08:00"}, timeout=10)
        assert r2.status_code == 400
        # valid
        r3 = requests.post(f"{API}/schedules", headers=_h(kahve_token),
                          json={"title": "TEST_s", "type": "playlist", "ref_id": "p_acoustic",
                                "start_time": "08:00", "end_time": "09:00", "days": ["Pzt"]},
                          timeout=10)
        assert r3.status_code == 201
        sid = r3.json()["id"]
        requests.delete(f"{API}/schedules/{sid}", headers=_h(kahve_token), timeout=10)


# ---------- player API ----------

class TestPlayerAPI:
    def test_player_flow(self, kahve_token):
        # create device (not activated)
        r = requests.post(f"{API}/devices", headers=_h(kahve_token),
                         json={"name": "TEST_player"}, timeout=10)
        assert r.status_code == 201
        d = r.json()
        did = d["id"]
        api_key = d["api_key"]
        # heartbeat before activation -> 403
        rh = requests.post(f"{API}/player/heartbeat",
                          headers={"X-Device-Key": api_key, "Content-Type": "application/json"},
                          json={"ip": "1.2.3.4", "version": "1.0"}, timeout=10)
        assert rh.status_code == 403
        # activate
        ra = requests.patch(f"{API}/devices/{did}", headers=_h(kahve_token),
                           json={"activated": True, "current_playlist_id": "p_acoustic"}, timeout=10)
        assert ra.status_code == 200
        # heartbeat ok
        rh2 = requests.post(f"{API}/player/heartbeat",
                           headers={"X-Device-Key": api_key, "Content-Type": "application/json"},
                           json={"ip": "1.2.3.4", "version": "1.0"}, timeout=10)
        assert rh2.status_code == 200
        assert "server_time" in rh2.json()
        # config
        rc = requests.get(f"{API}/player/config", headers={"X-Device-Key": api_key}, timeout=10)
        assert rc.status_code == 200
        assert rc.json()["playlist"] is not None
        # playlist
        rp = requests.get(f"{API}/player/playlist", headers={"X-Device-Key": api_key}, timeout=10)
        assert rp.status_code == 200
        assert len(rp.json()["tracks"]) == 3
        # announcements - should include c_kahve globals
        ran = requests.get(f"{API}/player/announcements", headers={"X-Device-Key": api_key}, timeout=10)
        assert ran.status_code == 200
        anns = ran.json()["announcements"]
        assert all(a["customer_id"] == "c_kahve" for a in anns)
        # bad key
        rb = requests.get(f"{API}/player/config", headers={"X-Device-Key": "xpk_bad"}, timeout=10)
        assert rb.status_code == 401
        # cleanup
        requests.delete(f"{API}/devices/{did}", headers=_h(kahve_token), timeout=10)


# ---------- brute force (run last, uses fake email to not lock real user) ----------

class TestZBruteForce:
    def test_brute_force_lockout(self):
        fake = {"email": f"nonexistent_{uuid.uuid4().hex[:6]}@x.com", "password": "x"}
        codes = []
        for _ in range(7):
            r = requests.post(f"{API}/auth/login", json=fake, timeout=10)
            codes.append(r.status_code)
        # After 5 failures, subsequent should hit 429
        assert 429 in codes, f"Expected 429 in {codes}"
