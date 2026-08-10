import json
from pathlib import Path
from typing import Dict, List, Type

from django.conf import settings

from forsendelsesportal.data import (
    EskatPerson,
    EskatReportF1,
    EskatReportF4,
    EskatResponse,
)


class EskatClient:

    data_class_map: Dict[str, Type[EskatResponse]] = {
        "f4": EskatReportF4,
        "f1": EskatReportF1,
        "person": EskatPerson,
    }

    @staticmethod
    def get_data_folder() -> Path:
        return Path(settings.FIXTURES_FOLDER) / "eskat"  # type: ignore[misc]

    @staticmethod
    def get_dummy_cprs() -> List[str]:
        data_folder = EskatClient.get_data_folder()
        return [subfolder.name for subfolder in data_folder.iterdir()]

    @staticmethod
    def load_dummy_data(cpr: str | None = None) -> List[EskatResponse]:
        data_folder = EskatClient.get_data_folder()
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
