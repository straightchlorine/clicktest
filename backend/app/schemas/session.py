"""Session request/response schemas."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class SessionCreate(BaseModel):
    """Schema for creating a new session."""

    title: str = Field(default="Untitled Session", min_length=1, max_length=255)


class SessionUpdate(BaseModel):
    """Schema for updating a session."""

    title: str | None = Field(default=None, min_length=1, max_length=255)
    status: str | None = Field(default=None, pattern="^(active|running|completed|failed|stopped)$")


class SessionResponse(BaseModel):
    """Schema for session response."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    status: str
    created_at: datetime
    updated_at: datetime
