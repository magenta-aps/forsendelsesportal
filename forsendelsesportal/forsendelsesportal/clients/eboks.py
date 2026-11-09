import os
import time
from base64 import b64encode
from functools import cached_property
from typing import Any, Dict, List
from urllib.parse import urljoin
from uuid import uuid4

import requests
from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from lxml.etree import Element, tostring
from requests import RequestException, Response, Session


class EboksMessageType:

    @property
    def title(self):
        raise NotImplementedError  # pragma: no cover

    @property
    def pdf_data(self):
        raise NotImplementedError  # pragma: no cover

    @property
    def recipient_id(self):
        raise NotImplementedError  # pragma: no cover


class MessageFailureException(Exception):
    def __init__(
        self,
        message_id: str,
        message: EboksMessageType,
        cause: Exception,
        text: str | None = None,
    ):
        if cause and not text:
            text = str(cause)
        super().__init__(text)
        self.message_id = message_id
        self.message = message
        self.cause = cause


class MessageCollisionException(MessageFailureException):
    def __init__(self, message_id: str, message: EboksMessageType, cause: Exception):
        super().__init__(
            message_id,
            message,
            cause,
            f"Message id {message_id} already exists on server",
        )


class EboksClient:
    def __init__(
        self,
        client_certificate: str,
        client_certificate_key: str,
        verify,
        client_id: str,
        system_id: str,
        base_url: str,
        timeout=60,
    ):
        if client_certificate is None or not os.path.isfile(client_certificate):
            raise FileNotFoundError(
                f"Configured client certificate '{client_certificate}' does not exist.'"
            )
        if client_certificate_key is None or not os.path.isfile(client_certificate_key):
            raise FileNotFoundError(
                f"Configured client certificate key "
                f"'{client_certificate_key}' does not exist.'"
            )
        self.client_id = client_id
        self.system_id = str(system_id)
        self.base_url = base_url
        self.timeout = timeout
        self.url_with_prefix = urljoin(self.base_url, "/int/rest/srv.svc/")
        self.verify = verify
        self.client_certificate = client_certificate
        self.client_certificate_key = client_certificate_key

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.session.close()

    @cached_property
    def session(self) -> Session:
        session = requests.session()
        session.cert = (self.client_certificate, self.client_certificate_key)
        if self.verify:
            session.verify = self.verify
        session.headers["content-type"] = "application/xml"
        return session

    @staticmethod
    def from_settings():
        eboks_settings = settings.EBOKS
        return EboksClient(
            client_certificate=eboks_settings["client_certificate"]["cert"],
            client_certificate_key=eboks_settings["client_certificate"]["key"],
            verify=eboks_settings["verify"],
            client_id=eboks_settings["client_id"],
            system_id=eboks_settings["system_id"],
            base_url=eboks_settings["base_url"],
        )

    def request(
        self,
        url: str,
        method: str = "GET",
        params=None,
        data: bytes | None = None,
        timeout: int = 60,
    ) -> Response:
        response: Response = self.session.request(
            method, url, params, data, timeout=timeout
        )
        response.raise_for_status()
        return response

    def get_client_info(self) -> Dict[str, Any]:
        url = urljoin(self.base_url, f"/rest/client/{self.client_id}/")
        return self.request(url=url).json()

    def get_recipient_status(self, message_ids) -> List[Dict[str, Any]]:
        url = urljoin(self.base_url, f"/rest/messages/{self.client_id}/")
        return self.request(url=url, params={"message_id": message_ids}).json()

    def generate_message_id(self):
        return f"{self.system_id.zfill(6)}{self.client_id}{uuid4().hex}"

    def send_message(self, message: EboksMessageType, retries: int = 0, **kwargs):
        message_id: str = self.generate_message_id()
        url: str = urljoin(
            self.url_with_prefix,
            f"3/dispatchsystem/{self.system_id}/dispatches/{message_id}",
        )
        content_type: int = settings.EBOKS["content_type"]  # type: ignore[misc]
        xml: bytes = EboksClient.generate_xml(
            message.recipient_id,
            message.title,
            content_type,
            message.pdf_data,
        )
        try:
            return message_id, self.request(url=url, method="PUT", data=xml, **kwargs)
        except RequestException as e:
            if e.response is not None:
                if e.response.status_code == 419:
                    raise MessageCollisionException(message_id, message, e)
                if e.response.status_code == 400:
                    raise MessageFailureException(message_id, message, e)
                if e.response.status_code == 403:
                    raise MessageFailureException(message_id, message, e)
            if retries > 0:
                time.sleep(10)
                return self.send_message(message, retries - 1)
            else:
                raise MessageFailureException(message_id, message, e)

    @staticmethod
    def generate_xml(
        cpr_cvr: str, message_title: str, content_type_id: int, pdf_data: bytes
    ) -> bytes:
        if not cpr_cvr.isdigit():
            raise ValueError("cpr/cvr must be all digits")
        root = Element("Dispatch", xmlns="urn:eboks:en:3.0.0")
        recipient = Element("DispatchRecipient")
        recipient_id = Element("Id")
        recipient_id.text = cpr_cvr
        recipient.append(recipient_id)
        recipient_type = Element("Type")
        if len(cpr_cvr) == 10:
            recipient_type.text = "P"
        elif len(cpr_cvr) == 8:
            recipient_type.text = "V"
        else:
            raise ValueError(
                f"Unknown recipient type for: {cpr_cvr}, should be 8 or 10 digits."
            )
        recipient.append(recipient_type)
        nationality = Element("Nationality")
        nationality.text = "DK"
        recipient.append(nationality)
        root.append(recipient)

        content_type = Element("ContentTypeId")
        content_type.text = str(content_type_id)
        root.append(content_type)

        title = Element("Title")
        title.text = message_title
        root.append(title)

        content = Element("Content")
        data = Element("Data")
        data.text = b64encode(pdf_data).decode("utf-8")
        content.append(data)
        file_extension = Element("FileExtension")
        file_extension.text = "pdf"
        content.append(file_extension)
        root.append(content)
        return tostring(root, xml_declaration=True, encoding="UTF-8")

    @staticmethod
    def email(message: EboksMessageType):  # pragma: no cover
        # For local development, so we can send messages to a mailhog container
        msg = EmailMultiAlternatives(
            message.title,
            "See attachment",
            from_email="noreply@nassiussivik.gl",
            to=(f"{message.recipient_id}@nassiussivik.gl",),
        )
        msg.attach(
            f"{message.recipient_id}.pdf",
            message.pdf_data,
            "application/pdf",
        )
        msg.send()
