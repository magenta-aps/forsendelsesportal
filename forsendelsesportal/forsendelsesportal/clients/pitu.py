# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0
from typing import Any, Dict

from django.conf import settings
from requests import Session
from requests.adapters import HTTPAdapter
from urllib3 import Retry


class PituClient:
    combined_service_page_size = 400

    def __init__(
        self,
        client_header=None,
        certificate=None,
        private_key=None,
        base_url=None,
        root_ca=True,
        timeout=60,
    ):
        self.client_header = client_header
        self.cert = (certificate, private_key)
        self.root_ca = root_ca
        self.base_url = base_url
        self.timeout = timeout
        self.session = Session()
        self.session.cert = self.cert
        self.session.verify = self.root_ca
        self.session.headers.update({"Uxp-Client": client_header})
        self.session.mount(
            "https://",
            HTTPAdapter(
                max_retries=Retry(
                    total=5,
                    backoff_factor=0.1,
                    status_forcelist=[502, 503, 504],
                    allowed_methods={"POST", "GET"},
                )
            ),
        )

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def close(self):
        self.session.close()

    @classmethod
    def from_settings(cls):
        return cls(**settings.PITU)

    def get(
        self, service: str, path: str, params: Dict[str, str | int] | None = None
    ) -> Any:
        if params is None:  # pragma: no branch
            params = {}
        r = self.session.get(
            self.base_url + path,
            params=params,
            timeout=self.timeout,
            headers={"Uxp-Service": service},
        )
        r.raise_for_status()
        return r.json()
