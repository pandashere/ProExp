# ProExp User Guide

Version: `v0.4.0`

## 1. What ProExp is

ProExp helps engineering teams capture, retrieve, and reuse troubleshooting experience.

User-side capabilities include:
- Signing in and browsing personal projects and memories
- Creating new private memories
- Searching existing memories
- Viewing full memory content
- Accepting readonly shares into personal private memories
- Viewing and copying the current `session token` from the UI

## 2. How users access the system

### 2.1 Web UI

Default user entry:
- `http://127.0.0.1:8080/ui/user`

Authentication:
- Register: enter username and password, then click register
- Login: enter username and password, then click login

After login, the page will:
- persist the current login state in browser storage
- restore user sessions automatically
- show the current user in the top bar and sidebar
- show a shortened `session token` plus a copy button

## 3. Key user concepts

### 3.1 Private project

Each user automatically gets a dedicated private project:
- `{user_id}_private_project`

When a user uploads a memory through MCP, it is written into this private project by default.

### 3.2 Memory submission

A memory should at least contain:
- `title`
- `solutions`
- `trouble_shooting`

Recommendations:
- Make the title specific and symptom-oriented
- Put the final working fix into `solutions`
- Put debugging notes and failed attempts into `trouble_shooting`
- Preserve English commands, package names, and original error strings for better retrieval quality

### 3.3 Conflict confirmation

If a memory you are trying to save:
- conflicts with an existing title
- or is too similar to an existing memory

ProExp does not expect users to overwrite blindly.

Recommended user behavior:
1. read the existing memory first
2. decide whether it should be updated
3. otherwise abandon or explicitly force-create only when similarity conflict allows it

## 4. How users search memories

### 4.1 Web UI search

In the user experience view:
- enter a query
- choose the project scope
- choose whether to include project-shared or shared memories
- click search

Good query ingredients:
- original error text
- command names
- framework names
- package names
- concrete symptoms

## 5. How users get their token

After login:
- the top bar shows `Token: xxxx...xxxxxx`
- the UI provides a copy button
- the sidebar also shows a shortened token

This token is mainly used for:
- MCP user-side tools
- external automation scripts
- debugging and user-level API verification

## 6. How users work with MCP

The current MCP facade exposes only two tools:
- `help`
- `call`

### 6.1 Start with help

Recommended examples:
- `help(topic="overview")`
- `help(action="project_list", detail_level="guide")`
- `help(action="upload", detail_level="examples")`

### 6.2 Then execute calls

Examples:
- list current user projects:
  - `call(action="project_list", arguments={})`
- search memories:
  - `call(action="search", arguments={"query":"pnpm install EACCES","top_k":5})`
- get full memory content:
  - `call(action="get", arguments={"memory_id":"..."})`
- upload a memory:
  - `call(action="upload", arguments={...})`
- update a memory:
  - `call(action="update", arguments={...})`

### 6.3 Token delivery modes

MCP user-side actions support:
- explicit `session_token`
- or MCP server environment variables:
  - `PROEXP_MCP_SESSION_TOKEN`
  - `MCP_SESSION_TOKEN`

## 7. Common user scenarios

### 7.1 Create a new memory

1. describe the issue and the working fix
2. save the memory
3. verify retrieval by searching it back

### 7.2 Existing memory conflict found

1. get the current memory content first
2. do not overwrite blindly
3. reorganize the content into a better final version
4. update the existing memory explicitly

### 7.3 Accept a shared memory

1. inspect the incoming share
2. convert it into a private copy if it is useful
3. maintain and edit it independently afterwards

## 8. User-side cautions

- Do not casually expose your token
- Avoid creating many duplicate memories with the same title
- For the same underlying issue, prefer updating a current memory over creating repeated near-duplicates
- Use English error fragments and command names where possible during search
