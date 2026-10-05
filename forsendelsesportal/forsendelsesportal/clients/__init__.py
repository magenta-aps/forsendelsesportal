from concurrent.futures import ThreadPoolExecutor, as_completed

from forsendelsesportal.clients.dafo import DafoClient
from forsendelsesportal.clients.eskat import EskatClient


def fetch_multiple(recipient_id: str, tax_year: int, eskat_type: str):
    # TODO: args to determine which data to fetch (DafoPerson, EskatTaxCard etc)
    data = {"tax_year": tax_year}
    futures = []
    with (
        DafoClient.from_settings() as dafo_client,
        EskatClient.from_settings() as eskat_client,
        ThreadPoolExecutor(max_workers=2) as executor,
    ):
        futures.append(executor.submit(dafo_client.fetch, id=recipient_id))
        futures.append(
            executor.submit(
                eskat_client.fetch, id=recipient_id, year=tax_year, type=eskat_type
            )
        )
        for future in as_completed(futures):
            responses = future.result()
            if type(responses) is list:
                print(f"List: {[r.to_dict() for r in responses]}")
                for response in responses:
                    data.update(response.to_dict())
            else:
                data.update(responses.to_dict())
    return data
