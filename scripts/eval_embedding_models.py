#!/usr/bin/env python3
from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import httpx
from sqlalchemy.orm import Session as SaSession

from app import db as db_module
from app.config import Settings
from app.db import initialize_database
from app.schemas import RetrieveMemoryRequest, UserDirectCreateMemoryRequest
from app.services.memory_service import MemoryService

BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
API_KEY = ""
MODELS = ["text-embedding-v4", "text-embedding-v3", "text-embedding-v2"]

DATASET = [
    ("pnpm install fails with EACCES in CI", "Reset ownership and use a writable cache directory before install.", "Keep the original EACCES wording in the note."),
    ("npm ci fails with ENOENT package-lock.json missing", "Commit package-lock.json or switch the pipeline to npm install.", "ENOENT on package-lock usually means the lockfile is absent."),
    ("Yarn Berry PnP cannot resolve workspace dependency", "Regenerate .pnp.cjs and ensure workspace protocol is declared correctly.", "The resolution error mentions PnP and unplugged cache paths."),
    ("pip install fails with CERTIFICATE_VERIFY_FAILED", "Install the corporate CA bundle and export REQUESTS_CA_BUNDLE.", "SSL verification failed behind the company proxy."),
    ("pip install causes ModuleNotFoundError after venv switch", "Recreate the venv and verify pip and python point to the same interpreter.", "Mixing global pip with venv python leaves packages invisible."),
    ("Poetry lock fails because Python version is not compatible", "Align the project python constraint with the active interpreter or use pyenv local.", "Poetry reports the current Python version does not satisfy the constraint."),
    ("Docker buildx fails with no space left on device", "Prune buildx cache and move Docker data root to a larger disk.", "The error usually appears during layer export."),
    ("Docker compose bind mount permission denied", "Match container uid gid with host ownership or use delegated volume permissions.", "Permission denied happens on mounted workspaces."),
    ("Kubernetes pod CrashLoopBackOff because liveness probe fails", "Relax the initialDelaySeconds and verify the health endpoint is reachable.", "The container starts, then the liveness probe kills it repeatedly."),
    ("kubectl apply returns context deadline exceeded", "Check cluster connectivity, proxy rules, and apiserver DNS.", "The timeout happens before the resource is accepted."),
    ("Redis MISCONF stop-writes-on-bgsave-error blocks writes", "Fix disk permissions or disable stop-writes-on-bgsave-error temporarily.", "Redis reports MISCONF and refuses write commands."),
    ("Redis READONLY You cannot write against a read only replica", "Reconnect to the primary endpoint instead of the replica endpoint.", "READONLY indicates the client is pointing at a replica."),
    ("PostgreSQL reports too many clients already", "Lower idle pool size and terminate leaked sessions.", "The server rejects new connections because max_connections is exhausted."),
    ("PostgreSQL relation does not exist due to search_path mismatch", "Set the schema explicitly or configure search_path on connect.", "Queries fail only outside the default public schema."),
    ("MySQL lock wait timeout exceeded during update", "Commit transactions faster and add the missing index to reduce lock duration.", "The lock wait timeout exceeded message appears under concurrency."),
    ("Nginx returns 413 Request Entity Too Large", "Raise client_max_body_size on the correct server block.", "Uploads fail immediately with 413."),
    ("Nginx 502 bad gateway upstream prematurely closed connection", "Increase upstream timeout and inspect the backend crash logs.", "Nginx reports upstream prematurely closed connection while reading response header."),
    ("Traefik TLS handshake fails with x509 unknown authority", "Mount the custom CA certificate into the Traefik trust store.", "The upstream certificate is signed by an internal CA."),
    ("FastAPI returns 422 because request field alias does not match", "Use the correct Pydantic alias or enable populate_by_name where appropriate.", "The body reaches FastAPI but validation says a field is missing."),
    ("SQLAlchemy DetachedInstanceError after commit", "Disable expire_on_commit or reload the object in a fresh session.", "DetachedInstanceError appears when accessing lazy fields after commit."),
    ("Alembic upgrade fails with multiple head revisions", "Run alembic merge to create a single head before upgrading.", "Alembic refuses to proceed when the history has divergent heads."),
    ("React useEffect runs twice in development StrictMode", "Make side effects idempotent because StrictMode intentionally double invokes them.", "The duplicate effect only happens in development."),
    ("Next.js hydration failed because text content does not match", "Avoid rendering time dependent values during SSR or gate them behind useEffect.", "Hydration failed because the server text differs from the client text."),
    ("TypeScript Cannot find name JSX", "Set jsx in tsconfig and install the correct React type definitions.", "The compiler cannot resolve JSX namespace types."),
    ("Vite failed to resolve import alias", "Mirror the alias in tsconfig paths and vite resolve.alias.", "The app runs after replacing the alias with a relative path."),
    ("Webpack Module parse failed for CSS file", "Add the appropriate css-loader and style-loader chain.", "Webpack says you may need an additional loader."),
    ("Git rebase reports CONFLICT in package-lock.json", "Re-run npm install after resolving package.json and regenerate the lockfile.", "package-lock conflicts are easier to resolve by regeneration."),
    ("GitHub Actions cannot write to GITHUB_OUTPUT permission denied", "Use the correct shell redirection and avoid running the step under a readonly mount.", "The workflow fails when writing to the special output file."),
    ("Terraform init fails to query provider registry due to timeout", "Configure the proxy and set TF_REGISTRY_CLIENT_TIMEOUT higher.", "The registry request times out before provider download."),
    ("AWS S3 SignatureDoesNotMatch because region is wrong", "Use the bucket region in the client and avoid hardcoding us-east-1.", "The signed request is rejected with SignatureDoesNotMatch."),
    ("Azure CLI login returns AADSTS7000215 invalid client secret", "Rotate the service principal secret and update the pipeline variable.", "AADSTS7000215 means the supplied client secret is invalid."),
    ("gcloud returns 403 serviceusage.services.use is denied", "Enable the Service Usage API and ensure the caller has serviceusage.services.use.", "The API call is blocked by missing Service Usage permission."),
    ("Maven build fails with PKIX path building failed", "Import the internal CA into the JVM truststore or use a custom cacerts file.", "The artifact repository certificate is not trusted by Java."),
    ("Gradle reports Unsupported class file major version", "Build with a JDK version compatible with the plugin and target bytecode.", "The major version error appears after upgrading Java locally."),
    ("Elasticsearch search fails with all shards failed", "Check the query field mappings and shard allocation health.", "all shards failed often means the query or mapping is invalid."),
    ("RabbitMQ PRECONDITION_FAILED inequivalent arg durable", "Delete the old queue or redeclare it with the same durable flag.", "RabbitMQ rejects the queue declaration because arguments differ."),
]

PROBES = [
    ("pnpm install EACCES", "pnpm install fails with EACCES in CI"),
    ("CERTIFICATE_VERIFY_FAILED pip install", "pip install fails with CERTIFICATE_VERIFY_FAILED"),
    ("CrashLoopBackOff liveness probe", "Kubernetes pod CrashLoopBackOff because liveness probe fails"),
    ("Redis READONLY replica write", "Redis READONLY You cannot write against a read only replica"),
    ("search_path relation does not exist", "PostgreSQL relation does not exist due to search_path mismatch"),
    ("413 Request Entity Too Large nginx", "Nginx returns 413 Request Entity Too Large"),
    ("DetachedInstanceError after commit", "SQLAlchemy DetachedInstanceError after commit"),
    ("hydration failed text content does not match nextjs", "Next.js hydration failed because text content does not match"),
    ("AADSTS7000215 invalid client secret", "Azure CLI login returns AADSTS7000215 invalid client secret"),
    ("PKIX path building failed maven", "Maven build fails with PKIX path building failed"),
    ("Unsupported class file major version gradle", "Gradle reports Unsupported class file major version"),
    ("PRECONDITION_FAILED inequivalent arg durable", "RabbitMQ PRECONDITION_FAILED inequivalent arg durable"),
]


def probe_dimension(model: str) -> int:
    headers = {'Authorization': f'Bearer {API_KEY}', 'Content-Type': 'application/json'}
    with httpx.Client(timeout=30) as client:
        resp = client.post(f'{BASE_URL}/embeddings', headers=headers, json={'model': model, 'input': 'dimension probe'})
        resp.raise_for_status()
        return len(resp.json()['data'][0]['embedding'])


def evaluate_model(model: str) -> dict:
    dim = probe_dimension(model)
    tmpdir = Path(tempfile.mkdtemp(prefix=f'proexp-{model}-'))
    database_url = f'sqlite:///{tmpdir / "eval.db"}'
    settings = Settings(
        app_name='ProExp Eval',
        database_url=database_url,
        database_enable_pgvector=False,
        embedding_base_url=BASE_URL,
        embedding_api_key=API_KEY,
        embedding_model=model,
        embedding_dimension=dim,
        llm_api_key=None,
    )
    db_module.configure_database(database_url)
    initialize_database(db_module.Base.metadata)
    db = SaSession(db_module.get_engine())
    service = MemoryService(db, settings)
    tenant_id = 'default'
    user_id = f'eval-{model}'
    project_id = f'proj-{model}'
    created_ids = {}
    started = time.time()
    try:
        for title, solutions, trouble in DATASET:
            resp = service.user_direct_create_memory(
                UserDirectCreateMemoryRequest(
                    tenant_id=tenant_id,
                    user_id=user_id,
                    project_id=project_id,
                    title=title,
                    solutions=solutions,
                    trouble_shooting=trouble,
                    visibility='private',
                )
            )
            created_ids[title] = resp.memory_id

        results = []
        top1 = 0
        top3 = 0
        for query, expected_title in PROBES:
            resp = service.retrieve(
                RetrieveMemoryRequest(
                    tenant_id=tenant_id,
                    user_id=user_id,
                    project_id=project_id,
                    query=query,
                    top_k=3,
                )
            )
            titles = [item.title for item in resp.items]
            rank = titles.index(expected_title) + 1 if expected_title in titles else None
            if rank == 1:
                top1 += 1
            if rank is not None and rank <= 3:
                top3 += 1
            results.append({
                'query': query,
                'expected_title': expected_title,
                'returned_titles': titles,
                'rank': rank,
            })
        duration = round(time.time() - started, 2)
        return {
            'model': model,
            'dimension': dim,
            'memory_count': len(DATASET),
            'probe_count': len(PROBES),
            'top1_hits': top1,
            'top3_hits': top3,
            'top1_accuracy': round(top1 / len(PROBES), 4),
            'top3_accuracy': round(top3 / len(PROBES), 4),
            'duration_seconds': duration,
            'results': results,
            'database_url': database_url,
        }
    finally:
        db.close()


def main() -> None:
    global API_KEY
    import os, sys
    API_KEY = os.getenv('EMBEDDING_API_KEY') or os.getenv('LLM_API_KEY') or ''
    if not API_KEY:
        print('EMBEDDING_API_KEY or LLM_API_KEY is required', file=sys.stderr)
        raise SystemExit(1)
    all_results = [evaluate_model(model) for model in MODELS]
    print(json.dumps({'base_url': BASE_URL, 'models': all_results}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
