# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0

from requests.exceptions import HTTPError

from forsendelsesportal.clients.pitu import PituClient
from forsendelsesportal.data import DafoCompany, DafoPerson
from forsendelsesportal.exceptions import NotFoundException


class DafoClient(PituClient):

    def get_person(self, cpr: str | int) -> DafoPerson:
        cpr_str: str = str(cpr).zfill(10)
        try:
            response_dict = self.get(
                service="PITU/GOV/DIA/magenta_services/DAFO-PRISME/1",
                path=f"/personLookup/1/cpr/{cpr_str}",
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
        try:
            response_dict = self.get(
                service="PITU/GOV/DIA/magenta_services/DAFO-PRISME/1",
                path=f"/cvr/1/{cvr_str}",
            )
            if type(response_dict) is not dict:
                raise ValueError("Returned value from Dafo is not a dict")
            return DafoCompany.from_dict(response_dict)
        except HTTPError as e:
            if e.response.status_code == 404:
                raise NotFoundException(cvr_str, "Datafordeler")
            raise
