import logging
import re
from datetime import date
from pathlib import Path
from typing import Annotated, Any, Dict, Tuple

from django.conf import settings
from django.contrib.auth.hashers import check_password
from django.http import HttpRequest
from django.http.response import (
    FileResponse,
    Http404,
)
from login.models import User
from ninja import Field, Query, Schema, Status
from ninja.security import APIKeyHeader
from ninja.security.base import AuthBase
from ninja_extra import ControllerBase, api_controller, permissions, route
from ninja_extra.permissions import BasePermission, IsAuthenticated
from ninja_jwt.authentication import JWTAuth
from pydantic import AfterValidator

from forsendelsesportal.clients.dafo import DafoClient
from forsendelsesportal.clients.eskat import EskatClient
from forsendelsesportal.data import EskatResponse
from forsendelsesportal.exceptions import (
    EboksSendingFailed,
    MessageException,
)
from forsendelsesportal.models import (
    Document,
    DocumentBatch,
    DocumentBatchStatus,
    DocumentStatus,
    DocumentType,
    Template,
)
from forsendelsesportal.validation import (
    validate_recipient_id as util_validate_recipient_id,
)

recipient_id_pattern = re.compile(r"^\d{8}(?:\d{2})?$")
logger = logging.getLogger(__name__)

ACCEPTED_CLIENT_CERT = (
    (
        Path(settings.PITU.get("accepted_client_cert"))  # type: ignore[misc]
        .read_text()
        .replace("-----BEGIN CERTIFICATE-----", "")
        .replace("-----END CERTIFICATE-----", "")
        .replace("\n", "")
        .strip()
    )
    if settings.PITU.get("accepted_client_cert")  # type: ignore[misc]
    else None
)


class APIKeyAuth(APIKeyHeader):
    param_name = "X-API-Key"

    def authenticate(self, request, api_key):
        if api_key is not None:
            for user in User.objects.filter(api_key_hash__isnull=False):
                if check_password(api_key, user.api_key_hash):
                    request.user = user
                    return user
        return None


class PituAuth(AuthBase):
    openapi_type: str = "mutualTLS"

    def __call__(self, request: HttpRequest) -> Any | None:
        return self.authenticate(request)

    def authenticate(self, request):
        # Pitu-serveren udfylder denne
        uxp_client = request.headers.get("Uxp-Client")
        # Traefik skal udfylde denne header med data fra
        # det indkommende klientcertifikat
        client_cert = request.headers.get("X-Forwarded-Tls-Client-Cert")
        # client_cert_info = request.headers.get("X-Forwarded-Tls-Client-Cert-Info")
        # Traefik skal udfylde denne med klientens IP-adresse
        client_ip = request.headers.get("X-Forwarded-For")

        if uxp_client is None:
            return None

        if client_ip is None:
            logger.info("Incoming request with Uxp-Client, without X-Forwarded-For")
            return None

        if client_ip not in settings.PITU["accepted_client_ips"]:
            logger.info(
                f"Incoming request from IP {client_ip} that is not in whitelist"
            )
            return None

        if client_cert != ACCEPTED_CLIENT_CERT:
            logger.info("Incoming request with incorrect certificate")
            return None

        try:
            user = User.objects.get(uxp_client=uxp_client)
        except User.DoesNotExist:
            return None
        request.user = user
        return user


def get_auth_methods():
    """This function defines the authentication methods available for this API."""
    return JWTAuth(), APIKeyAuth(), PituAuth()


class AddDocument(BasePermission):
    def has_permission(
        self, request: HttpRequest, controller: "ControllerBase"
    ) -> bool:
        return request.user.has_perm("forsendelsesportal.add_document")


class ViewDocument(BasePermission):
    def has_permission(
        self, request: HttpRequest, controller: "ControllerBase"
    ) -> bool:
        return request.user.has_perm("forsendelsesportal.view_document")


def validate_recipient_id(value: str) -> str:
    util_validate_recipient_id(value)
    return value


RecipientId = Annotated[str, AfterValidator(validate_recipient_id)]


class DocumentQuerySchema(Schema):
    # Used when an interface needs to look up one document
    recipient_id: RecipientId = Field(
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


# class DocumentsQuerySchema(DocumentQuerySchema):
#     # Used when an interface needs to look up one or more documents
#     recipient_id: RecipientId|List[RecipientId] = Field(
#         description="Recipient's CVR number (8 digits) or CPR number (10 digits)",
#         json_schema_extra={"example": ["0101011234", "0202021234"]},
#     )
#     @property
#     def recipient_id_list(self):
#         if type(self.recipient_id) is str:
#             return [self.recipient_id]
#         return self.recipient_id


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

    @staticmethod
    def get_template(payload: DocumentQuerySchema) -> Template:
        try:
            return Template.objects.get(type=payload.document_type)
        except Template.DoesNotExist:
            raise Http404(f"Template with type {payload.document_type} not found")

    @staticmethod
    def get_document(payload: DocumentQuerySchema) -> Document | None:

        return (
            Document.objects.filter(
                tax_year=payload.tax_year,
                batch__template__type=payload.document_type,
                recipient_id=payload.recipient_id,
            )
            .order_by("-version", "-pk")
            .first()
        )

    #
    # @staticmethod
    # def get_documents(
    #         payload: DocumentsQuerySchema
    # ) -> QuerySet[Document]:
    #     return Document.objects.filter(
    #         tax_year=payload.tax_year,
    #         batch__template__type=payload.document_type,
    #         recipient_id__in=payload.recipient_id_list
    #     )

    @staticmethod
    def send_document(
        document: Document, preexisting: bool = False
    ) -> Tuple[int, DocumentStatusSchema]:
        messages = []
        code = 200
        if preexisting:
            messages.append(
                f"Found existing document (pk={document.pk}) "
                f"for recipient {document.recipient_id}"
            )
        else:
            messages.append(
                f"New document (pk={document.pk}) for {document.recipient_id}"
            )
        try_send = False

        if document.status in (DocumentStatus.QUEUED, DocumentStatus.SENDING):
            messages.append("It is currently in queue to being sent.")
            code = 409

        elif document.status in (DocumentStatus.SENT, DocumentStatus.PRINTED):
            messages.append(
                f"It has already been sent at {document.sent_time}. "
                f"Attempting to send again."
            )
            try_send = True

        elif document.status == DocumentStatus.GENERATED:
            if preexisting:
                messages.append("It was not sent previously. Sending now.")
            try_send = True

        elif document.status == DocumentStatus.FAILED:
            messages.append("It failed sending previously. Attempting to send again.")
            try_send = True

        else:
            raise ValueError(
                f"Invalid document status {document.status}"
            )  # pragma: no cover

        if try_send:
            try:
                document.send()
                messages.append(f"Document sent at {document.sent_time}.")
            except EboksSendingFailed as e:
                messages.append(
                    f"Attempted to send now, but failed with message: {e.message}"
                )
                code = 500
        return code, DocumentStatusSchema(
            status=DocumentStatus(document.status), message="\n".join(messages)
        )

    @route.get(
        "",
        url_name="document_get",
        auth=get_auth_methods(),
        openapi_extra=pdf_response_spec,
        permissions=[IsAuthenticated, ViewDocument],
    )
    def get(self, query: Query[DocumentQuerySchema]):
        document = self.get_document(query)
        if document is None:
            raise Http404
        document, updated = document.update_from_data()
        return FileResponse(
            document.document.open("rb"),
            as_attachment=True,
            filename=f"{document.template.document_type.label.split(' ')[0]}_"
            f"{document.recipient_id}_{document.tax_year}.pdf",
        )

    @route.post(
        "",
        url_name="document_create",
        auth=get_auth_methods(),
        response={
            200: DocumentStatusSchema,
            201: DocumentStatusSchema,
            403: None,
            404: None,
            409: DocumentStatusSchema,
            500: DocumentStatusSchema,
        },
        permissions=[IsAuthenticated, AddDocument],
    )
    def create_single(
        self, payload: DocumentQuerySchema
    ) -> Status[DocumentStatusSchema]:
        template: Template = self.get_template(payload)
        existing_document: Document | None = self.get_document(payload)
        if existing_document:
            code, status = self.send_document(existing_document, True)
            return Status(code, status)

        context: Dict[str, Any] = {}

        # Look up their data in eSkat
        eskat_client = EskatClient.from_settings()
        eskat_data: EskatResponse | None
        try:
            try:
                eskat_data = eskat_client.fetch(
                    id=payload.recipient_id, year=payload.tax_year, type=template.type
                )
            except ValueError as e:
                raise MessageException(
                    f"Eskat data fetch is not implemented "
                    f"for document type {template.type}"
                ) from e

            if eskat_data is None:
                return Status(
                    500,
                    DocumentStatusSchema(
                        status=DocumentStatus.FAILED,
                        message=f"Did not get eskat data "
                        f"for recipient id {payload.recipient_id}",
                    ),
                )
            context.update(eskat_data.to_dict())

            # Look up their data in Datafordeler
            try:
                with DafoClient.from_settings() as dafo_client:
                    dafo_person = dafo_client.get_person(cpr=payload.recipient_id)
                context.update(dafo_person.to_dict())
            except Exception as e:
                # Failure to look up in dafo should not stop the entire process
                logger.exception(e)

            context.update({"generated_date": date.today()})
            batch: DocumentBatch = DocumentBatch.objects.create(
                template=template,
                template_version=template.version_count,
            )
            batch.create_documents(
                contexts={payload.recipient_id: context},  # Just this one person
                tax_year=payload.tax_year,
                version=None,  # Latest template version
            )
            batch.save_status(DocumentBatchStatus.GENERATED)
            document: Document = batch.document_set.get(
                recipient_id=payload.recipient_id
            )

            batch.save_status(DocumentBatchStatus.SENDING)
            code, status = self.send_document(document, False)

            batch.save_status(DocumentBatchStatus.SENT)
            return Status(code, status)
        except MessageException as e:
            return Status(
                500,
                DocumentStatusSchema(status=DocumentStatus.FAILED, message=str(e)),
            )

    #
    # @route.post(
    #     "",
    #     url_name="document_create",
    #     auth=get_auth_methods(),
    #     response={
    #         200: DocumentStatusSchema,
    #         201: DocumentStatusSchema,
    #         403: None,
    #         404: None,
    #         409: DocumentStatusSchema,
    #         500: DocumentStatusSchema,
    #     },
    # )
    # def create(
    #     self, payload: DocumentsQuerySchema
    # ) -> Dict[str, DocumentStatusSchema] | HttpResponse:
    #
    #     output_status: Dict[str, DocumentStatusSchema] = {}
    #     recipient_ids: Set[str] = set(payload.recipient_id_list)
    #     template: Template = self.get_template(payload)
    #     existing_documents = self.get_documents(payload)
    #     documents_to_send = []
    #     messages = defaultdict(list)
    #     send_future_map: Dict[Future, Document] = {}
    #
    #     with ThreadPoolExecutor() as send_executor:
    #
    #         # Look for existing documents of the given type, tax_year and recipient
    #         # Call send_document on them.
    #         # Only documents that have not already been sent
    #         # (or queued for sending) will actually be sent
    #         for existing_document in existing_documents:
    #             # try_send, document_messages = self.prepare_send_document(
    #             existing_document.pk, True
    #             )
    #             # if try_send:
    #             #     documents_to_send.append(existing_document)
    #             # messages[existing_document.recipient_id].extend(document_messages)
    #
    #             print(
    #                 f"Found existing document {existing_document.pk} with "
    #                 f"status {existing_document.status} for recipient "
    #                 f"{existing_document.recipient_id}, queueing for send"
    #             )
    #             future = send_executor.submit(
    #                 self.prepare_send_document,
    #                 document_pk=existing_document.pk,
    #                 preexisting=True,
    #             )
    #             send_future_map[future] = existing_document
    #
    #         # Retain the recipients that do not already have a document
    #         # of the requested type and tax_year
    #         recipients_to_create_documents_for = recipient_ids.difference(
    #             set(existing_documents.values_list("recipient_id", flat=True))
    #         )
    #
    #         if len(recipients_to_create_documents_for) > 0:
    #             # Look up their data in eSkat
    #             eskat_client = EskatClient.from_settings()
    #             eskat_data_map: Dict[str, EskatTaxCard] = {}
    #             with ThreadPoolExecutor() as eskat_data_executor:
    #                 eskat_future_map: Dict[Future, str] = {}
    #                 for recipient_id in recipients_to_create_documents_for:
    #                     print(f"Queueing eskat query for {recipient_id}")
    #                     future = eskat_data_executor.submit(
    #                         self.get_eskat_data,
    #                         client=eskat_client,
    #                         tax_year=payload.tax_year,
    #                         recipient_id=recipient_id,
    #                     )
    #                     eskat_future_map[future] = recipient_id
    #
    #                 for future in as_completed(eskat_future_map):
    #                     recipient_id = eskat_future_map[future]
    #                     print(f"Got eskat response for {recipient_id}")
    #                     try:
    #                         eskat_data_map[recipient_id] = future.result()
    #                     except EskatMultipleObjectsReturned as e:
    #                         output_status[recipient_id] = DocumentStatusSchema(
    #                             status=DocumentStatus.FAILED, message=e.message
    #                         )
    #
    #             # Create documents with the data obtained from eSkat
    #             print("Creating document batch")
    #             batch: DocumentBatch = DocumentBatch.objects.create(template=template)
    #             batch.create_documents(
    #                 template=template,
    #                 contexts=eskat_data_map,
    #                 version=None,  # Latest template version
    #                 tax_year=payload.tax_year,
    #             )
    #             batch.status = DocumentBatchStatus.GENERATED
    #             batch.save(update_fields=("status",))
    #             print(f"Created {batch.document_set.count()} documents in batch")
    #
    #             # Call send_document on the newly created documents
    #             for new_document in batch.document_set.all():
    #                 print(f"Queueing document {new_document.pk} for sending")
    #                 future = send_executor.submit(
    #                     self.send_document, document=new_document, preexisting=False
    #                 )
    #                 send_future_map[future] = new_document
    #
    #         # Collect all document sendings and put the result in the output dict
    #         for future in as_completed(send_future_map):
    #             document: Document = send_future_map[future]
    #             print(Document.objects.filter(pk=document.pk).exists())
    #             status_schema: DocumentStatusSchema = future.result()
    #             print(f"Document {document.pk} sending complete")
    #             output_status[document.recipient_id] = status_schema
    #     return output_status
