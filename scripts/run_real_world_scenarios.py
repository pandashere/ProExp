#!/usr/bin/env python3
from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from sqlalchemy import delete

from app import db as db_module
from app.config import get_settings
from app.db import initialize_database
from app.models import MemoryEmbedding

BASE_URL = os.getenv('EMBEDDING_BASE_URL', 'https://dashscope.aliyuncs.com/compatible-mode/v1').rstrip('/')
API_KEY = os.getenv('EMBEDDING_API_KEY') or os.getenv('LLM_API_KEY') or ''
ADMIN_KEY = 'admin-change-me'
MODELS = ['text-embedding-v4', 'text-embedding-v3', 'text-embedding-v2']
TRANSCRIPT_PATH = Path('/tmp/proexp_real_world_scenarios.json')


def require_key() -> None:
    if not API_KEY:
        raise SystemExit('EMBEDDING_API_KEY or LLM_API_KEY is required')


def free_port() -> int:
    with closing(socket.socket(socket.AF_INET, socket.SOCK_STREAM)) as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def probe_dimension(model: str) -> int:
    headers = {'Authorization': f'Bearer {API_KEY}', 'Content-Type': 'application/json'}
    with httpx.Client(timeout=30) as client:
        resp = client.post(f'{BASE_URL}/embeddings', headers=headers, json={'model': model, 'input': 'dimension probe'})
        resp.raise_for_status()
        return len(resp.json()['data'][0]['embedding'])


def start_http_server(database_url: str, model: str, port: int) -> tuple[subprocess.Popen, Path]:
    log_path = Path(tempfile.mkstemp(prefix=f'proexp-http-{model}-', suffix='.log')[1])
    env = {
        **os.environ,
        'DATABASE_URL': database_url,
        'DATABASE_ENABLE_PGVECTOR': 'false',
        'ADMIN_API_KEYS': ADMIN_KEY,
        'EMBEDDING_BASE_URL': BASE_URL,
        'EMBEDDING_API_KEY': API_KEY,
        'EMBEDDING_MODEL': model,
        'EMBEDDING_DIMENSION': str(probe_dimension(model)),
        'LLM_API_KEY': '',
    }
    with log_path.open('w', encoding='utf-8') as handle:
        proc = subprocess.Popen(
            ['uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', str(port)],
            cwd=str(ROOT),
            env=env,
            stdout=handle,
            stderr=subprocess.STDOUT,
        )
    deadline = time.time() + 40
    last_error = None
    while time.time() < deadline:
        try:
            resp = httpx.get(f'http://127.0.0.1:{port}/health', timeout=2)
            if resp.status_code == 200:
                return proc, log_path
        except Exception as exc:
            last_error = str(exc)
        time.sleep(0.5)
    proc.kill()
    raise RuntimeError(f'HTTP server failed to start for {model}: {last_error}')


def stop_process(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def http_post(port: int, path: str, body: dict, *, admin: bool = False) -> dict:
    headers = {'Content-Type': 'application/json'}
    if admin:
        headers['X-Admin-Key'] = ADMIN_KEY
    with httpx.Client(timeout=30) as client:
        resp = client.post(f'http://127.0.0.1:{port}{path}', headers=headers, json=body)
        return {
            'status_code': resp.status_code,
            'body': resp.json() if 'application/json' in resp.headers.get('content-type', '') else resp.text,
        }


async def run_mcp_calls(database_url: str, model: str, calls: list[tuple[str, dict]], *, transcript_label: str) -> dict:
    server_log_path = Path(tempfile.mkstemp(prefix=f'proexp-mcp-{model}-', suffix='.log')[1])
    server = StdioServerParameters(
        command='python',
        args=['-m', 'app.mcp_server'],
        cwd=str(ROOT),
        env={
            **os.environ,
            'DATABASE_URL': database_url,
            'DATABASE_ENABLE_PGVECTOR': 'false',
            'ADMIN_API_KEYS': ADMIN_KEY,
            'EMBEDDING_BASE_URL': BASE_URL,
            'EMBEDDING_API_KEY': API_KEY,
            'EMBEDDING_MODEL': model,
            'EMBEDDING_DIMENSION': str(probe_dimension(model)),
            'LLM_API_KEY': '',
        },
    )

    def simplify(obj):
        if hasattr(obj, 'model_dump'):
            try:
                return obj.model_dump(mode='json')
            except TypeError:
                return obj.model_dump()
        if isinstance(obj, dict):
            return {k: simplify(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [simplify(v) for v in obj]
        if isinstance(obj, tuple):
            return [simplify(v) for v in obj]
        if hasattr(obj, '__dict__'):
            return {k: simplify(v) for k, v in vars(obj).items() if not k.startswith('_')}
        return obj

    transcript = {'label': transcript_label, 'model': model, 'calls': [], 'server_log_path': str(server_log_path)}
    with server_log_path.open('w', encoding='utf-8') as errlog:
        async with stdio_client(server, errlog=errlog) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                transcript['initialize'] = simplify(await session.initialize())
                transcript['list_tools'] = simplify(await session.list_tools())
                for name, args in calls:
                    result = await session.call_tool(name, args)
                    transcript['calls'].append({'tool': name, 'args': args, 'result': simplify(result)})
    return transcript


def main() -> None:
    require_key()
    tmpdir = Path(tempfile.mkdtemp(prefix='proexp-real-scenarios-'))
    database_url = f'sqlite:///{tmpdir / "real.db"}'
    db_module.configure_database(database_url)
    initialize_database(db_module.Base.metadata)

    transcript: dict = {
        'base_url': BASE_URL,
        'database_url': database_url,
        'models': MODELS,
        'http_interactions': [],
        'mcp_interactions': [],
        'notes': [],
    }

    # Phase 1: v4 boot + register user
    port = free_port()
    proc, http_log = start_http_server(database_url, 'text-embedding-v4', port)
    transcript['notes'].append({'phase': 'http_server_start', 'model': 'text-embedding-v4', 'port': port, 'log': str(http_log)})
    try:
        register = http_post(port, '/v1/auth/register', {'tenant_id': 'default', 'user_id': 'real-user', 'password': 'pass1234'})
        transcript['http_interactions'].append({'model': 'text-embedding-v4', 'request': {'path': '/v1/auth/register', 'body': {'tenant_id': 'default', 'user_id': 'real-user'}}, 'response': register})
        token = register['body']['session_token']

        spaces_v4 = http_post(port, '/v1/admin/embedding/spaces/list', {'tenant_id': 'default'}, admin=True)
        transcript['http_interactions'].append({'model': 'text-embedding-v4', 'request': {'path': '/v1/admin/embedding/spaces/list', 'body': {'tenant_id': 'default'}}, 'response': spaces_v4})
    finally:
        stop_process(proc)

    calls_v4_initial = [
        ('memory_help', {'topic': 'write', 'detail_level': 'examples'}),
        ('memory_upload', {
            'session_token': token,
            'title': 'pnpm install fails with EACCES in CI',
            'solutions': 'Reset ownership and use a writable cache directory before install.',
            'trouble_shooting': 'Keep the original EACCES wording and inspect cache permissions.',
        }),
        ('memory_search', {'session_token': token, 'query': 'pnpm install EACCES', 'top_k': 5}),
    ]
    mcp_v4_initial = asyncio.run(run_mcp_calls(database_url, 'text-embedding-v4', calls_v4_initial, transcript_label='v4_initial'))
    transcript['mcp_interactions'].append(mcp_v4_initial)
    upload_success = mcp_v4_initial['calls'][1]['result']['structuredContent']
    primary_memory_id = upload_success['memory_id']
    first_search_item = mcp_v4_initial['calls'][2]['result']['structuredContent']['items'][0]

    calls_v4_conflicts = [
        ('memory_get', {'session_token': token, 'memory_id': primary_memory_id}),
        ('memory_upload', {
            'session_token': token,
            'title': 'pnpm install fails with EACCES in CI',
            'solutions': 'Updated exact-title solution that should require confirmation.',
            'trouble_shooting': 'Exact title conflict scenario.',
        }),
        ('memory_update', {
            'session_token': token,
            'memory_id': primary_memory_id,
            'title': 'pnpm install fails with EACCES in CI',
            'solutions': 'Merged solution after reading current memory.',
            'trouble_shooting': 'Merged troubleshooting after explicit confirmation.',
        }),
        ('memory_get', {'session_token': token, 'memory_id': primary_memory_id}),
        ('memory_upload', {
            'session_token': token,
            'title': 'CI pnpm EACCES workaround',
            'solutions': 'Merged solution after reading current memory.',
            'trouble_shooting': 'Merged troubleshooting after explicit confirmation.',
        }),
        ('memory_upload', {
            'session_token': token,
            'title': 'CI pnpm EACCES workaround',
            'solutions': 'Merged solution after reading current memory.',
            'trouble_shooting': 'Merged troubleshooting after explicit confirmation.',
            'ignore_similar_conflict': True,
        }),
        ('memory_search', {'session_token': token, 'query': 'pnpm install EACCES', 'top_k': 5}),
    ]
    mcp_v4_conflicts = asyncio.run(run_mcp_calls(database_url, 'text-embedding-v4', calls_v4_conflicts, transcript_label='v4_conflict_update'))
    transcript['mcp_interactions'].append(mcp_v4_conflicts)
    forced_memory_id = mcp_v4_conflicts['calls'][5]['result']['structuredContent']['memory_id']

    # Phase 2: v3 preview + rebuild + mcp search
    port = free_port()
    proc, http_log = start_http_server(database_url, 'text-embedding-v3', port)
    transcript['notes'].append({'phase': 'http_server_start', 'model': 'text-embedding-v3', 'port': port, 'log': str(http_log)})
    try:
        preview_v3 = http_post(port, '/v1/admin/embedding/rebuild/preview', {
            'tenant_id': 'default',
            'memory_ids': [primary_memory_id, forced_memory_id],
        }, admin=True)
        transcript['http_interactions'].append({'model': 'text-embedding-v3', 'request': {'path': '/v1/admin/embedding/rebuild/preview', 'body': {'memory_ids': [primary_memory_id, forced_memory_id]}}, 'response': preview_v3})

        rebuild_v3 = http_post(port, '/v1/admin/embedding/rebuild', {
            'tenant_id': 'default',
            'memory_ids': [primary_memory_id, forced_memory_id],
        }, admin=True)
        transcript['http_interactions'].append({'model': 'text-embedding-v3', 'request': {'path': '/v1/admin/embedding/rebuild', 'body': {'memory_ids': [primary_memory_id, forced_memory_id]}}, 'response': rebuild_v3})
    finally:
        stop_process(proc)

    mcp_v3 = asyncio.run(run_mcp_calls(database_url, 'text-embedding-v3', [
        ('memory_search', {'session_token': token, 'query': 'pnpm install EACCES', 'top_k': 5}),
        ('memory_get', {'session_token': token, 'memory_id': primary_memory_id}),
    ], transcript_label='v3_after_rebuild'))
    transcript['mcp_interactions'].append(mcp_v3)

    # Phase 3: v2 preview + rebuild + search
    port = free_port()
    proc, http_log = start_http_server(database_url, 'text-embedding-v2', port)
    transcript['notes'].append({'phase': 'http_server_start', 'model': 'text-embedding-v2', 'port': port, 'log': str(http_log)})
    try:
        preview_v2 = http_post(port, '/v1/admin/embedding/rebuild/preview', {
            'tenant_id': 'default',
            'memory_ids': [primary_memory_id, forced_memory_id],
        }, admin=True)
        transcript['http_interactions'].append({'model': 'text-embedding-v2', 'request': {'path': '/v1/admin/embedding/rebuild/preview', 'body': {'memory_ids': [primary_memory_id, forced_memory_id]}}, 'response': preview_v2})

        rebuild_v2 = http_post(port, '/v1/admin/embedding/rebuild', {
            'tenant_id': 'default',
            'memory_ids': [primary_memory_id, forced_memory_id],
        }, admin=True)
        transcript['http_interactions'].append({'model': 'text-embedding-v2', 'request': {'path': '/v1/admin/embedding/rebuild', 'body': {'memory_ids': [primary_memory_id, forced_memory_id]}}, 'response': rebuild_v2})
    finally:
        stop_process(proc)

    mcp_v2 = asyncio.run(run_mcp_calls(database_url, 'text-embedding-v2', [
        ('memory_search', {'session_token': token, 'query': 'pnpm install EACCES', 'top_k': 5}),
    ], transcript_label='v2_after_rebuild'))
    transcript['mcp_interactions'].append(mcp_v2)

    # Phase 4: switch back to v4 should skip rebuild, search still works
    port = free_port()
    proc, http_log = start_http_server(database_url, 'text-embedding-v4', port)
    transcript['notes'].append({'phase': 'http_server_start', 'model': 'text-embedding-v4-return', 'port': port, 'log': str(http_log)})
    try:
        preview_v4_return = http_post(port, '/v1/admin/embedding/rebuild/preview', {
            'tenant_id': 'default',
            'memory_ids': [primary_memory_id, forced_memory_id],
        }, admin=True)
        transcript['http_interactions'].append({'model': 'text-embedding-v4-return', 'request': {'path': '/v1/admin/embedding/rebuild/preview', 'body': {'memory_ids': [primary_memory_id, forced_memory_id]}}, 'response': preview_v4_return})
    finally:
        stop_process(proc)

    mcp_v4_return = asyncio.run(run_mcp_calls(database_url, 'text-embedding-v4', [
        ('memory_search', {'session_token': token, 'query': 'pnpm install EACCES', 'top_k': 5}),
    ], transcript_label='v4_return_skip'))
    transcript['mcp_interactions'].append(mcp_v4_return)

    # Phase 5: legacy fallback by deleting memory_embedding rows
    db = db_module.SessionLocal()
    try:
        db.execute(delete(MemoryEmbedding).where(MemoryEmbedding.memory_id == primary_memory_id))
        db.commit()
    finally:
        db.close()
    transcript['notes'].append({'phase': 'legacy_fallback_setup', 'action': 'deleted memory_embedding rows', 'memory_id': primary_memory_id})

    mcp_legacy = asyncio.run(run_mcp_calls(database_url, 'text-embedding-v4', [
        ('memory_search', {'session_token': token, 'query': 'pnpm install EACCES', 'top_k': 5}),
        ('memory_get', {'session_token': token, 'memory_id': primary_memory_id}),
    ], transcript_label='v4_legacy_fallback'))
    transcript['mcp_interactions'].append(mcp_legacy)

    TRANSCRIPT_PATH.write_text(json.dumps(transcript, ensure_ascii=False, indent=2), encoding='utf-8')

    summary = {
        'transcript_path': str(TRANSCRIPT_PATH),
        'database_url': database_url,
        'primary_memory_id': primary_memory_id,
        'forced_memory_id': forced_memory_id,
        'models_covered': MODELS,
        'title_conflict_status': mcp_v4_conflicts['calls'][1]['result']['structuredContent']['status'],
        'similar_conflict_status': mcp_v4_conflicts['calls'][4]['result']['structuredContent']['status'],
        'v3_preview_rebuild_count': preview_v3['body']['rebuild_count'],
        'v2_preview_rebuild_count': preview_v2['body']['rebuild_count'],
        'v4_return_skip_count': preview_v4_return['body']['skipped_count'],
        'legacy_fallback_titles': mcp_legacy['calls'][0]['result']['structuredContent']['items'],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
