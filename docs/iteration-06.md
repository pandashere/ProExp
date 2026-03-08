# Iteration 06 - UI Cleanup and Admin Mandatory Auth

Date: 2026-03-05

## Goals

1. Make User/Admin UI cleaner and easier to operate.
2. Ensure user panel requires explicit `user_id` input before any operation.
3. Enforce mandatory auth for admin APIs.

## Delivered

1. User UI refactor (`ui/user.html`)
- Rebuilt layout with sidebar + topbar + card panels.
- Reduced visual clutter and grouped actions by workflow.
- Added hard input check: `user_id` is required for all actions.
- User share list switched to user endpoint:
  - `POST /v1/memory/share/list`

2. Admin UI refactor (`ui/admin.html`)
- Rebuilt layout with dashboard-like sections.
- Added explicit `Admin Key` input and front-end mandatory check.
- All admin operations send `X-Admin-Key`.

3. Backend admin auth enforcement
- Added admin auth settings in `app/config.py`:
  - `admin_auth_enabled`
  - `admin_api_keys`
- Added `verify_admin_request_auth` in `app/auth.py`.
- Bound admin auth to all `/v1/admin/*` endpoints in `app/main.py`.

4. API update
- Added user-facing share listing endpoint:
  - `POST /v1/memory/share/list`

5. Docs and env updates
- Updated `.env.example` with admin auth config.
- Updated `README.md` with admin auth and new API usage examples.

## Tests

- Updated tests to include admin auth header where needed.
- Added admin auth behavior test:
  - admin endpoint returns `401` without admin key.
  - admin endpoint returns `200` with valid admin key.

## Notes

1. Default admin key in sample settings is `admin-change-me`; change it in production.
2. User panel remains non-auth by design, but now enforces explicit identity input.
