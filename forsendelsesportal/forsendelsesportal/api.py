from ninja import Field, Query, Schema
from ninja_extra import api_controller, permissions, route

from forsendelsesportal.models import DocumentStatus, DocumentType


class DocumentQuerySchema(Schema):
    recipient_id: str = Field(
        pattern=r"^\d{8}(?:\d{2})?$",
        gt=10000000,
        description="Recipient's CVR number (8 digits) or CPR number (10 digits)",
        json_schema_extra={"example": "0101011234"},
    )
    document_type: str = Field(
        pattern="|".join(DocumentType),
        description="Document type. "
        + ", ".join(
            [
                f"{document_type} = {document_type.label} ({document_type.name})"
                for document_type in DocumentType
            ]
        ),
        json_schema_extra={
            "example": "FS",
            "enum": [str(document_type) for document_type in DocumentType],
        },
    )
    tax_year: int = Field(
        ge=2020,
        lt=3000,
        description="Relevant tax year",
        json_schema_extra={
            "example": 2026,
        },
    )


class DocumentStatusSchema(Schema):
    status: DocumentStatus = Field(
        description="Document status. "
        + ", ".join(
            [f"{status} = {status.label} ({status.name})" for status in DocumentStatus]
        ),
        json_schema_extra={
            "example": "F",
        },
    )
    message: str = Field(
        description="Status message. May contain error details.",
        json_schema_extra={
            "example": "Already sent",
        },
    )


pdf_response_spec = {
    "responses": {
        200: {
            "description": "PDF File",
            "content": {
                "application/pdf": {
                    "schema": {
                        "type": "string",
                        "format": "binary",
                    }
                }
            },
        },
        403: {
            "description": "Access Denied",
        },
        404: {
            "description": "Not Found",
        },
    }
}


@api_controller(
    "/document", tags=["Document"], permissions=[permissions.IsAuthenticated]
)
class DocumentAPI:

    @route.get(
        "",
        url_name="document_get",
        openapi_extra=pdf_response_spec,
    )
    def get(self, query: Query[DocumentQuerySchema]):
        raise NotImplementedError  # pragma: no cover

    @route.post(
        "",
        url_name="document_create",
        response={
            201: DocumentStatusSchema,
            403: None,
            404: None,
            409: DocumentStatusSchema,
            500: DocumentStatusSchema,
        },
    )
    def create(self, payload: DocumentQuerySchema) -> DocumentStatusSchema:
        raise NotImplementedError  # pragma: no cover
