import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ADMIN_HTML = ROOT / "ui" / "admin.html"
NODE = shutil.which("node")


pytestmark = pytest.mark.skipif(NODE is None, reason="node is required for admin UI script behavior tests")


def _run_node_assert(assertion_js: str) -> None:
    script = f"""
const assert = require('assert');
const fs = require('fs');
const vm = require('vm');
const html = fs.readFileSync({json.dumps(str(ADMIN_HTML))}, 'utf8');
const js = html.split('<script>', 2)[1].split('</script>', 1)[0];

function createClassList(initialHidden = false) {{
  return {{
    hidden: initialHidden,
    add(name) {{ if (name === 'hidden') this.hidden = true; }},
    remove(name) {{ if (name === 'hidden') this.hidden = false; }},
    toggle(name, force) {{
      if (name !== 'hidden') return;
      this.hidden = force === undefined ? !this.hidden : !!force;
    }},
    contains(name) {{
      return name === 'hidden' ? this.hidden : false;
    }},
  }};
}}

function createElement(id, extra = {{}}) {{
  return Object.assign({{
    id,
    value: '',
    textContent: '',
    innerHTML: '',
    style: {{}},
    dataset: {{}},
    disabled: false,
    children: [],
    classList: createClassList(false),
    appendChild(child) {{ this.children.push(child); }},
  }}, extra);
}}

const elements = new Map();
const queryElements = new Map();

function ensureElement(id, extra = {{}}) {{
  if (!elements.has(id)) elements.set(id, createElement(id, extra));
  return elements.get(id);
}}

function ensureQuery(selector) {{
  if (!queryElements.has(selector)) queryElements.set(selector, createElement(selector));
  return queryElements.get(selector);
}}

ensureElement('entryView', {{ classList: createClassList(false) }});
ensureElement('appView', {{ classList: createClassList(true) }});
ensureElement('entryStatus');
ensureElement('status');
ensureElement('entryAdminKey');
ensureElement('entryApiBase');
ensureElement('entryApiKey');
ensureElement('entryTenant');

const context = {{
  console,
  Date,
  setTimeout,
  clearTimeout,
  window: {{
    location: {{ origin: 'http://127.0.0.1:8080' }},
    addEventListener() {{}},
  }},
  document: {{
    getElementById(id) {{
      return ensureElement(id);
    }},
    querySelectorAll() {{
      return [];
    }},
    querySelector(selector) {{
      return ensureQuery(selector);
    }},
    createElement(tag) {{
      return createElement(tag);
    }},
  }},
  fetch: async () => ({{
    ok: true,
    json: async () => ({{ tenant_id: 'default', project_ids: [], user_ids: [], groups: [], memories: [] }}),
    text: async () => '',
  }}),
}};
context.global = context;
context.globalThis = context;
vm.createContext(context);
const exportCode = "\\n;globalThis.__codex = {{ state, verifyAdmin, post, normalizeBase }};";
vm.runInContext(js + exportCode, context);

(async () => {{
{assertion_js}
}})().catch((error) => {{
  console.error(error && error.stack ? error.stack : String(error));
  process.exit(1);
}});
"""
    result = subprocess.run([NODE, "-e", script], capture_output=True, text=True, cwd=ROOT)
    assert result.returncode == 0, result.stderr or result.stdout


def test_admin_ui_normalize_base_and_admin_headers() -> None:
    _run_node_assert(
        """
  assert.equal(context.__codex.normalizeBase(''), 'http://127.0.0.1:8080');
  assert.equal(context.__codex.normalizeBase('demo.internal/api/'), 'http://demo.internal/api');
  assert.equal(context.__codex.normalizeBase('https://service.example/x/'), 'https://service.example/x');
  assert.equal(context.__codex.normalizeBase('/proxy/'), 'http://127.0.0.1:8080/proxy/');

  let captured = null;
  context.fetch = async (url, options) => {
    captured = { url, options };
    return {
      ok: true,
      json: async () => ({ ok: true }),
      text: async () => '',
    };
  };

  context.__codex.state.config.base = 'http://api.example.test';
  context.__codex.state.config.apiKey = 'user-key';
  context.__codex.state.config.adminKey = 'admin-key';

  await context.__codex.post('/v1/admin/bootstrap', { tenant_id: 'default' }, { admin: true });

  assert.equal(captured.url, 'http://api.example.test/v1/admin/bootstrap');
  assert.equal(captured.options.headers['Content-Type'], 'application/json');
  assert.equal(captured.options.headers['X-API-Key'], 'user-key');
  assert.equal(captured.options.headers['X-Admin-Key'], 'admin-key');
  assert.equal(captured.options.body, JSON.stringify({ tenant_id: 'default' }));
        """
    )


def test_admin_ui_verify_admin_switches_view_and_sets_state() -> None:
    _run_node_assert(
        """
  const flags = { bootstrap: 0, stats: 0, shares: 0, memories: 0 };
  context.loadBootstrap = async () => { flags.bootstrap += 1; };
  context.loadStats = async () => { flags.stats += 1; };
  context.loadShares = async () => { flags.shares += 1; };
  context.loadMemories = async () => { flags.memories += 1; };

  context.document.getElementById('entryAdminKey').value = 'admin-key';
  context.document.getElementById('entryApiBase').value = 'memory.example.local/api/';
  context.document.getElementById('entryApiKey').value = 'plain-api-key';
  context.document.getElementById('entryTenant').value = 'tenant-x';

  await context.__codex.verifyAdmin();

  assert.equal(context.__codex.state.config.base, 'http://memory.example.local/api');
  assert.equal(context.__codex.state.config.apiKey, 'plain-api-key');
  assert.equal(context.__codex.state.config.adminKey, 'admin-key');
  assert.equal(context.__codex.state.config.tenant_id, 'tenant-x');

  assert.equal(flags.bootstrap, 1);
  assert.equal(flags.stats, 1);
  assert.equal(flags.shares, 1);
  assert.equal(flags.memories, 1);

  assert.equal(context.document.getElementById('entryView').classList.contains('hidden'), true);
  assert.equal(context.document.getElementById('appView').classList.contains('hidden'), false);
  assert.equal(context.document.getElementById('entryStatus').textContent, '正在验证管理员权限...');
  assert.match(context.document.getElementById('status').textContent, /验证成功，已进入后台。/);
        """
    )
