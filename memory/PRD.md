# Xras — Centralized Music & Announcement Management System

## Original Problem Statement
Web-based management dashboard "Xras": centralized music & announcement management for businesses with customers, branches, and Windows Player devices. Roles: Xras (central admin) → Manager (per business) → Branches → one Windows Player device per branch. Managers only see their own business data. Turkish UI, navy #0F172A / gold #C5A059 / off-white #FAF9F6.

## Architecture
- **Backend**: FastAPI + MongoDB (motor), JWT Bearer auth (bcrypt), `/api` prefix
  - Auth: login (brute-force lockout: 5 fails → 15min, email-keyed), /me
  - Tenant isolation: `tenant_query` / `get_tenant_doc` enforce customer_id from JWT; managers never trust client-sent customer_id; cross-tenant access → 404
  - RBAC: `xras` (platform) vs `manager` (tenant); XRAS-only: customers CRUD, manager account creation
  - Collections: users, customers, branches, devices, tracks, playlists, announcements, schedules, login_attempts
- **Windows Player API** (`X-Device-Key` auth): POST /api/player/heartbeat, GET /api/player/config, /playlist, /announcements — device can only reach its own customer data; activation gate
- **Frontend**: React + shadcn/ui; AuthContext (Bearer token in localStorage, axios interceptor, 401 → /giris); role-aware sidebar; shared FormDialog/ConfirmDelete CRUD components

## Implemented (June 2026 — backend foundation iteration)
- Real JWT auth replacing demo login (admin: khamidoff8029@gmail.com)
- MongoDB persistence for all entities with relationships (customer→branches→devices, customer→tracks/playlists/announcements/schedules)
- Full functional CRUD on all pages (create/edit/delete dialogs, one-time device API key display, key rotation)
- Device model ready for Player: device_uid, api_key, status, last_seen, current_playlist_id, volume, activated
- Playlists: ordered track_ids, active flag, assign to device via current_playlist_id
- Announcements: message_text, priority, target branches/devices, active flag
- Schedules: type (playlist/announcement), ref validation, start/end time, days, targets, active flag
- Seed data: 4 customers, 2 managers, 8 branches, 8 devices, 8 tracks, 5 playlists, 4 announcements, 4 schedules
- Test results: 29/29 backend pytest (iteration_2 fixed lockout + ordering bugs), frontend flows 100%

## Backlog
- **P0**: Windows desktop Player app (consume /api/player/* with api_key, heartbeat loop, local playback)
- **P1**: Real audio file upload/storage for tracks & announcements; TTS for message_text
- **P1**: Device offline auto-detection (heartbeat staleness sweeper → status=offline)
- **P1**: Token refresh flow (currently 24h access token, re-login on expiry)
- **P2**: Pagination on list endpoints; audit log; server.py modularization (routers/models/seed split)
- **P2**: Password reset flow (forgot/reset), email notifications
