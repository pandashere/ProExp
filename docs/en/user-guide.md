# ProExp User Guide

Version: `v0.5.0`

## 1. What ProExp is

ProExp helps teams capture, retrieve, and reuse troubleshooting experience.

Current user-side capabilities include:
- Registering, signing in, and resuming sessions automatically
- Viewing the current `session token` in the UI
- Creating, editing, searching, deleting, and restoring memories
- Creating either private memories or project-visible memories
- Opening a draft mailbox to inspect and delete drafts
- Browsing readonly memories, incoming shares, and project-shared memories
- Sharing memories to another user or to a project
- Creating projects, requesting to join projects, leaving projects, and handling project-admin workflows

## 2. How users access the system

### 2.1 Web UI

Default user entry:
- `http://127.0.0.1:8080/ui/user`

Authentication:
- Register: enter username and password, then click register
- Login: enter username and password, then click login

After login, the page will:
- persist the current login state in browser storage
- restore the current session automatically
- show the current user and current project in the UI
- show a shortened `session token` plus a copy button
- load project memberships, roles, pending join counts, and memory/share counters

### 2.2 Password change and logout

The user sidebar exposes:
- change password
- logout

These map to:
- `/v1/auth/change-password`
- `/v1/auth/logout`

## 3. Key user concepts

### 3.1 Private project

Each user automatically gets a dedicated private project:
- `{user_id}_private_project`

The MCP `upload` action always writes into this private project.

### 3.2 Current project and visibility

The current repository mainly uses two visibility scopes:
- `private`: visible to the owner only
- `group`: visible to members of the current project

Users may also see:
- readonly shares created through `/v1/memory/share`
- memories bookmarked into their readonly list through `/v1/memory/bookmark`
- private copies accepted from shares through `/v1/memory/share/accept`

Important:
- project-scoped visibility is based on `project_id`
- the old standalone `group_id` route model is no longer the active operational path

### 3.3 Default rating, confidence, and heat

Starting with `v0.5.0`:
- direct upload no longer asks the user to provide an explicit `1–5` rating
- the service now defaults internal rating behavior to `4`
- new memories and drafts default to `60%` confidence

In user memory lists:
- confidence is color-coded by range
- heat is shown with both a number and a small bar indicator
- for memories you own, both confidence and heat can be edited directly by clicking them

### 3.4 Delete, restore, and readonly list

In the user memory view:
- delete marks a memory as `deprecated`
- restore brings it back from the deleted view
- project memories can be added to a readonly list without changing ownership

### 3.5 Draft mailbox

The draft workflow still exists:
- `/v1/memory/draft` creates a draft
- `/v1/memory/commit` turns a draft into a committed memory

To avoid “drafts can be created but not managed”, the user UI now includes a draft mailbox:
- users can inspect their own drafts
- users can filter drafts by project or status
- users can delete drafts they no longer need

Deleting a draft only affects the draft record. It does not delete an already committed memory.

### 3.6 Conflict confirmation

If a memory you are trying to save:
- conflicts by exact title
- or looks too similar to an existing memory

ProExp no longer overwrites or merges silently. It returns an explicit confirmation flow.

#### Exact title conflict

When the title is exactly the same:
- the system returns the existing memory title and `memory_id`
- the user is expected to inspect that memory first
- the existing memory should be updated only after explicit user confirmation

#### Similar memory conflict

When the title or content is highly similar to an existing memory:
- the system explicitly returns similar memory titles and `memory_id`s
- it strongly recommends retrieving the existing memory and refining that existing summary first
- this decision should ideally be confirmed by the user personally, not made by the agent alone
- only after explicit user confirmation should a new memory still be created

## 4. What the Web UI supports

### 4.1 Dashboard

The dashboard shows:
- personal memory count
- incoming share count
- project/shared memory count
- current project
- scope distribution and hot memories

It also supports:
- quick search
- toggling project/shared scopes
- jumping into the memory or share views

### 4.2 My memories

The “My Memories” view supports:
- direct creation
- editing
- keyword search
- switching among own / readonly / deleted views
- deleting and restoring memories
- click-to-edit confidence and heat for owned memories

When creating a memory, users can choose:
- `private`
- `group`

If `group` is selected:
- the memory is saved into the current project
- project members can access it
- project admins can deprecate or restore it from the project view

### 4.3 Draft mailbox

The draft mailbox supports:
- listing draft title, project, status, confidence, and update time
- previewing draft content
- deleting drafts that are no longer needed

This page is intentionally lightweight. Its goal is simply to make drafts visible and removable.

### 4.4 Shares

The share view supports:
- listing incoming shares
- listing outgoing shares
- cloning an incoming share into a private memory
- dismissing an incoming share
- revoking an outgoing share
- creating readonly shares to a user or a project

Targets supported:
- `to_user_id`
- `to_project_id`

### 4.5 Projects

The project view supports:
- listing current memberships
- creating a project
- requesting to join a project
- leaving a project
- browsing project-shared memories
- browsing memories shared into the current project

If the current user is a project admin, the page also supports:
- changing join mode: `apply` or `open`
- reviewing join requests
- deprecating or restoring project memories

## 5. How users search memories

### 5.1 Web UI search

In the dashboard or memory views, users can:
- enter a query
- choose current-project or all-project scope
- decide whether to include project memories
- decide whether to include shared / readonly memories
- run the search

Good query ingredients:
- original error text
- command names
- framework names
- package names
- concrete symptoms

### 5.2 How to use the results

Look at these fields first:
- title
- score
- solution summary
- troubleshooting summary
- source type (own / project / share)

If an existing memory already matches:
- read it first
- then decide whether a new memory is still necessary
- when a conflict confirmation appears, follow it and inspect the existing memory before continuing

## 6. How users get their token

After login:
- the top bar shows `Token: xxxx...xxxxxx`
- the UI provides a copy button
- the sidebar also shows a shortened token

This token is mainly used for:
- MCP facade user actions
- external automation scripts
- debugging and user-level API verification

## 7. Common user scenarios

### 7.1 Create a new memory

1. Open “My Memories”
2. Fill in the title, solutions, and troubleshooting notes
3. Choose whether the memory is private or project-visible
4. Save it
5. If a conflict confirmation appears, inspect the existing memory first, then decide whether to update or create a new one

### 7.2 Adjust confidence or heat

1. Open “My Memories” or a project memory list
2. Find a memory that you own
3. Click the confidence or heat value directly
4. Enter the new value and confirm

### 7.3 Clean up drafts

1. Open “Draft Mailbox”
2. Filter by project or status if needed
3. Inspect the draft details
4. Delete drafts you no longer need
