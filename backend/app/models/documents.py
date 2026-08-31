"""Document management request and response models used by the current API."""

from datetime import datetime

from pydantic import BaseModel


class DocumentInfo(BaseModel):
    """Metadata for an uploaded and normalized knowledge document."""

    name: str
    size_bytes: int
    modified_at: datetime
    extension: str
    source_name: str | None = None
    source_extension: str | None = None
    parser: str | None = None
    knowledge_base_id: str = "default"


class DeleteDocumentResponse(BaseModel):
    """Files removed by a document deletion operation."""

    deleted: list[str]
