# ProExp User Guide

Version: `v0.4.0`

## 1. What ProExp is

ProExp helps teams capture, retrieve, and reuse troubleshooting experience.

Current user-side capabilities include:
- Registering, signing in, and resuming sessions automatically
- Viewing the current `session token` in the UI
- Creating, editing, searching, deleting, and restoring memories
- Creating either private memories or project-visible memories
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

### 3.3 Delete, restore, and readonly list

In the user memory view:
- delete marks a memory as `deprecated`
- restore brings it back from the deleted view
- project memories can be added to a readonly list without changing ownership

### 3.4 Conflict confirmation

If a memory you are trying to save:
- conflicts by exact title
- or looks too similar to an existing memory

ProExp does not expect blind overwrites.

Recommended behavior:
1. read the existing memory first
2. decide whether it should be updated
3. only force-create when the flow explicitly allows it for similarity conflicts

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

When creating a memory, users can choose:
- `private`
- `group`

If `group` is selected:
- the memory is saved into the current project
- project members can access it
- project admins can deprecate or restore it from the project view

### 4.3 Shares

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

### 4.4 Projects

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

## 6. How users get their token

After login:
- the top bar shows `Token: xxxx...xxxxxx`
- the UI provides a copy button
- the sidebar also shows a shortened token

This token is mainly used for:
- MCP facade user actions
- external automation scripts
- debugging and user-level API verification

## 7. How users work with MCP

The current MCP facade exposes only two tools:
- `help`
- `call`

### 7.1 Start with help

Recommended examples:
- `help(topic="overview")`
- `help(action="project_list", detail_level="guide")`
- `help(action="upload", detail_level="examples")`
- `help(action="search", detail_level="guide")`

### 7.2 Then execute calls

Common actions include:
- `auth_session`
- `project_list`
- `upload`
- `update`
- `search`
- `get`
- `share`
- `share_accept`
- `share_list`
- `list_user`
- `user_insights`
- `draft`
- `finalize_session`
- `commit`
- `feedback`

Examples:
- list current projects:
  - `call(action="project_list", arguments={"session_token":"<token>"})`
- search memories:
  - `call(action="search", arguments={"session_token":"<token>","query":"pnpm install EACCES","top_k":5})`
- get full content:
  - `call(action="get", arguments={"session_token":"<token>","memory_id":"..."})`
- upload a private memory:
  - `call(action="upload", arguments={"session_token":"<token>","title":"...","solutions":"...","trouble_shooting":"..."})`
- update your own memory:
  - `call(action="update", arguments={"session_token":"<token>","memory_id":"...","solutions":"..."})`

### 7.3 Token delivery modes

Supported options:
- pass `session_token` explicitly
- or set one of these environment variables on the MCP server process:
  - `PROEXP_MCP_SESSION_TOKEN`
  - `MCP_SESSION_TOKEN`

### 7.4 Common MCP gotchas

- `upload` always creates a private memory in `{user_id}_private_project`
- if you need a project-visible memory, use the Web UI or `/v1/memory/user/create`
- `search` returns lightweight hits; pair it with `get` for full content
- `retrieve` still exists for compatibility, but new integrations should prefer `search + get`

## 8. Common user scenarios

### 8.1 Create a memory

1. choose the current project
2. describe the issue and the working fix
3. choose private or project visibility
4. verify retrieval by searching it back

### 8.2 Conflict with an existing memory

1. fetch the existing memory first
2. do not overwrite blindly
3. reorganize the content into a better final version
4. update the existing memory explicitly

### 8.3 Add a project memory into the readonly list

1. find the target memory in the project view
2. click the readonly action
3. revisit it later from the readonly view

### 8.4 Accept a shared memory

1. inspect the incoming share
2. clone it into your own private memory if useful
3. dismiss it if you do not need it
4. note that the sender may revoke unprocessed shares

## 9. User-side cautions

- Do not casually expose your `session token`
- Project-visible memories are only visible to project members
- For the same issue, prefer updating an existing memory over creating repeated near-duplicates
- Use English error fragments and command names where possible during search
- If a project uses `apply` mode, join requests require admin approval
