import uuid
from datetime import datetime
from typing import Any, Dict, Optional
from pydantic import BaseModel, ConfigDict

class DocumentBase(BaseModel):
    filename: str
    size_bytes: int
    expiry_at: datetime

class DocumentCreate(DocumentBase):
    r2_key: str

class DocumentUpdate(BaseModel):
    filename: str

class DocumentResponse(DocumentBase):
    id: uuid.UUID
    user_id: uuid.UUID
    status: str = "pending"
    indexing_status: str = "indexed"
    summary: str | None = None
    uploaded_at: datetime
    chunk_config: Optional[Dict[str, Any]] = None
    embedding_model_version: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)

