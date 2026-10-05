# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0
import json
from pathlib import Path
from typing import List, Type, cast

from django.conf import settings
from requests.exceptions import HTTPError

from forsendelsesportal.clients.pitu import PituClient
from forsendelsesportal.data import DafoCompany, DafoPerson, DafoResponse
from forsendelsesportal.exceptions import NotFoundException
from forsendelsesportal.validation import validate_recipient_id


class DafoClient(PituClient):

    def get_person(self, cpr: str | int) -> DafoPerson:
        cpr_str: str = str(cpr).zfill(10)
        if self.load_dummy:
            try:
                return cast(
                    DafoPerson,
                    next(
                        filter(
                            lambda x: type(x) is DafoPerson,
                            self.load_dummy_data(cpr_str),
                        )
                    ),
                )
            except StopIteration:
                raise NotFoundException(cpr_str, "Datafordeler")
        try:
            response_dict = self.get(
                service=self.options["cpr_service"],
                path=self.options["cpr_path"].format(cpr=cpr_str),
            )
            if type(response_dict) is not dict:
                raise ValueError("Returned value from Dafo is not a dict")
            return DafoPerson.from_dict(response_dict)
        except HTTPError as e:
            if e.response.status_code == 404:
                raise NotFoundException(cpr_str, "Datafordeler")
            raise  # TODO: Catch other status codes?

    def get_company(self, cvr: int | str) -> DafoCompany:
        cvr_str: str = str(cvr).zfill(8)
        if self.load_dummy:
            try:
                return cast(
                    DafoCompany,
                    next(
                        filter(
                            lambda x: type(x) is DafoCompany,
                            self.load_dummy_data(cvr_str),
                        )
                    ),
                )
            except StopIteration:
                raise NotFoundException(cvr_str, "Datafordeler")
        try:
            response_dict = self.get(
                service=self.options["cvr_service"],
                path=self.options["cvr_path"].format(cvr=cvr_str),
            )
            if type(response_dict) is not dict:
                raise ValueError("Returned value from Dafo is not a dict")
            return DafoCompany.from_dict(response_dict)
        except HTTPError as e:
            if e.response is not None and e.response.status_code == 404:
                raise NotFoundException(cvr_str, "Datafordeler")
            raise

    @staticmethod
    def get_dummy_data_folder() -> Path:  # pragma: no cover
        return Path(settings.FIXTURES_FOLDER) / "dafo"  # type: ignore[misc]

    @staticmethod
    def load_dummy_data(
        cpr_cvr: str | None = None,
    ) -> List[DafoResponse]:  # pragma: no cover
        data_folder = DafoClient.get_dummy_data_folder()
        responses: List[DafoResponse] = []
        for data_file in data_folder.iterdir():
            stem = data_file.stem
            if (
                data_file.is_file()
                and len(stem) in (8, 10)
                and (cpr_cvr is None or stem == cpr_cvr)
            ):
                data_class: Type[DafoResponse] = (
                    DafoPerson if len(stem) == 10 else DafoCompany
                )
                with data_file.open("rb") as fp:
                    item = json.load(fp)
                    response = data_class.from_dict(item)
                    if response is not None:
                        responses.append(response)
        return responses

    def fetch(self, id: str, **kwargs) -> DafoResponse:
        validate_recipient_id(id)
        length = len(id)
        if length == 8:
            return self.get_company(id)
        elif length == 10:
            return self.get_person(id)
        else:
            raise ValueError("id must be 8 or 10 digits")  # pragma: no cover
