from datetime import datetime

from pydantic import BaseModel, Field, model_validator


class ChatMessage(BaseModel):
    role: str
    content: str
    timestamp: datetime | None = None


class ToolTraceItem(BaseModel):
    command: str | None = None
    error: str | None = None
    exit_code: int | None = None
    changed_files: list[str] = Field(default_factory=list)
    duration_ms: int | None = None


class UserFeedbackContext(BaseModel):
    resolved: bool | None = None
    score: int | None = None
    notes: str | None = None


class SessionContext(BaseModel):
    tenant_id: str = "default"
    user_id: str
    project_id: str
    session_id: str | None = None
    tags: list[str] = Field(default_factory=list)

    conversation_window: list[ChatMessage] = Field(default_factory=list)
    tool_trace: list[ToolTraceItem] = Field(default_factory=list)
    artifact_diff: str | None = None
    user_feedback: UserFeedbackContext | None = None


class MemoryCard(BaseModel):
    title: str
    solutions: str = ""
    trouble_shooting: str = ""
    applicability: list[str] = Field(default_factory=list)
    anti_patterns: list[str] = Field(default_factory=list)
    confidence: float = 0.6


class MemoryConflictItem(BaseModel):
    memory_id: str
    title: str
    project_id: str
    status: str
    version: int
    updated_at: datetime
    score: float | None = None


class MemoryConflictOption(BaseModel):
    action: str
    label: str
    description: str


class ConflictAwareResponse(BaseModel):
    action: str | None = None
    confirmation_required: bool = False
    conflict_type: str | None = None
    conflict_memory: MemoryConflictItem | None = None
    similar_memories: list[MemoryConflictItem] = Field(default_factory=list)
    message: str | None = None
    recommendation: str | None = None
    options: list[MemoryConflictOption] = Field(default_factory=list)


class DraftMemoryRequest(BaseModel):
    session_context: SessionContext


class UserRegisterRequest(BaseModel):
    tenant_id: str = "default"
    user_id: str
    password: str = Field(min_length=6, max_length=128)


class UserRegisterResponse(BaseModel):
    registered: bool
    user_id: str
    session_token: str | None = None
    status: str
    reason: str | None = None


class UserLoginRequest(BaseModel):
    tenant_id: str = "default"
    user_id: str
    password: str = Field(min_length=1, max_length=128)


class UserLoginResponse(BaseModel):
    authenticated: bool
    user_id: str | None = None
    session_token: str | None = None
    status: str
    reason: str | None = None


class UserSessionRequest(BaseModel):
    tenant_id: str = "default"
    session_token: str


class UserSessionResponse(BaseModel):
    authenticated: bool
    user_id: str | None = None
    session_token: str | None = None
    status: str
    reason: str | None = None


class UserLogoutRequest(BaseModel):
    tenant_id: str = "default"
    session_token: str


class UserLogoutResponse(BaseModel):
    logged_out: bool
    status: str


class DraftMemoryResponse(BaseModel):
    draft_id: str
    scenario_key: str
    card: MemoryCard
    quality_notes: list[str] = Field(default_factory=list)


class UserDraftListRequest(BaseModel):
    tenant_id: str = "default"
    user_id: str
    project_id: str | None = None
    status: str | None = None
    limit: int = Field(default=200, ge=1, le=1000)


class DraftRecord(BaseModel):
    draft_id: str
    title: str
    solutions: str = ""
    trouble_shooting: str = ""
    project_id: str
    session_id: str | None = None
    scenario_key: str
    status: str
    confidence: float = 0.6
    created_at: datetime
    updated_at: datetime


class UserDraftListResponse(BaseModel):
    items: list[DraftRecord]


class UserDraftDeleteRequest(BaseModel):
    tenant_id: str = "default"
    user_id: str
    draft_id: str


class UserDraftDeleteResponse(BaseModel):
    deleted: bool
    draft_id: str
    status: str
    reason: str | None = None


class SessionFinalizeRequest(BaseModel):
    session_context: SessionContext
    auto_commit: bool = False
    user_rating: int | None = Field(default=None, ge=1, le=5)
    edited_content: MemoryCard | None = None
    visibility: str = "private"


class SessionFinalizeResponse(BaseModel):
    draft: DraftMemoryResponse
    commit: "CommitMemoryResponse | None" = None


class CommitMemoryRequest(BaseModel):
    tenant_id: str = "default"
    user_id: str
    project_id: str
    draft_id: str
    user_rating: int | None = Field(default=None, ge=1, le=5)
    edited_content: MemoryCard | None = None
    visibility: str = "private"
    ignore_similar_conflict: bool = False
    confirm_existing_memory_id: str | None = None
    confirm_create_new: bool = False


class CommitMemoryResponse(ConflictAwareResponse):
    committed: bool
    action: str
    reason: str | None = None
    memory_id: str | None = None
    version: int | None = None
    status: str


class RetrieveMemoryRequest(BaseModel):
    tenant_id: str = "default"
    user_id: str
    project_id: str
    query: str
    top_k: int = Field(default=5, ge=1, le=50)
    project_ids: list[str] = Field(default_factory=list)
    include_group_memories: bool = True
    include_shared_memories: bool = True


class RetrievedMemory(BaseModel):
    memory_id: str
    score: float
    title: str
    solutions: str = ""
    trouble_shooting: str = ""
    applicability: list[str]
    anti_patterns: list[str]
    rating: int
    confidence: float
    version: int
    visibility: str
    owner_user_id: str
    project_id: str
    read_only: bool = False
    from_share_id: str | None = None
    updated_at: datetime


class RetrieveMemoryResponse(BaseModel):
    items: list[RetrievedMemory]


class MemoryFeedbackRequest(BaseModel):
    tenant_id: str = "default"
    user_id: str
    project_id: str
    memory_id: str
    useful: bool
    score: int = Field(ge=1, le=5)


class MemoryFeedbackResponse(BaseModel):
    memory_id: str
    confidence: float
    rating: int
    status: str


class ShareMemoryRequest(BaseModel):
    tenant_id: str = "default"
    memory_id: str
    from_user_id: str
    to_user_id: str | None = None
    to_project_id: str | None = None
    mode: str = "readonly"

    @model_validator(mode="after")
    def validate_target(self):
        if not self.to_user_id and not self.to_project_id:
            raise ValueError("either to_user_id or to_project_id is required")
        if self.to_user_id and self.to_project_id:
            raise ValueError("only one target is allowed")
        return self


class ShareMemoryResponse(BaseModel):
    share_id: str
    memory_id: str
    mode: str
    status: str


class AcceptShareRequest(BaseModel):
    tenant_id: str = "default"
    share_id: str
    user_id: str
    project_id: str


class AcceptShareResponse(BaseModel):
    accepted: bool
    share_id: str
    memory_id: str | None = None
    status: str
    reason: str | None = None


class RevokeShareRequest(BaseModel):
    tenant_id: str = "default"
    share_id: str
    requester_user_id: str | None = None


class RevokeShareResponse(BaseModel):
    revoked: bool
    share_id: str
    status: str
    reason: str | None = None


class DismissShareRequest(BaseModel):
    tenant_id: str = "default"
    share_id: str
    user_id: str
    project_id: str


class DismissShareResponse(BaseModel):
    dismissed: bool
    share_id: str
    status: str
    reason: str | None = None


class BookmarkMemoryRequest(BaseModel):
    tenant_id: str = "default"
    user_id: str
    project_id: str
    memory_id: str


class BookmarkMemoryResponse(BaseModel):
    bookmarked: bool
    memory_id: str
    share_id: str | None = None
    status: str
    reason: str | None = None


class UserMemoryDeleteRequest(BaseModel):
    tenant_id: str = "default"
    user_id: str
    project_id: str
    memory_id: str


class UserMemoryDeleteResponse(BaseModel):
    deleted: bool
    memory_id: str
    status: str
    reason: str | None = None


class UserMemoryRestoreRequest(BaseModel):
    tenant_id: str = "default"
    user_id: str
    project_id: str
    memory_id: str


class UserMemoryRestoreResponse(BaseModel):
    restored: bool
    memory_id: str
    version: int | None = None
    status: str
    reason: str | None = None


class UserMemoryUpdateRequest(BaseModel):
    tenant_id: str = "default"
    user_id: str
    project_id: str
    memory_id: str
    title: str | None = None
    solutions: str | None = None
    trouble_shooting: str | None = None
    visibility: str | None = None
    new_project_id: str | None = None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    heat_score_override: float | None = Field(default=None, ge=0.0)


class UserMemoryUpdateResponse(BaseModel):
    memory_id: str
    version: int
    status: str
    visibility: str


class UserDirectCreateMemoryRequest(BaseModel):
    tenant_id: str = "default"
    user_id: str
    project_id: str
    title: str
    solutions: str = ""
    trouble_shooting: str = ""
    visibility: str = "private"
    ignore_similar_conflict: bool = False
    confirm_existing_memory_id: str | None = None
    confirm_create_new: bool = False


class UserDirectCreateMemoryResponse(ConflictAwareResponse):
    created: bool
    memory_id: str | None = None
    status: str
    reason: str | None = None


class ShareListRequest(BaseModel):
    tenant_id: str = "default"
    user_id: str | None = None
    project_id: str | None = None
    status: str | None = None
    limit: int = Field(default=200, ge=1, le=1000)


class ShareRecord(BaseModel):
    share_id: str
    memory_id: str
    title: str | None = None
    from_user_id: str
    to_user_id: str | None
    to_project_id: str | None
    mode: str
    status: str
    accepted_by_user_id: str | None
    accepted_memory_id: str | None
    created_at: datetime


class ShareListResponse(BaseModel):
    items: list[ShareRecord]


class StatsRequest(BaseModel):
    tenant_id: str = "default"
    user_id: str | None = None
    project_id: str | None = None


class StatsResponse(BaseModel):
    total_memories: int
    active_memories: int
    deprecated_memories: int
    private_memories: int
    group_memories: int
    shared_memories: int
    total_drafts: int
    total_projects: int
    total_project_members: int
    total_shares: int
    accepted_shares: int
    avg_rating: float
    avg_confidence: float


class MemoryMetricItem(BaseModel):
    memory_id: str
    title: str
    solutions: str = ""
    trouble_shooting: str = ""
    user_id: str
    project_id: str
    source_kind: str = "own"
    read_only: bool = False
    from_share_id: str | None = None
    visibility: str
    status: str
    version: int
    rating: int
    confidence: float
    update_count: int
    feedback_count: int
    retrieve_hits: int
    useful_feedback_count: int
    heat_score: float
    update_frequency_per_30d: float
    updated_at: datetime
    last_retrieve_at: datetime | None = None
    embedding_space_id: str | None = None
    embedding_status: str | None = None
    embedding_content_hash_matches: bool | None = None
    embedding_generated_at: datetime | None = None


class UserMemoryListRequest(BaseModel):
    tenant_id: str = "default"
    user_id: str
    project_id: str
    project_ids: list[str] = Field(default_factory=list)
    include_group_memories: bool = True
    include_shared_memories: bool = True
    include_deprecated: bool = False


class UserMemoryListResponse(BaseModel):
    items: list[MemoryMetricItem]


class AdminMemoryListRequest(BaseModel):
    tenant_id: str = "default"
    user_id: str | None = None
    project_id: str | None = None
    status: str | None = None
    visibility: str | None = None
    limit: int = Field(default=500, ge=1, le=2000)


class AdminMemoryListResponse(BaseModel):
    items: list[MemoryMetricItem]


class AdminMemoryUpdateRequest(BaseModel):
    tenant_id: str = "default"
    memory_id: str
    title: str | None = None
    solutions: str | None = None
    trouble_shooting: str | None = None
    applicability: list[str] | None = None
    anti_patterns: list[str] | None = None
    status: str | None = None
    visibility: str | None = None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    heat_score_override: float | None = Field(default=None, ge=0.0)


class AdminMemoryUpdateResponse(BaseModel):
    memory_id: str
    version: int
    status: str
    visibility: str


class EmbeddingSpaceRecord(BaseModel):
    space_id: str
    provider: str
    model: str
    dimension: int
    metric: str
    input_version: str
    status: str
    is_default_write: bool = False
    is_default_query: bool = False


class AdminEmbeddingSpaceListRequest(BaseModel):
    tenant_id: str = "default"


class AdminEmbeddingSpaceListResponse(BaseModel):
    items: list[EmbeddingSpaceRecord]


class AdminEmbeddingRebuildPreviewRequest(BaseModel):
    tenant_id: str = "default"
    memory_ids: list[str] = Field(default_factory=list)
    user_id: str | None = None
    project_id: str | None = None
    status: str | None = None
    visibility: str | None = None
    space_id: str | None = None
    force: bool = False
    limit: int = Field(default=200, ge=1, le=2000)


class AdminEmbeddingRebuildItem(BaseModel):
    memory_id: str
    title: str
    project_id: str
    user_id: str
    action: str
    reason: str
    space_id: str
    content_hash: str


class AdminEmbeddingRebuildPreviewResponse(BaseModel):
    space: EmbeddingSpaceRecord
    total: int
    rebuild_count: int
    skipped_count: int
    force: bool = False
    items: list[AdminEmbeddingRebuildItem]


class AdminEmbeddingRebuildRequest(BaseModel):
    tenant_id: str = "default"
    memory_ids: list[str] = Field(default_factory=list)
    user_id: str | None = None
    project_id: str | None = None
    status: str | None = None
    visibility: str | None = None
    space_id: str | None = None
    force: bool = False
    limit: int = Field(default=200, ge=1, le=2000)


class AdminEmbeddingRebuildResponse(BaseModel):
    space: EmbeddingSpaceRecord
    total: int
    rebuilt_count: int
    skipped_count: int
    failed_count: int
    force: bool = False
    items: list[AdminEmbeddingRebuildItem]


class UserInsightsRequest(BaseModel):
    tenant_id: str = "default"
    user_id: str
    project_id: str
    project_ids: list[str] = Field(default_factory=list)
    top_n: int = Field(default=10, ge=1, le=100)
    include_group_memories: bool = True
    include_shared_memories: bool = True


class UserInsightsResponse(BaseModel):
    generated_at: datetime
    items: list[MemoryMetricItem]


class UserBootstrapRequest(BaseModel):
    tenant_id: str = "default"
    user_id: str
    preferred_project_id: str | None = None


class UserBootstrapResponse(BaseModel):
    verified: bool
    tenant_id: str
    user_id: str
    selected_project_id: str
    project_ids: list[str]
    user_options: list[str] = Field(default_factory=list)
    memory_count: int
    incoming_share_count: int
    project_roles: dict[str, str] = Field(default_factory=dict)
    pending_join_requests: dict[str, int] = Field(default_factory=dict)


class AdminMemoryOption(BaseModel):
    memory_id: str
    title: str
    user_id: str
    project_id: str
    visibility: str
    status: str


class AdminBootstrapRequest(BaseModel):
    tenant_id: str = "default"
    memory_limit: int = Field(default=300, ge=1, le=2000)


class AdminBootstrapResponse(BaseModel):
    tenant_id: str
    project_ids: list[str]
    user_ids: list[str]
    memories: list[AdminMemoryOption]


class ProjectCreateRequest(BaseModel):
    tenant_id: str = "default"
    user_id: str
    project_id: str


class ProjectCreateResponse(BaseModel):
    created: bool
    project_id: str
    role: str
    reason: str | None = None


class ProjectMemberAddRequest(BaseModel):
    tenant_id: str = "default"
    project_id: str
    requester_user_id: str
    user_id: str
    role: str = "member"


class ProjectMemberAddResponse(BaseModel):
    added: bool
    project_id: str
    user_id: str
    role: str


class ProjectMemberRecord(BaseModel):
    user_id: str
    role: str
    joined_at: datetime


class ProjectMemberListRequest(BaseModel):
    tenant_id: str = "default"
    project_id: str
    requester_user_id: str


class ProjectMemberListResponse(BaseModel):
    project_id: str
    members: list[ProjectMemberRecord]
    join_mode: str = "apply"


class ProjectMemberRemoveRequest(BaseModel):
    tenant_id: str = "default"
    project_id: str
    requester_user_id: str
    user_id: str


class ProjectMemberRemoveResponse(BaseModel):
    removed: bool
    project_id: str
    user_id: str


class ProjectLeaveRequest(BaseModel):
    tenant_id: str = "default"
    project_id: str
    user_id: str


class ProjectLeaveResponse(BaseModel):
    left: bool
    project_id: str
    user_id: str
    status: str
    reason: str | None = None


class ProjectAdminMemoryActionRequest(BaseModel):
    tenant_id: str = "default"
    project_id: str
    requester_user_id: str
    memory_id: str
    action: str


class ProjectAdminMemoryActionResponse(BaseModel):
    memory_id: str
    action: str
    status: str


class ProjectSettingsGetRequest(BaseModel):
    tenant_id: str = "default"
    project_id: str
    user_id: str


class ProjectSettingsGetResponse(BaseModel):
    project_id: str
    join_mode: str
    created_by: str | None = None
    pending_request_count: int = 0


class ProjectSettingsUpdateRequest(BaseModel):
    tenant_id: str = "default"
    project_id: str
    requester_user_id: str
    join_mode: str


class ProjectSettingsUpdateResponse(BaseModel):
    project_id: str
    join_mode: str
    status: str


class ProjectJoinRequestCreate(BaseModel):
    tenant_id: str = "default"
    project_id: str
    user_id: str
    message: str | None = None


class ProjectJoinRequestResponse(BaseModel):
    request_id: str | None = None
    project_id: str
    user_id: str
    status: str
    reason: str | None = None


class ProjectJoinRequestRecord(BaseModel):
    request_id: str
    project_id: str
    user_id: str
    status: str
    message: str | None = None
    created_at: datetime


class ProjectJoinListRequest(BaseModel):
    tenant_id: str = "default"
    project_id: str
    requester_user_id: str
    status: str | None = None


class ProjectJoinListResponse(BaseModel):
    items: list[ProjectJoinRequestRecord]


class ProjectJoinReviewRequest(BaseModel):
    tenant_id: str = "default"
    project_id: str
    requester_user_id: str
    request_id: str
    action: str


class ProjectJoinReviewResponse(BaseModel):
    request_id: str
    action: str
    status: str
    reason: str | None = None


class AdminDeleteUserRequest(BaseModel):
    tenant_id: str = "default"
    user_id: str


class AdminDeleteUserResponse(BaseModel):
    deleted: bool
    user_id: str
    status: str
    reason: str | None = None


class AdminDeleteProjectRequest(BaseModel):
    tenant_id: str = "default"
    project_id: str


class AdminDeleteProjectResponse(BaseModel):
    deleted: bool
    project_id: str
    status: str
    reason: str | None = None


class ChangePasswordRequest(BaseModel):
    tenant_id: str = "default"
    user_id: str
    old_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=6, max_length=128)


class ChangePasswordResponse(BaseModel):
    changed: bool
    status: str
    reason: str | None = None


class AdminResetPasswordRequest(BaseModel):
    tenant_id: str = "default"
    user_id: str
    new_password: str = Field(min_length=6, max_length=128)


class AdminResetPasswordResponse(BaseModel):
    reset: bool
    status: str
    reason: str | None = None


SessionFinalizeResponse.model_rebuild()
