from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from typing import TYPE_CHECKING, DefaultDict

from forsendelsesportal.clients.dafo import DafoClient
from forsendelsesportal.clients.eskat import EskatClient

if TYPE_CHECKING:
    from forsendelsesportal.models import DocumentType


def fetch_multiple(recipient_id: str, tax_year: int, eskat_type: "DocumentType"):
    data = {"tax_year": tax_year, "generated_date": date.today()}
    futures = {}
    with (
        DafoClient.from_settings() as dafo_client,
        EskatClient.from_settings() as eskat_client,
        ThreadPoolExecutor(max_workers=2) as executor,
    ):

        futures[executor.submit(dafo_client.fetch, id=recipient_id)] = "dafo"
        futures[
            executor.submit(
                eskat_client.fetch, id=recipient_id, year=tax_year, type=eskat_type
            )
        ] = "eskat"

        returned_data: DefaultDict[str, dict] = defaultdict(dict)
        for future in as_completed(futures):
            remote_type = futures[future]
            try:
                responses = future.result()
                if type(responses) is list:
                    for response in responses:  # pragma: no cover
                        returned_data[remote_type].update(response.to_dict())
                else:
                    returned_data[remote_type] = responses.to_dict()
            except Exception:
                if remote_type == "eskat":  # Accept error from dafo, not eskat
                    raise
        if "dafo" in returned_data:
            data.update(returned_data["dafo"])
        if "eskat" in returned_data:
            data.update(returned_data["eskat"])
    return data
