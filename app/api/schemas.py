"""Pydantic request/response models for S1-01 endpoints (docs/api/01, 02, 12)."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

ProjectStatus = Literal["in_progress", "awaiting_confirm", "completed", "draft"]
ProjectPriority = Literal["P0", "P1", "P2", "P3"]

ShortText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)]
DescriptionText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)]
TagText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32)]


class Features(BaseModel):
    demo_tools: bool
    demo_shared_owner: bool = False
    aigc: str = "mock"
    custom_agents: bool = False


class Limits(BaseModel):
    message_chars: int = 32000
    conversation_queue: int = 20
    message_attachments: int = 4
    quota_enforcement: str = "enforced"


class DefaultProjectBrief(BaseModel):
    id: str
    key: str
    name: str
    is_default: bool
    default_branch: str
    status: str
    priority: str


class ProjectBrief(BaseModel):
    id: str
    key: str
    name: str
    is_default: bool
    status: str
    priority: str


class SessionBootstrapResponse(BaseModel):
    owner_created: bool
    authenticated: bool = True
    default_project: DefaultProjectBrief
    projects: list[ProjectBrief]
    system_provider_ok: bool = True
    features: Features
    limits: Limits


class SessionResponse(BaseModel):
    authenticated: bool = True
    default_project_id: str
    project_count: int
    system_provider_ok: bool
    features: Features
    limits: Limits


class HomeIssueProgress(BaseModel):
    done: int
    total: int


class HomeDefaultProject(BaseModel):
    id: str
    key: str
    name: str
    is_default: bool


class HomeProject(BaseModel):
    id: str
    key: str
    name: str
    is_default: bool
    status: str
    priority: str
    issue_progress: HomeIssueProgress


class Suggestion(BaseModel):
    id: str
    title: str
    prompt: str


class RecentConversation(BaseModel):
    id: str
    project_id: str
    title: str
    status: str
    last_message_at: str | None = None
    created_at: str | None = None


class HomeResponse(BaseModel):
    default_project: HomeDefaultProject
    projects: list[HomeProject]
    needs_you_count: int
    recent_conversations: list[RecentConversation]
    suggestions: list[Suggestion]


class HomeMessageRequest(BaseModel):
    content: str
    attachment_ids: list[str] = Field(default_factory=list)
    conversation_id: str | None = None


class MessageAttachmentOut(BaseModel):
    asset_id: str
    position: int
    kind: str
    mime: str | None = None
    filename: str | None = None
    width: int | None = None
    height: int | None = None
    thumbnail_url: str | None = None


class MessageOut(BaseModel):
    id: str
    project_id: str
    conversation_id: str
    role: str
    agent_key: str | None = None
    status: str
    queue_order: int
    reply_to_message_id: str | None = None
    content: str
    attachments: list[MessageAttachmentOut] = Field(default_factory=list)
    card_id: str | None = None
    error: dict[str, Any] | None = None
    created_at: str | None = None
    updated_at: str | None = None


class HomeMessageResponse(BaseModel):
    project_id: str
    conversation_id: str
    message: MessageOut


class IssueProgressOut(BaseModel):
    total: int
    done: int
    todo: int
    in_progress: int
    in_review: int


class ProjectOut(BaseModel):
    id: str
    key: str
    name: str
    description: str
    status: str
    priority: str
    tags: list[str]
    is_default: bool
    default_branch: str
    slug: str | None
    head_version_id: str | None
    published_version_id: str | None
    published_entry_route: str | None
    published_at: str | None
    published_url: str | None
    issue_progress: IssueProgressOut
    created_at: str | None
    updated_at: str | None
    last_activity_at: str | None


class ProjectListResponse(BaseModel):
    items: list[ProjectOut]
    next_cursor: str | None = None


class ProjectCreateRequest(BaseModel):
    name: ShortText | None = None
    description: DescriptionText | None = None
    priority: ProjectPriority | None = None
    tags: list[TagText] | None = Field(default=None, max_length=20)


class ProjectPatchRequest(BaseModel):
    name: ShortText | None = None
    description: DescriptionText | None = None
    status: ProjectStatus | None = None
    priority: ProjectPriority | None = None
    tags: list[TagText] | None = Field(default=None, max_length=20)
    slug: str | None = None
    # Read-only fields are declared so we can return 422 readonly_field explicitly.
    key: Any = None
    is_default: Any = None
    head_version_id: Any = None
    published_version_id: Any = None


class OverviewProject(BaseModel):
    id: str
    name: str
    status: str
    priority: str
    slug: str | None


class OverviewVersion(BaseModel):
    id: str
    number: int
    status: str
    branch: str
    summary: str | None = None
    eval_score: str | None = None


class OverviewPublished(BaseModel):
    version_id: str | None
    url: str | None
    published_at: str | None


class OverviewCurrent(BaseModel):
    branch: str | None
    version_id: str | None
    conversation_id: str | None


class TeamMember(BaseModel):
    id: str
    key: str
    name: str
    role: str
    avatar: str
    status: str = "idle"
    schedulable: bool = True


class VersionTreeNode(BaseModel):
    id: str
    number: int
    status: str
    branch: str
    summary: str | None = None
    parent_version_id: str | None = None


class VersionTreeEdge(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    from_: str = Field(alias="from")
    to: str
    edge_type: str = "parent"


class VersionTree(BaseModel):
    nodes: list[VersionTreeNode]
    edges: list[VersionTreeEdge]


class NeedsYouItem(BaseModel):
    request_id: str
    card_id: str | None
    conversation_id: str | None = None
    kind: str
    title: str
    auth_url: str | None = None
    created_at: str | None


class ActivityItem(BaseModel):
    seq: int
    type: str
    created_at: str | None
    summary: str


class RunStepOut(BaseModel):
    ticket_id: str | None = None
    assignment_id: str | None = None
    agent_key: str | None = None
    run_id: str | None = None
    round_index: int | None = None
    step_index: int
    title: str
    status: str
    detail: str | None = None
    created_at: str | None = None


class ProjectOverviewResponse(BaseModel):
    project: OverviewProject
    head_version: OverviewVersion | None
    published: OverviewPublished
    current: OverviewCurrent
    team: list[TeamMember]
    version_tree: VersionTree
    issue_progress: IssueProgressOut | None = None
    needs_you: list[NeedsYouItem]
    recent_activity: list[ActivityItem]
    run_steps: list[RunStepOut] = Field(default_factory=list)


class ErrorBody(BaseModel):
    code: str
    message: str
    details: dict[str, Any] | None = None


class ErrorEnvelope(BaseModel):
    error: ErrorBody
    request_id: str | None = None


# Common error responses merged into every /api/* route (docs/api/README.md §3.2).
COMMON_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    401: {"model": ErrorEnvelope},
    403: {"model": ErrorEnvelope},
    404: {"model": ErrorEnvelope},
    409: {"model": ErrorEnvelope},
}


class AgentSummary(TeamMember):
    pass


class ConversationTeamMember(BaseModel):
    agent_id: str
    key: str
    name: str
    role: str
    avatar: str
    schedulable: bool = True


class ConversationOut(BaseModel):
    id: str
    project_id: str
    title: str
    thread_key: str
    status: str
    current_branch: str
    current_version_id: str | None
    team: list[ConversationTeamMember]
    queued_count: int
    last_message_at: str | None
    created_at: str | None
    updated_at: str | None


class ConversationListResponse(BaseModel):
    items: list[ConversationOut]
    next_cursor: str | None = None


class ConversationCreateRequest(BaseModel):
    title: str | None = None
    agent_ids: list[str] | None = None


class ConversationPatchRequest(BaseModel):
    title: str | None = None
    current_branch: str | None = None
    current_version_id: str | None = None


class TeamResponse(BaseModel):
    items: list[AgentSummary]


class TeamPutRequest(BaseModel):
    agent_ids: list[str]


class MessageListResponse(BaseModel):
    items: list[MessageOut]
    next_cursor: str | None = None


class MessageCreateRequest(BaseModel):
    content: str
    attachment_ids: list[str] = Field(default_factory=list)


class MessagePatchRequest(BaseModel):
    content: str | None = None
    attachment_ids: list[str] | None = None


class MessageDeleteResponse(BaseModel):
    id: str
    status: str


class StopRequest(BaseModel):
    cancel_queued: bool = True


class StopResponse(BaseModel):
    stopped: bool
    ticket_id: str | None = None
    cancelled_message_ids: list[str] = Field(default_factory=list)
    preserved_draft_version_id: str | None = None


class CardOut(BaseModel):
    id: str
    project_id: str
    conversation_id: str | None = None
    ticket_id: str | None = None
    request_id: str | None = None
    kind: str
    state: str
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: str | None = None
    completed_at: str | None = None


class CardListResponse(BaseModel):
    items: list[CardOut]
    next_cursor: str | None = None


class CardActionRequest(BaseModel):
    action: str
    payload: dict[str, Any] | None = None


class RequestOut(BaseModel):
    id: str
    project_id: str
    ticket_id: str | None = None
    card_id: str | None = None
    conversation_id: str | None = None
    kind: str
    status: str
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: str | None = None
    answered_at: str | None = None
    expires_at: str | None = None


class RequestRespondRequest(BaseModel):
    action: str
    value: Any = None


class RequestRespondResponse(BaseModel):
    request: RequestOut
    card: CardOut | None = None
    accepted: bool
    idempotent: bool


# --------------------------------------------------------------------------- #
# S1-06 preview / publish / host routing / atomsdb
# --------------------------------------------------------------------------- #
class PreviewLinkRequest(BaseModel):
    rotate: bool = False


class PreviewLinkOut(BaseModel):
    version_id: str
    preview_slug: str
    preview_url: str
    preview_enabled: bool
    preview_expires_at: str | None = None


class PreviewLinkDisabledOut(BaseModel):
    version_id: str
    preview_enabled: bool


class PublishRequest(BaseModel):
    version_id: str | None = None
    entry_route: str | None = None
    slug: str | None = None


class UnpublishRequest(BaseModel):
    slug: str | None = None


class PublishStatusOut(BaseModel):
    project_id: str
    slug: str | None
    published_version_id: str | None
    published_url: str | None
    published_entry_route: str | None
    published_at: str | None
    head_version_id: str | None
    latest_verified_version_id: str | None
    update_available: bool


class AppStateItemOut(BaseModel):
    key: str
    value: Any
    updated_at: str | None = None


class AppStateListResponse(BaseModel):
    namespace: str
    client_id: str
    items: list[AppStateItemOut]
    total: int


class AppStateDeleteResponse(BaseModel):
    key: str
    deleted: bool


class AppStateBatchResultOut(BaseModel):
    op: str
    key: str


class AppStateBatchResponse(BaseModel):
    applied: int
    results: list[AppStateBatchResultOut]


# --------------------------------------------------------------------------- #
# S1-09 version read / file / diff / restore
# --------------------------------------------------------------------------- #
class VersionSummaryOut(BaseModel):
    id: str
    project_id: str
    number: int
    status: str
    branch: str
    parent_version_id: str | None = None
    restored_from_version_id: str | None = None
    source_type: str
    source_id: str | None = None
    ticket_id: str | None = None
    conversation_id: str | None = None
    summary: str
    entry_file: str
    pages: list[Any] = Field(default_factory=list)
    eval_score: str | None = None
    preview_slug: str | None = None
    preview_url: str | None = None
    preview_enabled: bool = False
    preview_expires_at: str | None = None
    pinned: bool = False
    created_at: str | None = None
    verified_at: str | None = None


class VersionListOut(BaseModel):
    items: list[VersionSummaryOut]
    next_cursor: str | None = None


class VersionTreeNodeOut(BaseModel):
    id: str
    number: int
    status: str
    branch: str
    parent_version_id: str | None = None
    summary: str | None = None
    created_at: str | None = None


class VersionTreeEdgeOut(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    from_: str = Field(alias="from")
    to: str
    edge_type: str = "parent"


class VersionTreeOut(BaseModel):
    nodes: list[VersionTreeNodeOut]
    edges: list[VersionTreeEdgeOut]


class VersionBuildOut(BaseModel):
    id: str
    status: str
    duration_ms: int | None = None
    error: Any = None


class VersionRestoredFromOut(BaseModel):
    id: str
    number: int
    status: str
    summary: str | None = None


class VersionDetailOut(VersionSummaryOut):
    file_count: int = 0
    total_bytes: int = 0
    build: VersionBuildOut | None = None
    eval_detail: Any = None
    restored_from: VersionRestoredFromOut | None = None


class VersionFileItemOut(BaseModel):
    path: str
    bytes: int
    sha256: str


class VersionFilesOut(BaseModel):
    version_id: str
    items: list[VersionFileItemOut]
    file_count: int
    total_bytes: int


class VersionFileOut(BaseModel):
    version_id: str
    path: str
    content: str
    bytes: int
    sha256: str
    language: str


class EditVersionFileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: Any = None


class VersionEditResponse(BaseModel):
    version: VersionDetailOut
    build: VersionBuildOut | None = None


class VersionDiffFileOut(BaseModel):
    path: str
    status: str
    additions: int
    deletions: int
    patch: str


class VersionDiffOut(BaseModel):
    version_id: str
    against_version_id: str | None = None
    files: list[VersionDiffFileOut]
    additions: int
    deletions: int
    truncated: bool


class RestoreVersionRequest(BaseModel):
    conversation_id: str
