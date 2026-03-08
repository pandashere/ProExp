from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.errors import InvalidRequestError
from app.projects import ensure_private_project
from app.models import UserAccount, UserSession
from app.schemas import (
    AdminResetPasswordRequest,
    AdminResetPasswordResponse,
    ChangePasswordRequest,
    ChangePasswordResponse,
    UserLoginRequest,
    UserLoginResponse,
    UserLogoutRequest,
    UserLogoutResponse,
    UserRegisterRequest,
    UserRegisterResponse,
    UserSessionRequest,
    UserSessionResponse,
)


class UserAuthService:
    def __init__(self, db: Session, settings: Settings):
        self.db = db
        self.settings = settings

    @staticmethod
    def _hash_password(password: str, salt: str) -> str:
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 200_000)
        return digest.hex()

    def register(self, req: UserRegisterRequest) -> UserRegisterResponse:
        existing = self.db.scalar(
            select(UserAccount)
            .where(UserAccount.tenant_id == req.tenant_id)
            .where(UserAccount.user_id == req.user_id)
            .where(UserAccount.status == "active")
        )
        if existing:
            return UserRegisterResponse(registered=False, user_id=req.user_id, status="exists", reason="user_already_exists")

        salt = secrets.token_hex(16)
        account = UserAccount(
            tenant_id=req.tenant_id,
            user_id=req.user_id,
            password_hash=f"{salt}${self._hash_password(req.password, salt)}",
            status="active",
        )
        self.db.add(account)
        ensure_private_project(self.db, req.tenant_id, req.user_id)
        token = self._create_session(req.tenant_id, req.user_id)
        self.db.commit()
        return UserRegisterResponse(registered=True, user_id=req.user_id, session_token=token, status="active")

    def login(self, req: UserLoginRequest) -> UserLoginResponse:
        account = self.db.scalar(
            select(UserAccount)
            .where(UserAccount.tenant_id == req.tenant_id)
            .where(UserAccount.user_id == req.user_id)
            .where(UserAccount.status == "active")
        )
        if not account:
            return UserLoginResponse(authenticated=False, status="not_found", reason="user_not_found")

        try:
            salt, stored = account.password_hash.split("$", 1)
        except ValueError as exc:
            raise InvalidRequestError("invalid stored password format") from exc

        if self._hash_password(req.password, salt) != stored:
            return UserLoginResponse(authenticated=False, status="forbidden", reason="invalid_password")

        token = self._create_session(req.tenant_id, req.user_id)
        self.db.commit()
        return UserLoginResponse(authenticated=True, user_id=req.user_id, session_token=token, status="active")

    def resume_session(self, req: UserSessionRequest) -> UserSessionResponse:
        session = self._valid_session(req.tenant_id, req.session_token)
        if not session:
            return UserSessionResponse(authenticated=False, status="expired", reason="session_not_found")
        return UserSessionResponse(authenticated=True, user_id=session.user_id, session_token=session.token, status=session.status)

    def logout(self, req: UserLogoutRequest) -> UserLogoutResponse:
        session = self.db.scalar(
            select(UserSession)
            .where(UserSession.tenant_id == req.tenant_id)
            .where(UserSession.token == req.session_token)
            .where(UserSession.status == "active")
        )
        if not session:
            return UserLogoutResponse(logged_out=True, status="not_found")
        session.status = "logged_out"
        self.db.commit()
        return UserLogoutResponse(logged_out=True, status="logged_out")

    def change_password(self, req: ChangePasswordRequest) -> ChangePasswordResponse:
        account = self.db.scalar(
            select(UserAccount)
            .where(UserAccount.tenant_id == req.tenant_id)
            .where(UserAccount.user_id == req.user_id)
            .where(UserAccount.status == "active")
        )
        if not account:
            return ChangePasswordResponse(changed=False, status="not_found", reason="user_not_found")

        try:
            salt, stored = account.password_hash.split("$", 1)
        except ValueError:
            return ChangePasswordResponse(changed=False, status="error", reason="invalid_stored_format")

        if self._hash_password(req.old_password, salt) != stored:
            return ChangePasswordResponse(changed=False, status="forbidden", reason="invalid_old_password")

        new_salt = secrets.token_hex(16)
        account.password_hash = f"{new_salt}${self._hash_password(req.new_password, new_salt)}"
        self.db.commit()
        return ChangePasswordResponse(changed=True, status="changed")

    def admin_reset_password(self, req: AdminResetPasswordRequest) -> AdminResetPasswordResponse:
        account = self.db.scalar(
            select(UserAccount)
            .where(UserAccount.tenant_id == req.tenant_id)
            .where(UserAccount.user_id == req.user_id)
            .where(UserAccount.status == "active")
        )
        if not account:
            return AdminResetPasswordResponse(reset=False, status="not_found", reason="user_not_found")

        new_salt = secrets.token_hex(16)
        account.password_hash = f"{new_salt}${self._hash_password(req.new_password, new_salt)}"
        self.db.commit()
        return AdminResetPasswordResponse(reset=True, status="reset")

    def _create_session(self, tenant_id: str, user_id: str) -> str:
        token = secrets.token_urlsafe(32)
        expires_at = datetime.now(timezone.utc) + timedelta(hours=self.settings.user_session_ttl_hours)
        session = UserSession(
            token=token,
            tenant_id=tenant_id,
            user_id=user_id,
            status="active",
            expires_at=expires_at,
        )
        self.db.add(session)
        return token

    def _valid_session(self, tenant_id: str, token: str) -> UserSession | None:
        session = self.db.scalar(
            select(UserSession)
            .where(UserSession.tenant_id == tenant_id)
            .where(UserSession.token == token)
            .where(UserSession.status == "active")
        )
        if not session:
            return None
        expires_at = session.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at < datetime.now(timezone.utc):
            session.status = "expired"
            self.db.commit()
            return None
        return session
