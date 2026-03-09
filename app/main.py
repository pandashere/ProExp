from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy.orm import Session

from app.auth import verify_admin_request_auth, verify_request_auth
from app.config import get_settings
from app.db import Base, get_db, initialize_database
from app.errors import MemoryServiceError
from app.schemas import (
    AcceptShareRequest,
    AcceptShareResponse,
    DismissShareRequest,
    DismissShareResponse,
    AdminBootstrapRequest,
    AdminBootstrapResponse,
    AdminEmbeddingRebuildPreviewRequest,
    AdminEmbeddingRebuildPreviewResponse,
    AdminEmbeddingRebuildRequest,
    AdminEmbeddingRebuildResponse,
    AdminEmbeddingSpaceListRequest,
    AdminEmbeddingSpaceListResponse,
    AdminDeleteProjectRequest,
    AdminDeleteProjectResponse,
    AdminResetPasswordRequest,
    AdminResetPasswordResponse,
    AdminDeleteUserRequest,
    AdminDeleteUserResponse,
    AdminMemoryListRequest,
    AdminMemoryListResponse,
    AdminMemoryUpdateRequest,
    AdminMemoryUpdateResponse,
    BookmarkMemoryRequest,
    BookmarkMemoryResponse,
    CommitMemoryRequest,
    CommitMemoryResponse,
    ChangePasswordRequest,
    ChangePasswordResponse,
    DraftMemoryRequest,
    DraftMemoryResponse,
    UserDraftDeleteRequest,
    UserDraftDeleteResponse,
    UserDraftListRequest,
    UserDraftListResponse,
    MemoryFeedbackRequest,
    MemoryFeedbackResponse,
    ProjectAdminMemoryActionRequest,
    ProjectAdminMemoryActionResponse,
    ProjectCreateRequest,
    ProjectCreateResponse,
    ProjectJoinListRequest,
    ProjectJoinListResponse,
    ProjectJoinRequestCreate,
    ProjectJoinRequestResponse,
    ProjectJoinReviewRequest,
    ProjectJoinReviewResponse,
    ProjectLeaveRequest,
    ProjectLeaveResponse,
    ProjectMemberAddRequest,
    ProjectMemberAddResponse,
    ProjectMemberListRequest,
    ProjectMemberListResponse,
    ProjectMemberRemoveRequest,
    ProjectMemberRemoveResponse,
    ProjectSettingsGetRequest,
    ProjectSettingsGetResponse,
    ProjectSettingsUpdateRequest,
    ProjectSettingsUpdateResponse,
    RevokeShareRequest,
    RevokeShareResponse,
    RetrieveMemoryRequest,
    RetrieveMemoryResponse,
    SessionFinalizeRequest,
    SessionFinalizeResponse,
    ShareListRequest,
    ShareListResponse,
    ShareMemoryRequest,
    ShareMemoryResponse,
    StatsRequest,
    StatsResponse,
    UserBootstrapRequest,
    UserBootstrapResponse,
    UserDirectCreateMemoryRequest,
    UserDirectCreateMemoryResponse,
    UserInsightsRequest,
    UserInsightsResponse,
    UserLoginRequest,
    UserLoginResponse,
    UserLogoutRequest,
    UserLogoutResponse,
    UserRegisterRequest,
    UserRegisterResponse,
    UserSessionRequest,
    UserSessionResponse,
    UserMemoryDeleteRequest,
    UserMemoryDeleteResponse,
    UserMemoryUpdateRequest,
    UserMemoryUpdateResponse,
    UserMemoryListRequest,
    UserMemoryListResponse,
    UserMemoryRestoreRequest,
    UserMemoryRestoreResponse,
)
from app.services.memory_service import MemoryService
from app.services.user_auth_service import UserAuthService

settings = get_settings()
UI_DIR = Path(__file__).resolve().parent.parent / "ui"


def get_memory_service(db: Session = Depends(get_db)) -> MemoryService:
    return MemoryService(db, settings)


def get_user_auth_service(db: Session = Depends(get_db)) -> UserAuthService:
    return UserAuthService(db, settings)


@asynccontextmanager
async def lifespan(_: FastAPI):
    initialize_database(Base.metadata)
    yield


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    lifespan=lifespan,
    dependencies=[Depends(verify_request_auth)],
)


@app.exception_handler(MemoryServiceError)
def handle_memory_service_error(_: Request, exc: MemoryServiceError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "service": settings.app_name, "env": settings.app_env}


@app.get("/v1/ui-config")
def ui_config() -> dict:
    return {
        "tenant_id": settings.tenant_id or "default",
        "auth_required": settings.auth_enabled,
        "app_name": settings.app_name,
        "default_project_id": settings.default_project_id or "p1",
    }


@app.post("/v1/auth/register", response_model=UserRegisterResponse)
def register_user(req: UserRegisterRequest, service: UserAuthService = Depends(get_user_auth_service)) -> UserRegisterResponse:
    return service.register(req)


@app.post("/v1/auth/login", response_model=UserLoginResponse)
def login_user(req: UserLoginRequest, service: UserAuthService = Depends(get_user_auth_service)) -> UserLoginResponse:
    return service.login(req)


@app.post("/v1/auth/session", response_model=UserSessionResponse)
def resume_user_session(req: UserSessionRequest, service: UserAuthService = Depends(get_user_auth_service)) -> UserSessionResponse:
    return service.resume_session(req)


@app.post("/v1/auth/logout", response_model=UserLogoutResponse)
def logout_user(req: UserLogoutRequest, service: UserAuthService = Depends(get_user_auth_service)) -> UserLogoutResponse:
    return service.logout(req)


@app.post("/v1/auth/change-password", response_model=ChangePasswordResponse)
def change_password(req: ChangePasswordRequest, service: UserAuthService = Depends(get_user_auth_service)) -> ChangePasswordResponse:
    return service.change_password(req)


@app.post("/v1/memory/draft", response_model=DraftMemoryResponse)
def draft_memory(req: DraftMemoryRequest, service: MemoryService = Depends(get_memory_service)) -> DraftMemoryResponse:
    return service.create_draft(req)


@app.post("/v1/memory/draft/list", response_model=UserDraftListResponse)
def list_user_drafts(req: UserDraftListRequest, service: MemoryService = Depends(get_memory_service)) -> UserDraftListResponse:
    return service.list_user_drafts(req)


@app.post("/v1/memory/draft/delete", response_model=UserDraftDeleteResponse)
def delete_user_draft(req: UserDraftDeleteRequest, service: MemoryService = Depends(get_memory_service)) -> UserDraftDeleteResponse:
    return service.delete_user_draft(req)


@app.post("/v1/memory/session/finalize", response_model=SessionFinalizeResponse)
def finalize_session(req: SessionFinalizeRequest, service: MemoryService = Depends(get_memory_service)) -> SessionFinalizeResponse:
    return service.finalize_session(req)


@app.post("/v1/memory/commit", response_model=CommitMemoryResponse)
def commit_memory(req: CommitMemoryRequest, service: MemoryService = Depends(get_memory_service)) -> CommitMemoryResponse:
    return service.commit_draft(req)


@app.post("/v1/memory/retrieve", response_model=RetrieveMemoryResponse)
def retrieve_memory(req: RetrieveMemoryRequest, service: MemoryService = Depends(get_memory_service)) -> RetrieveMemoryResponse:
    return service.retrieve(req)


@app.post("/v1/memory/feedback", response_model=MemoryFeedbackResponse)
def memory_feedback(req: MemoryFeedbackRequest, service: MemoryService = Depends(get_memory_service)) -> MemoryFeedbackResponse:
    return service.apply_feedback(req)


@app.post("/v1/memory/share", response_model=ShareMemoryResponse)
def share_memory(req: ShareMemoryRequest, service: MemoryService = Depends(get_memory_service)) -> ShareMemoryResponse:
    return service.share_memory(req)


@app.post("/v1/memory/share/accept", response_model=AcceptShareResponse)
def accept_share(req: AcceptShareRequest, service: MemoryService = Depends(get_memory_service)) -> AcceptShareResponse:
    return service.accept_share(req)


@app.post("/v1/memory/share/revoke", response_model=RevokeShareResponse)
def revoke_share(req: RevokeShareRequest, service: MemoryService = Depends(get_memory_service)) -> RevokeShareResponse:
    return service.revoke_share(req)


@app.post("/v1/admin/share/revoke", response_model=RevokeShareResponse)
def admin_revoke_share(
    req: RevokeShareRequest,
    _: None = Depends(verify_admin_request_auth),
    service: MemoryService = Depends(get_memory_service),
) -> RevokeShareResponse:
    return service.revoke_share(req, is_admin=True)


@app.post("/v1/memory/share/dismiss", response_model=DismissShareResponse)
def dismiss_share(req: DismissShareRequest, service: MemoryService = Depends(get_memory_service)) -> DismissShareResponse:
    return service.dismiss_share(req)


@app.post("/v1/memory/bookmark", response_model=BookmarkMemoryResponse)
def bookmark_memory(req: BookmarkMemoryRequest, service: MemoryService = Depends(get_memory_service)) -> BookmarkMemoryResponse:
    return service.bookmark_memory(req)


@app.post("/v1/memory/user/delete", response_model=UserMemoryDeleteResponse)
def user_delete_memory(req: UserMemoryDeleteRequest, service: MemoryService = Depends(get_memory_service)) -> UserMemoryDeleteResponse:
    return service.user_delete_memory(req)


@app.post("/v1/memory/user/update", response_model=UserMemoryUpdateResponse)
def user_update_memory(req: UserMemoryUpdateRequest, service: MemoryService = Depends(get_memory_service)) -> UserMemoryUpdateResponse:
    return service.user_update_memory(req)


@app.post("/v1/memory/user/create", response_model=UserDirectCreateMemoryResponse)
def user_direct_create_memory(req: UserDirectCreateMemoryRequest, service: MemoryService = Depends(get_memory_service)) -> UserDirectCreateMemoryResponse:
    return service.user_direct_create_memory(req)


@app.post("/v1/memory/user/restore", response_model=UserMemoryRestoreResponse)
def user_restore_memory(req: UserMemoryRestoreRequest, service: MemoryService = Depends(get_memory_service)) -> UserMemoryRestoreResponse:
    return service.user_restore_memory(req)


@app.post("/v1/memory/share/list", response_model=ShareListResponse)
def user_share_list(req: ShareListRequest, service: MemoryService = Depends(get_memory_service)) -> ShareListResponse:
    return service.list_shares(req)


@app.post("/v1/admin/stats", response_model=StatsResponse)
def admin_stats(req: StatsRequest, _: None = Depends(verify_admin_request_auth), service: MemoryService = Depends(get_memory_service)) -> StatsResponse:
    return service.stats(req)


@app.post("/v1/memory/list/user", response_model=UserMemoryListResponse)
def user_memory_list(req: UserMemoryListRequest, service: MemoryService = Depends(get_memory_service)) -> UserMemoryListResponse:
    return service.list_user_memories(req)


@app.post("/v1/user/bootstrap", response_model=UserBootstrapResponse)
def user_bootstrap(req: UserBootstrapRequest, service: MemoryService = Depends(get_memory_service)) -> UserBootstrapResponse:
    return service.user_bootstrap(req)


@app.post("/v1/memory/insights", response_model=UserInsightsResponse)
def user_insights(req: UserInsightsRequest, service: MemoryService = Depends(get_memory_service)) -> UserInsightsResponse:
    return service.user_insights(req)


@app.post("/v1/admin/bootstrap", response_model=AdminBootstrapResponse)
def admin_bootstrap(req: AdminBootstrapRequest, _: None = Depends(verify_admin_request_auth), service: MemoryService = Depends(get_memory_service)) -> AdminBootstrapResponse:
    return service.admin_bootstrap(req)


@app.post("/v1/admin/memory/list", response_model=AdminMemoryListResponse)
def admin_memory_list(req: AdminMemoryListRequest, _: None = Depends(verify_admin_request_auth), service: MemoryService = Depends(get_memory_service)) -> AdminMemoryListResponse:
    return service.list_admin_memories(req)


@app.post("/v1/admin/memory/update", response_model=AdminMemoryUpdateResponse)
def admin_memory_update(req: AdminMemoryUpdateRequest, _: None = Depends(verify_admin_request_auth), service: MemoryService = Depends(get_memory_service)) -> AdminMemoryUpdateResponse:
    return service.admin_update_memory(req)


@app.post("/v1/admin/embedding/spaces/list", response_model=AdminEmbeddingSpaceListResponse)
def admin_embedding_spaces(
    req: AdminEmbeddingSpaceListRequest,
    _: None = Depends(verify_admin_request_auth),
    service: MemoryService = Depends(get_memory_service),
) -> AdminEmbeddingSpaceListResponse:
    return service.list_embedding_spaces(req)


@app.post("/v1/admin/embedding/rebuild/preview", response_model=AdminEmbeddingRebuildPreviewResponse)
def admin_embedding_rebuild_preview(
    req: AdminEmbeddingRebuildPreviewRequest,
    _: None = Depends(verify_admin_request_auth),
    service: MemoryService = Depends(get_memory_service),
) -> AdminEmbeddingRebuildPreviewResponse:
    return service.preview_embedding_rebuild(req)


@app.post("/v1/admin/embedding/rebuild", response_model=AdminEmbeddingRebuildResponse)
def admin_embedding_rebuild(
    req: AdminEmbeddingRebuildRequest,
    _: None = Depends(verify_admin_request_auth),
    service: MemoryService = Depends(get_memory_service),
) -> AdminEmbeddingRebuildResponse:
    return service.rebuild_embeddings(req)


@app.post("/v1/admin/share/list", response_model=ShareListResponse)
def admin_share_list(req: ShareListRequest, _: None = Depends(verify_admin_request_auth), service: MemoryService = Depends(get_memory_service)) -> ShareListResponse:
    return service.list_shares(req)


@app.post("/v1/admin/user/delete", response_model=AdminDeleteUserResponse)
def admin_delete_user(
    req: AdminDeleteUserRequest,
    _: None = Depends(verify_admin_request_auth),
    service: MemoryService = Depends(get_memory_service),
) -> AdminDeleteUserResponse:
    return service.admin_delete_user(req)


@app.post("/v1/admin/user/change-password", response_model=AdminResetPasswordResponse)
def admin_reset_password(
    req: AdminResetPasswordRequest,
    _: None = Depends(verify_admin_request_auth),
    service: UserAuthService = Depends(get_user_auth_service),
) -> AdminResetPasswordResponse:
    return service.admin_reset_password(req)


@app.post("/v1/admin/project/delete", response_model=AdminDeleteProjectResponse)
def admin_delete_project(
    req: AdminDeleteProjectRequest,
    _: None = Depends(verify_admin_request_auth),
    service: MemoryService = Depends(get_memory_service),
) -> AdminDeleteProjectResponse:
    return service.admin_delete_project(req)


@app.post("/v1/project/create", response_model=ProjectCreateResponse)
def create_project(req: ProjectCreateRequest, service: MemoryService = Depends(get_memory_service)) -> ProjectCreateResponse:
    return service.create_project(req)


@app.post("/v1/project/member/add", response_model=ProjectMemberAddResponse)
def add_project_member(req: ProjectMemberAddRequest, service: MemoryService = Depends(get_memory_service)) -> ProjectMemberAddResponse:
    return service.add_project_member(req)


@app.post("/v1/project/member/list", response_model=ProjectMemberListResponse)
def list_project_members(req: ProjectMemberListRequest, service: MemoryService = Depends(get_memory_service)) -> ProjectMemberListResponse:
    return service.list_project_members(req)


@app.post("/v1/project/member/remove", response_model=ProjectMemberRemoveResponse)
def remove_project_member(req: ProjectMemberRemoveRequest, service: MemoryService = Depends(get_memory_service)) -> ProjectMemberRemoveResponse:
    return service.remove_project_member(req)


@app.post("/v1/project/leave", response_model=ProjectLeaveResponse)
def leave_project(req: ProjectLeaveRequest, service: MemoryService = Depends(get_memory_service)) -> ProjectLeaveResponse:
    return service.leave_project(req)


@app.post("/v1/project/admin/memory/action", response_model=ProjectAdminMemoryActionResponse)
def project_admin_memory_action(req: ProjectAdminMemoryActionRequest, service: MemoryService = Depends(get_memory_service)) -> ProjectAdminMemoryActionResponse:
    return service.project_admin_memory_action(req)


@app.post("/v1/project/settings/get", response_model=ProjectSettingsGetResponse)
def get_project_settings(req: ProjectSettingsGetRequest, service: MemoryService = Depends(get_memory_service)) -> ProjectSettingsGetResponse:
    return service.get_project_settings(req)


@app.post("/v1/project/settings/update", response_model=ProjectSettingsUpdateResponse)
def update_project_settings(req: ProjectSettingsUpdateRequest, service: MemoryService = Depends(get_memory_service)) -> ProjectSettingsUpdateResponse:
    return service.update_project_settings(req)


@app.post("/v1/project/join/request", response_model=ProjectJoinRequestResponse)
def request_join_project(req: ProjectJoinRequestCreate, service: MemoryService = Depends(get_memory_service)) -> ProjectJoinRequestResponse:
    return service.request_join_project(req)


@app.post("/v1/project/join/list", response_model=ProjectJoinListResponse)
def list_join_requests(req: ProjectJoinListRequest, service: MemoryService = Depends(get_memory_service)) -> ProjectJoinListResponse:
    return service.list_join_requests(req)


@app.post("/v1/project/join/review", response_model=ProjectJoinReviewResponse)
def review_join_request(req: ProjectJoinReviewRequest, service: MemoryService = Depends(get_memory_service)) -> ProjectJoinReviewResponse:
    return service.review_join_request(req)


@app.get("/ui/user")
def user_ui() -> FileResponse:
    return FileResponse(UI_DIR / "user.html")


@app.get("/ui/admin")
def admin_ui() -> FileResponse:
    return FileResponse(UI_DIR / "admin.html")
