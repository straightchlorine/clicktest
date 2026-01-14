"""Tool call request/response schemas."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ToolCallCreate(BaseModel):
    """Schema for creating a tool call record."""

    tool_name: str = Field(..., min_length=1)
    input: str = Field(...)


class ToolCallResponse(BaseModel):
    """Schema for tool call response."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    message_id: str
    tool_name: str
    input: str
    output: str | None = None
    error: str | None = None
    status: str
    created_at: datetime
