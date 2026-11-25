import json
import logging
from pathlib import Path
from threading import current_thread
from typing import Any, Dict, Iterable, List, Type, cast

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from requests import HTTPError, Response, Session
from requests_ntlm import HttpNtlmAuth

from forsendelsesportal.data import (
    DataClient,
    EskatAdvanceTaxRegistration,
    EskatAdvanceTaxRegistrationCvrItem,
    EskatResponse,
    EskatTaxCard,
)
from forsendelsesportal.exceptions import (
    EskatMultipleObjectsReturned,
    FetchFailedException,
    NotFoundException,
)

logger = logging.getLogger(__name__)


class EskatClient(DataClient):
    def __init__(
        self,
        base_url: str,
        username: str,
        password: str,
        verify: bool | str = True,
        load_dummy: bool = False,
    ):
        self.base_url = base_url
        self.username = username
        self.password = password
        self.verify = verify
        self.load_dummy = load_dummy
        self.sessions: Dict[str, Session] = {}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def close(self):
        for session in self.sessions.values():
            session.close()

    def fetch(self, id: str, **kwargs) -> EskatResponse:
        from forsendelsesportal.models import DocumentType

        type: DocumentType = kwargs["type"]
        year: int = kwargs["year"]
        if type in (
            DocumentType.TAX_CARD,
            DocumentType.SECONDARY_TAX_CARD,
            DocumentType.INFORMATION_LETTER,
            DocumentType.LANDING_TAX_CARD,
            DocumentType.FINAL_SETTLEMENT,  # TODO: skift til en anden get-metode
        ):
            return self.get_taxcard(year, id)
        if type == DocumentType.ADVANCE_TAX_REGISTRATION:
            return self.get_advance_tax_registration(year, id)
        raise ValueError(
            f"type must be {DocumentType.TAX_CARD}, "
            f"{DocumentType.SECONDARY_TAX_CARD}, "
            f"{DocumentType.INFORMATION_LETTER}, "
            f"{DocumentType.LANDING_TAX_CARD} or "
            f"{DocumentType.ADVANCE_TAX_REGISTRATION}"
        )  # pragma: no cover

    @staticmethod
    def from_settings() -> "EskatClient":
        if (
            not settings.ESKAT_BASE_URL  # type: ignore[misc]
            and not settings.ESKAT_LOAD_DUMMY  # type: ignore[misc]
        ):
            raise ImproperlyConfigured(
                "ESKAT_BASE_URL is not set - cannot initialize eskat client"
            )

        return EskatClient(
            settings.ESKAT_BASE_URL,  # type: ignore[misc]
            settings.ESKAT_USERNAME,  # type: ignore[misc]
            settings.ESKAT_PASSWORD,  # type: ignore[misc]
            settings.ESKAT_VERIFY,  # type: ignore[misc]
            settings.ESKAT_LOAD_DUMMY,  # type: ignore[misc]
        )

    data_class_map: Dict[str, Type[EskatResponse]] = {
        "taxcard": EskatTaxCard,
        "taxadvance": EskatAdvanceTaxRegistration,
        "taxadvancecvr": EskatAdvanceTaxRegistrationCvrItem,
    }

    @staticmethod
    def get_dummy_data_folder() -> Path:
        return Path(settings.FIXTURES_FOLDER) / "eskat"  # type: ignore[misc]

    @staticmethod
    def get_dummy_cprs() -> List[str]:
        data_folder = EskatClient.get_dummy_data_folder()
        return [subfolder.name for subfolder in data_folder.iterdir()]

    @staticmethod
    def load_dummy_data(cpr: str | None = None) -> List[EskatResponse]:
        data_folder = EskatClient.get_dummy_data_folder()
        responses: List[EskatResponse] = []
        for subfolder in data_folder.iterdir():
            if subfolder.is_dir() and (cpr is None or subfolder.name == cpr):
                for file in subfolder.iterdir():
                    data_class: Type[EskatResponse] | None = EskatClient.data_class_map[
                        file.stem
                    ]
                    if data_class:  # pragma: no branch
                        with file.open("rb") as fp:
                            response_envelope = json.load(fp)
                            for item in response_envelope["data"]:
                                report_obj = data_class.from_dict(item)
                                responses.append(report_obj)
        return responses

    def get_session(self):
        thread_name = current_thread().name
        if thread_name not in self.sessions:
            session = Session()
            session.auth = HttpNtlmAuth(self.username, self.password)
            session.verify = self.verify
            self.sessions[thread_name] = session
        return self.sessions[thread_name]

    def get(self, path: str) -> Dict[str, Any]:
        response: Response = self.get_session().get(self.base_url + path)
        response.raise_for_status()
        return response.json()

    def raise_from_http_error(self, cpr, tax_year, http_error):
        request = getattr(http_error, "request") or getattr(
            http_error.response, "request"
        )
        if http_error.response.status_code == 404:
            raise NotFoundException("eSkat", cpr, tax_year) from http_error
        raise FetchFailedException(
            f"Got HTTP error {http_error.response.status_code} "
            f"when trying to fetch from eSkat.\n"
            f"URL: {request.url}"
        ) from http_error

    @staticmethod
    def unpack(responses: Iterable[Dict[str, Any]]) -> Iterable[Dict[str, Any]]:
        for response in responses:
            if response is not None:
                data = response["data"]
                if data is not None:
                    if type(data) is list:
                        for item in data:
                            yield item
                    elif type(data) is dict:
                        yield data

    def get_taxcard(self, year: int, cpr: str) -> EskatTaxCard:
        if self.load_dummy:
            try:
                return cast(
                    EskatTaxCard,
                    next(
                        filter(
                            lambda x: type(x) is EskatTaxCard, self.load_dummy_data(cpr)
                        )
                    ),
                )
            except StopIteration:
                raise NotFoundException("eSkat", cpr)
        else:
            try:
                response = self.get(f"/api/taxcard/get/{cpr}/{year}")
            except HTTPError as e:
                self.raise_from_http_error(cpr, year, e)
            items: List[dict] = response["data"]
            if len(items) > 1:
                raise EskatMultipleObjectsReturned(
                    "Multiple TaxCards returned from eSkat for this "
                    "recipient and taxyear, needs one unambiguous."
                )
            elif len(items) == 1:
                return EskatTaxCard.from_dict(items[0])
            else:
                raise NotFoundException("eSkat", cpr)

    def get_tax_scopes(self) -> List[str]:
        return self.get("/api/taxinformation/get/taxscopes")["data"]

    def get_advance_tax_registration(
        self, year: int, cpr: str
    ) -> EskatAdvanceTaxRegistration:
        advance_tax_registration: EskatAdvanceTaxRegistration
        if self.load_dummy:
            try:
                advance_tax_registration = cast(
                    EskatAdvanceTaxRegistration,
                    next(
                        filter(
                            lambda x: type(x) is EskatAdvanceTaxRegistration,
                            self.load_dummy_data(cpr),
                        )
                    ),
                )
                advance_tax_registration._cvr_relations = [
                    cast(EskatAdvanceTaxRegistrationCvrItem, x)
                    for x in filter(
                        lambda x: type(x) is EskatAdvanceTaxRegistrationCvrItem,
                        self.load_dummy_data(cpr),
                    )
                ]
            except StopIteration:
                raise NotFoundException("eSkat", cpr)
        else:
            try:
                response = self.get(f"/api/taxadvance/get/{cpr}/{year}")
            except HTTPError as e:
                self.raise_from_http_error(cpr, year, e)
            items: List[dict] = response["data"]
            if len(items) > 1:
                raise EskatMultipleObjectsReturned(
                    "Multiple AdvanceTaxRegistrations returned from eSkat for this "
                    "recipient and taxyear, needs one unambiguous."
                )
            elif len(items) == 1:
                advance_tax_registration = EskatAdvanceTaxRegistration.from_dict(
                    items[0]
                )
                try:
                    response = self.get(f"/api/taxadvancecvr/getbycpr/{cpr}")
                except HTTPError as e:
                    self.raise_from_http_error(cpr, year, e)
                items = response["data"]
                advance_tax_registration._cvr_relations = [
                    EskatAdvanceTaxRegistrationCvrItem.from_dict(item) for item in items
                ]
            else:
                raise NotFoundException("eSkat", cpr)
        return advance_tax_registration
