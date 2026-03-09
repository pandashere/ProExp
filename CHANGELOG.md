# Changelog

## v0.5.0 - 2026-03-09

- Added user draft mailbox APIs and UI support for listing and deleting drafts.
- Added color-coded confidence display and click-to-edit confidence / heat in user and admin memory views.
- Removed the explicit 1–5 rating requirement from direct upload and defaulted internal rating handling to `4`.
- Changed the default confidence for new memories and drafts to `0.6`.
- Reworked duplicate-title handling so the service returns confirmation guidance instead of silently overwriting.
- Reworked similar-memory handling so the service returns explicit existing titles and IDs, plus a strong recommendation to inspect the existing memory first.
- Added `project_id` to retrieval results so cross-project memory edits can target the correct owning project.
- Updated user, admin, and release documentation to describe the new draft and conflict-confirmation workflows.

## v0.4.0 - 2026-03-08

- Added standard user and admin documentation.
- Added technical report and release notes.
- Consolidated MCP interface into facade-style `help` and `call`.
- Added MCP progressive disclosure flow.
- Added conflict confirmation and explicit update workflow.
- Added embedding space management, preview, and rebuild support.
- Added user token display/copy in UI and env-token fallback for MCP.
- Added HTTP MCP service support for Codex registration.
