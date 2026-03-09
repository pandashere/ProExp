import logging

from fastapi import HTTPException, Request, status

from app.config import get_settings


logger = logging.getLogger(__name__)
_admin_fallback_warned = False


async def verify_request_auth(request: Request) -> None:
    settings = get_settings()
    if not settings.auth_enabled:
        return

    if request.url.path in settings.auth_exempt_path_set:
        return

    valid_keys = settings.auth_api_key_set
    if not valid_keys:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="auth_enabled=true but no auth_api_keys configured",
        )

    provided = request.headers.get("x-api-key", "").strip()
    if not provided:
        authorization = request.headers.get("authorization", "")
        if authorization.lower().startswith("bearer "):
            provided = authorization[7:].strip()

    if provided not in valid_keys:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid api key",
        )


async def verify_admin_request_auth(request: Request) -> None:
    global _admin_fallback_warned

    settings = get_settings()
    if not settings.admin_auth_enabled:
        return

    admin_keys = settings.admin_api_key_set
    user_keys = settings.auth_api_key_set
    if not admin_keys and user_keys and not _admin_fallback_warned:
        logger.warning(
            "admin_api_keys not configured — falling back to auth_api_keys for admin auth; "
            "all user API keys will have admin access"
        )
        _admin_fallback_warned = True

    valid_keys = admin_keys or user_keys
    if not valid_keys:
        # No keys configured at all — treat admin auth as effectively disabled.
        # This prevents a confusing 500 on unconfigured deployments.
        logger.warning(
            "admin_auth_enabled=true but no admin_api_keys/auth_api_keys configured; "
            "skipping admin auth (all requests allowed)"
        )
        return

    provided = request.headers.get("x-admin-key", "").strip()
    if not provided:
        provided = request.headers.get("x-api-key", "").strip()
    if not provided:
        authorization = request.headers.get("authorization", "")
        if authorization.lower().startswith("bearer "):
            provided = authorization[7:].strip()

    if provided not in valid_keys:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid admin api key",
        )
