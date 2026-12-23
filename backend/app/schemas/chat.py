import uuid
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field

# --- Citation Schemas ---
class CitationBase(BaseModel):
    excerpt: str
    page_number: int | None = None

class CitationCreate(CitationBase):
    document_id: uuid.UUID

class CitationResponse(CitationBase):
    id: uuid.UUID
    message_id: uuid.UUID
    document_id: uuid.UUID
    doc_filename: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)

# --- Message Schemas ---
class MessageBase(BaseModel):
    role: str = Field(..., description="Role must be system, user, or assistant")
    content: str

class MessageCreate(MessageBase):
    pass

class MessageSubmit(BaseModel):
    content: str = Field(..., min_length=1)
    provider: str | None = Field(None, max_length=50)
    web_search: bool = Field(False, description="Enable Tavily web search to supplement RAG context")

class MessageResponse(MessageBase):
    id: uuid.UUID
    chat_id: uuid.UUID
    user_id: uuid.UUID
    provider: str | None = None
    doc_id: uuid.UUID | None = None
    created_at: datetime
    citations: list[CitationResponse] = []
    web_sources: list[dict] | None = None

    model_config = ConfigDict(from_attributes=True)

# --- Chat Schemas ---
class ChatBase(BaseModel):
    title: str = Field(..., max_length=60)
    current_doc_id: uuid.UUID | None = None
    display_name: str | None = None
    original_name: str | None = None
    user_edited_title: str | None = None
    generated_title: str | None = None
    generated_summary: str | None = None
    summary_status: str = "pending"

class ChatCreate(BaseModel):
    title: str | None = Field(None, max_length=60, description="Auto-generated if not provided")
    current_doc_id: uuid.UUID | None = None

class ChatUpdate(BaseModel):
    title: str | None = Field(None, max_length=60)
    display_name: str | None = Field(None, min_length=1, max_length=100)
    current_doc_id: uuid.UUID | None = None
    last_provider: str | None = Field(None, max_length=50)
    user_edited_title: str | None = None

class ChatResponse(ChatBase):
    id: uuid.UUID
    user_id: uuid.UUID
    last_provider: str | None = None
    is_unified: bool = False
    is_workspace_chat: bool = False
    project_id: uuid.UUID | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)

class ChatDetailResponse(ChatResponse):
    messages: list[MessageResponse] = []
