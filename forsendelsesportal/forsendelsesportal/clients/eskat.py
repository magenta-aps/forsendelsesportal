import json
import logging
from pathlib import Path
from threading import current_thread
from typing import Any, Dict, Iterable, List, Type

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from requests import Response, Session
from requests_ntlm import HttpNtlmAuth

from forsendelsesportal.data import (
    DataClient,
    EskatPerson,
    EskatReportF1,
    EskatReportF4,
    EskatResponse,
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

    def fetch(self, id: str, **kwargs) -> Iterable[EskatResponse]:
        # TODO: fetch something other than taxcard
        return self.get_taxcard(kwargs["year"], id)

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
        "f4": EskatReportF4,
        "f1": EskatReportF1,
        "person": EskatPerson,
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
                    data_class: Type[EskatResponse] | None = (
                        EskatClient.data_class_map.get(file.stem)
                    )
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

    def get_many(self, paths: Iterable[str]) -> Iterable[Dict[str, Any]]:
        # Sekventiel implementation. Henter langsommere, så modtageren kan følge med
        for path in paths:
            yield self.get(path)
        self.sessions = {}

    def get_chunked(self, path: str, chunk_size: int = 20) -> Iterable[Dict[str, Any]]:
        chunk: int = 1
        first_response = self.get(path + f"?chunk={chunk}&chunkSize={chunk_size}")
        total_chunks = first_response["totalChunks"]
        logger.info(f"total eskat chunks: {total_chunks} of size {chunk_size}")
        yield first_response
        if total_chunks > 1:
            remaining_paths = [
                path + f"?chunk={chunk}&chunkSize={chunk_size}"
                for chunk in range(2, total_chunks + 1)
            ]
            for response in self.get_many(remaining_paths):
                yield response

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

    def get_taxcard(
        self,
        year: int,
        cpr: str | None = None,
        chunk_size: int = 20,
    ) -> Iterable[EskatResponse]:
        if self.load_dummy:
            yield from self.load_dummy_data(cpr)
        else:
            if cpr is None:
                responses = self.get_chunked(
                    f"/api/taxcard/get/chunks/all/{year}", chunk_size
                )
            else:
                responses = [self.get(f"/api/taxcard/get/{cpr}/{year}")]
            for item in self.unpack(responses):
                yield EskatReportF4.from_dict(item)

    def get_tax_scopes(self) -> List[str]:
        return self.get("/api/taxinformation/get/taxscopes")["data"]
