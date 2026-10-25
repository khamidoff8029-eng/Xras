"""Xras backend API tests.

Covers: auth (login/me/brute force), tenant isolation, customers/managers,
branches, devices (incl. rotate-key), tracks, playlists, announcements,
schedules, and Windows Player API (X-Device-Key).
"""
import os
import time
import uuid
import secrets
import requests
import pytest
from urllib.parse import urlsplit

BASE_URL = os.environ.get("XRAS_TEST_BACKEND_URL", "").rstrip("/")
API = f"{BASE_URL}/api"
TEST_MANAGER_PASSWORD = secrets.token_urlsafe(18)

# Provision these accounts only in an isolated test backend. No dotenv loading.
# Expected tenants: c_kahve and c_mavi; never point this suite at production.
def _test_credentials(prefix):
    return {'email': os.environ.get(prefix + '_EMAIL', ''),
            'password': os.environ.get(prefix + '_PASSWORD', '')}


ADMIN = _test_credentials('XRAS_TEST_ADMIN')
MGR_KAHVE = _test_credentials('XRAS_TEST_MANAGER_KAHVE')
MGR_MAVI = _test_credentials('XRAS_TEST_MANAGER_MAVI')
_mongo = urlsplit(os.environ.get('XRAS_TEST_MONGO_URL', ''))
OWNED_LOCAL = (_mongo.scheme == 'mongodb' and _mongo.hostname == '127.0.0.1'
               and not _mongo.username and not _mongo.password and ',' not in _mongo.netloc)
pytestmark = pytest.mark.skipif(
    not OWNED_LOCAL and (not BASE_URL or not all(c['email'] and c['password'] for c in (ADMIN, MGR_KAHVE, MGR_MAVI))),
    reason='Requires an explicitly provisioned isolated test URL and test accounts',
)


@pytest.fixture(scope='class', autouse=True)
def isolated_contract_backend():
    global API, ADMIN, MGR_KAHVE, MGR_MAVI
    if not OWNED_LOCAL:
        yield
        return
    from tests.http_contract_support import contract_backend
    with contract_backend() as (origin, credentials):
        API = origin + '/api'
        ADMIN = credentials['ADMIN']
        MGR_KAHVE = credentials['MANAGER_KAHVE']
        MGR_MAVI = credentials['MANAGER_MAVI']
        yield


def _login(creds):
    r = requests.post(f"{API}/auth/login", json=creds, timeout=15)
    assert r.status_code == 200, f"test login failed: HTTP {r.status_code}"
    return r.json()["access_token"]


def _h(tok):
    return {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}


def _activate_device(token, device_id, **extra):
    # Managers must assign a device to an active branch before activation.
    branch = requests.post(f"{API}/branches", headers=_h(token),
                           json={"name": "Synthetic activation branch"}, timeout=10)
    assert branch.status_code == 201
    response = requests.patch(f"{API}/devices/{device_id}", headers=_h(token),
        json={"branch_id": branch.json()["id"], "activated": True, **extra}, timeout=10)
    assert response.status_code == 200
    return response


@pytest.fixture(scope="class")
def admin_token():
    return _login(ADMIN)


@pytest.fixture(scope="class")
def kahve_token():
    return _login(MGR_KAHVE)


@pytest.fixture(scope="class")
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

class TestSessionRevocation:
    pytestmark = pytest.mark.skipif(not OWNED_LOCAL, reason="Synthetic owned backend only")
    def test_password_reset_rejects_old_api_and_audio_tokens(self, admin_token, kahve_token):
        new_password = secrets.token_urlsafe(24)
        response = requests.patch(f"{API}/users/u_ahmet", headers=_h(admin_token),
                                  json={"password": new_password}, timeout=10)
        assert response.status_code == 200
        assert requests.get(f"{API}/auth/me", headers=_h(kahve_token), timeout=10).status_code == 401
        assert requests.get(f"{API}/audio/track/t1", headers=_h(kahve_token), timeout=10).status_code == 401
        refreshed = _login({"email": MGR_KAHVE["email"], "password": new_password})
        assert requests.get(f"{API}/auth/me", headers=_h(refreshed), timeout=10).status_code == 200

    def test_admin_self_reset_revokes_own_session(self, admin_token):
        new_password = secrets.token_urlsafe(24)
        response = requests.patch(f"{API}/users/admin", headers=_h(admin_token),
                                  json={"password": new_password}, timeout=10)
        assert response.status_code == 200
        assert requests.get(f"{API}/auth/me", headers=_h(admin_token), timeout=10).status_code == 401
        refreshed = _login({"email": ADMIN["email"], "password": new_password})
        assert requests.get(f"{API}/auth/me", headers=_h(refreshed), timeout=10).status_code == 200


class TestSigningKeyRotation:
    pytestmark = pytest.mark.skipif(not OWNED_LOCAL, reason="Synthetic owned backend only")

    def test_synthetic_jwt_rotation_revokes_tokens_and_preserves_device_auth(self, admin_token, monkeypatch):
        branch = requests.post(f"{API}/branches", headers=_h(admin_token),
            json={"name": "Rotation test", "customer_id": "c_kahve"}, timeout=10).json()
        device = requests.post(f"{API}/devices", headers=_h(admin_token), json={"name": "Rotation test",
            "customer_id": "c_kahve", "branch_id": branch["id"], "activated": True}, timeout=10).json()
        monkeypatch.setenv('JWT_SECRET', secrets.token_urlsafe(48))
        assert requests.get(f"{API}/auth/me", headers=_h(admin_token), timeout=10).status_code == 401
        refreshed = _login(ADMIN)
        assert requests.get(f"{API}/auth/me", headers=_h(refreshed), timeout=10).status_code == 200
        assert requests.get(f"{API}/player/config", headers={"X-Device-Key": device["api_key"]}, timeout=10).status_code == 200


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
        assert c["manager_email"] == MGR_KAHVE["email"]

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
                                "password": TEST_MANAGER_PASSWORD, "customer_id": "c_kahve"}, timeout=10)
        assert r.status_code == 201
        # duplicate email -> 409
        r2 = requests.post(f"{API}/users/managers", headers=_h(admin_token),
                           json={"name": "TEST Mgr", "email": email,
                                 "password": TEST_MANAGER_PASSWORD, "customer_id": "c_kahve"}, timeout=10)
        assert r2.status_code == 409
        # invalid customer -> 404
        r3 = requests.post(f"{API}/users/managers", headers=_h(admin_token),
                           json={"name": "TEST Mgr", "email": f"TEST_{uuid.uuid4().hex[:6]}@x.com",
                                 "password": TEST_MANAGER_PASSWORD, "customer_id": "nope"}, timeout=10)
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
        assert rv.status_code == 422
        rv2 = requests.patch(f"{API}/devices/{did}", headers=_h(kahve_token),
                             json={"volume": -1}, timeout=10)
        assert rv2.status_code == 422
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
        ra = _activate_device(kahve_token, did, current_playlist_id="p_acoustic")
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


# ==================== NEW: audio upload / streaming / offline detection ====================

import io
import math
import struct


def _make_wav(seconds: float = 0.2, freq: int = 440, rate: int = 8000) -> bytes:
    """Generate a tiny mono 16-bit PCM WAV in-memory."""
    n = int(rate * seconds)
    samples = bytearray()
    for i in range(n):
        v = int(32767 * 0.2 * math.sin(2 * math.pi * freq * i / rate))
        samples += struct.pack("<h", v)
    data_size = len(samples)
    header = b"RIFF" + struct.pack("<I", 36 + data_size) + b"WAVE"
    header += b"fmt " + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16)
    header += b"data" + struct.pack("<I", data_size)
    return bytes(header + samples)


class TestAudioUpload:
    def test_upload_track_and_list_has_file(self, kahve_token):
        wav = _make_wav()
        files = {"file": ("TEST_song.wav", wav, "audio/wav")}
        data = {"title": "TEST_uploaded", "artist": "TEST_artist", "duration": "0:01"}
        r = requests.post(f"{API}/tracks/upload",
                          headers={"Authorization": f"Bearer {kahve_token}"},
                          files=files, data=data, timeout=60)
        assert r.status_code == 201, r.text
        j = r.json()
        assert j["has_file"] is True
        assert j["storage_path"]
        assert j["original_filename"] == "TEST_song.wav"
        assert j["size"] == len(wav)
        tid = j["id"]
        # visible in list
        rl = requests.get(f"{API}/tracks", headers=_h(kahve_token), timeout=10)
        row = [t for t in rl.json() if t["id"] == tid][0]
        assert row.get("has_file") is True
        # cleanup
        requests.delete(f"{API}/tracks/{tid}", headers=_h(kahve_token), timeout=10)

    def test_upload_rejects_bad_extension(self, kahve_token):
        files = {"file": ("bad.txt", b"hello", "text/plain")}
        r = requests.post(f"{API}/tracks/upload",
                          headers={"Authorization": f"Bearer {kahve_token}"},
                          files=files, data={"title": "TEST"}, timeout=15)
        assert r.status_code == 400

    def test_upload_rejects_empty(self, kahve_token):
        files = {"file": ("empty.wav", b"", "audio/wav")}
        r = requests.post(f"{API}/tracks/upload",
                          headers={"Authorization": f"Bearer {kahve_token}"},
                          files=files, data={"title": "TEST"}, timeout=15)
        assert r.status_code == 400

    def test_upload_rejects_oversize(self, kahve_token):
        big = b"\x00" * (25 * 1024 * 1024 + 10)
        files = {"file": ("huge.wav", big, "audio/wav")}
        r = requests.post(f"{API}/tracks/upload",
                          headers={"Authorization": f"Bearer {kahve_token}"},
                          files=files, data={"title": "TEST"}, timeout=120)
        assert r.status_code == 400


class TestAudioStreamingAuth:
    def test_track_streaming_matrix(self, admin_token, kahve_token, mavi_token):
        wav = _make_wav()
        r = requests.post(f"{API}/tracks/upload",
                          headers={"Authorization": f"Bearer {kahve_token}"},
                          files={"file": ("TEST.wav", wav, "audio/wav")},
                          data={"title": "TEST_stream"}, timeout=60)
        assert r.status_code == 201
        tid = r.json()["id"]
        try:
            # owner ok
            r_own = requests.get(f"{API}/audio/track/{tid}", headers=_h(kahve_token), timeout=30)
            assert r_own.status_code == 200
            assert r_own.content == wav
            # other tenant -> 404
            r_other = requests.get(f"{API}/audio/track/{tid}", headers=_h(mavi_token), timeout=15)
            assert r_other.status_code == 404
            # no auth -> 401
            r_no = requests.get(f"{API}/audio/track/{tid}", timeout=15)
            assert r_no.status_code == 401
            # xras admin -> 200
            r_adm = requests.get(f"{API}/audio/track/{tid}", headers=_h(admin_token), timeout=30)
            assert r_adm.status_code == 200
            # Query-string credentials are rejected; use the Authorization header.
            r_qp = requests.get(f"{API}/audio/track/{tid}?auth={kahve_token}", timeout=30)
            assert r_qp.status_code == 401
        finally:
            requests.delete(f"{API}/tracks/{tid}", headers=_h(kahve_token), timeout=10)

    def test_delete_track_removes_stream(self, kahve_token):
        r = requests.post(f"{API}/tracks/upload",
                          headers={"Authorization": f"Bearer {kahve_token}"},
                          files={"file": ("TEST.wav", _make_wav(), "audio/wav")},
                          data={"title": "TEST_del"}, timeout=60)
        tid = r.json()["id"]
        rd = requests.delete(f"{API}/tracks/{tid}", headers=_h(kahve_token), timeout=10)
        assert rd.status_code == 200
        r2 = requests.get(f"{API}/audio/track/{tid}", headers=_h(kahve_token), timeout=15)
        assert r2.status_code == 404


class TestDeviceAudioKey:
    def test_device_key_access(self, kahve_token, mavi_token):
        # upload track for kahve
        r = requests.post(f"{API}/tracks/upload",
                          headers={"Authorization": f"Bearer {kahve_token}"},
                          files={"file": ("TEST.wav", _make_wav(), "audio/wav")},
                          data={"title": "TEST_dev_stream"}, timeout=60)
        tid = r.json()["id"]
        # create+activate kahve device
        d = requests.post(f"{API}/devices", headers=_h(kahve_token),
                          json={"name": "TEST_audio_dev"}, timeout=10).json()
        did = d["id"]; kkey = d["api_key"]
        _activate_device(kahve_token, did)
        # non-activated device -> upload mavi device (activated=False by default)
        m = requests.post(f"{API}/devices", headers=_h(mavi_token),
                          json={"name": "TEST_mavi_dev"}, timeout=10).json()
        mkey = m["api_key"]
        try:
            # activated same-tenant -> 200
            r_ok = requests.get(f"{API}/audio/track/{tid}", headers={"X-Device-Key": kkey}, timeout=30)
            assert r_ok.status_code == 200
            # non-activated device -> 401
            r_na = requests.get(f"{API}/audio/track/{tid}", headers={"X-Device-Key": mkey}, timeout=15)
            assert r_na.status_code == 401
            # activate mavi device, then cross tenant -> 404
            _activate_device(mavi_token, m['id'])
            r_ct = requests.get(f"{API}/audio/track/{tid}", headers={"X-Device-Key": mkey}, timeout=15)
            assert r_ct.status_code == 404
        finally:
            requests.delete(f"{API}/devices/{did}", headers=_h(kahve_token), timeout=10)
            requests.delete(f"{API}/devices/{m['id']}", headers=_h(mavi_token), timeout=10)
            requests.delete(f"{API}/tracks/{tid}", headers=_h(kahve_token), timeout=10)


class TestAnnouncementAudio:
    def test_announcement_audio_lifecycle(self, kahve_token, mavi_token):
        # create announcement
        a = requests.post(f"{API}/announcements", headers=_h(kahve_token),
                          json={"name": "TEST_ann_audio"}, timeout=10).json()
        aid = a["id"]
        try:
            # attach audio
            r = requests.post(f"{API}/announcements/{aid}/audio",
                              headers={"Authorization": f"Bearer {kahve_token}"},
                              files={"file": ("v1.wav", _make_wav(), "audio/wav")}, timeout=60)
            assert r.status_code == 200
            assert r.json().get("has_file") is True
            path1 = r.json()["storage_path"]
            # owner stream
            r_st = requests.get(f"{API}/audio/announcement/{aid}", headers=_h(kahve_token), timeout=30)
            assert r_st.status_code == 200
            # other tenant -> 404
            r_ct = requests.get(f"{API}/audio/announcement/{aid}", headers=_h(mavi_token), timeout=15)
            assert r_ct.status_code == 404
            # replace with second upload; old file record must be soft-deleted
            r2 = requests.post(f"{API}/announcements/{aid}/audio",
                               headers={"Authorization": f"Bearer {kahve_token}"},
                               files={"file": ("v2.wav", _make_wav(seconds=0.3), "audio/wav")}, timeout=60)
            assert r2.status_code == 200
            path2 = r2.json()["storage_path"]
            assert path2 != path1
        finally:
            rd = requests.delete(f"{API}/announcements/{aid}", headers=_h(kahve_token), timeout=10)
            assert rd.status_code == 200


class TestPlayerStreamUrls:
    def test_playlist_and_announcement_stream_urls(self, kahve_token):
        # upload two tracks (one with file, one without)
        r1 = requests.post(f"{API}/tracks/upload",
                           headers={"Authorization": f"Bearer {kahve_token}"},
                           files={"file": ("TEST.wav", _make_wav(), "audio/wav")},
                           data={"title": "TEST_pl_with"}, timeout=60)
        tid_with = r1.json()["id"]
        r2 = requests.post(f"{API}/tracks", headers=_h(kahve_token),
                           json={"title": "TEST_pl_without"}, timeout=10)
        tid_without = r2.json()["id"]
        # create playlist
        p = requests.post(f"{API}/playlists", headers=_h(kahve_token),
                          json={"name": "TEST_pl_stream", "track_ids": [tid_with, tid_without]},
                          timeout=10).json()
        pid = p["id"]
        # create+activate device
        d = requests.post(f"{API}/devices", headers=_h(kahve_token),
                          json={"name": "TEST_stream_dev"}, timeout=10).json()
        did = d["id"]; key = d["api_key"]
        _activate_device(kahve_token, did, current_playlist_id=pid)
        # announcement with audio + schedule
        ann = requests.post(f"{API}/announcements", headers=_h(kahve_token),
                            json={"name": "TEST_pann"}, timeout=10).json()
        aid = ann["id"]
        requests.post(f"{API}/announcements/{aid}/audio",
                      headers={"Authorization": f"Bearer {kahve_token}"},
                      files={"file": ("a.wav", _make_wav(), "audio/wav")}, timeout=60)
        sch = requests.post(f"{API}/schedules", headers=_h(kahve_token),
                            json={"title": "TEST_sched", "type": "announcement", "ref_id": aid,
                                  "start_time": "08:00", "end_time": "09:00", "days": ["Pzt"]},
                            timeout=10).json()
        sid = sch["id"]
        try:
            rp = requests.get(f"{API}/player/playlist", headers={"X-Device-Key": key}, timeout=15)
            assert rp.status_code == 200
            tracks = rp.json()["tracks"]
            by_id = {t["id"]: t for t in tracks}
            assert by_id[tid_with]["stream_url"] == f"/api/audio/track/{tid_with}"
            assert by_id[tid_without]["stream_url"] is None
            ra = requests.get(f"{API}/player/announcements", headers={"X-Device-Key": key}, timeout=15)
            assert ra.status_code == 200
            ann_row = [a for a in ra.json()["announcements"] if a["id"] == aid][0]
            assert ann_row["stream_url"] == f"/api/audio/announcement/{aid}"
            assert isinstance(ann_row.get("schedules"), list)
            assert any(s.get("start_time") == "08:00" for s in ann_row["schedules"])
        finally:
            requests.delete(f"{API}/schedules/{sid}", headers=_h(kahve_token), timeout=10)
            requests.delete(f"{API}/announcements/{aid}", headers=_h(kahve_token), timeout=10)
            requests.delete(f"{API}/devices/{did}", headers=_h(kahve_token), timeout=10)
            requests.delete(f"{API}/playlists/{pid}", headers=_h(kahve_token), timeout=10)
            requests.delete(f"{API}/tracks/{tid_with}", headers=_h(kahve_token), timeout=10)
            requests.delete(f"{API}/tracks/{tid_without}", headers=_h(kahve_token), timeout=10)


class TestDeviceOfflineDetection:
    """Long test (~130s) validating auto-offline flip."""
    def test_heartbeat_offline_cycle(self, kahve_token):
        d = requests.post(f"{API}/devices", headers=_h(kahve_token),
                          json={"name": "TEST_offline_dev"}, timeout=10).json()
        did = d["id"]; key = d["api_key"]
        _activate_device(kahve_token, did)
        try:
            # heartbeat -> online
            rh = requests.post(f"{API}/player/heartbeat",
                               headers={"X-Device-Key": key, "Content-Type": "application/json"},
                               json={"ip": "1.2.3.4", "version": "1.0"}, timeout=10)
            assert rh.status_code == 200
            lst = requests.get(f"{API}/devices", headers=_h(kahve_token), timeout=10).json()
            row = [x for x in lst if x["id"] == did][0]
            assert row["status"] == "online"
            assert row.get("last_seen")
            # summary shows online
            sm = requests.get(f"{API}/dashboard/summary", headers=_h(kahve_token), timeout=10).json()
            online_before = sm["online_devices"]
            # wait > OFFLINE_AFTER (120s)
            time.sleep(130)
            lst2 = requests.get(f"{API}/devices", headers=_h(kahve_token), timeout=10).json()
            row2 = [x for x in lst2 if x["id"] == did][0]
            assert row2["status"] == "offline", f"expected offline after wait, got {row2['status']}"
            sm2 = requests.get(f"{API}/dashboard/summary", headers=_h(kahve_token), timeout=10).json()
            assert sm2["online_devices"] <= online_before
            # heartbeat again -> back online
            rh2 = requests.post(f"{API}/player/heartbeat",
                                headers={"X-Device-Key": key, "Content-Type": "application/json"},
                                json={"ip": "1.2.3.4", "version": "1.0"}, timeout=10)
            assert rh2.status_code == 200
            lst3 = requests.get(f"{API}/devices", headers=_h(kahve_token), timeout=10).json()
            row3 = [x for x in lst3 if x["id"] == did][0]
            assert row3["status"] == "online"
        finally:
            requests.delete(f"{API}/devices/{did}", headers=_h(kahve_token), timeout=10)
