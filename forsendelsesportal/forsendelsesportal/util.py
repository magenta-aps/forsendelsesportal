import json
import logging
import os
from datetime import date, datetime
from typing import Any, Callable, Dict, List, Set

from django.http import HttpResponse
from watchdog.events import FileClosedEvent, FileSystemEventHandler


def omit(item: Dict[str, Any], *keys: str) -> Dict[str, Any]:
    return {key: value for key, value in item.items() if key not in keys}


def opt_int(item: str | None):
    return None if item is None else int(item)


def dict_merge(*dicts: dict):
    data = {}
    for d in dicts:
        for key, value in d.items():
            if key not in data or value not in ("", None):
                # Add key/value only if we are not overwriting with "" or None
                data[key] = value
    return data


class ResponseThen(HttpResponse):
    # Wraps a response and runs a callback after the response was sent to the client
    def __init__(self, wrapped_response, run_after):
        self.wrapped_response = wrapped_response
        self.run_after = run_after
        super().__init__(
            wrapped_response.content,
            status=wrapped_response.status_code,
            reason=wrapped_response.reason_phrase,
            charset=wrapped_response.charset,
            headers=wrapped_response.headers,
        )

    def close(self):
        super().close()
        self.run_after()


class RunningFileCounter(FileSystemEventHandler):

    logger = logging.getLogger("RunningFileCounter")

    def __init__(self, suffixes: List[str], min_size: int, callback: Callable):
        self.suffixes = suffixes
        self.min_size = min_size
        self.callback = callback
        self.seen_paths: Set[str] = set()

    def on_closed(self, event: FileClosedEvent):
        src_path = str(event.src_path)
        if any([src_path.endswith(suffix) for suffix in self.suffixes]):
            size = os.path.getsize(event.src_path)
            if size >= self.min_size:
                if src_path not in self.seen_paths:
                    self.seen_paths.add(src_path)
                self.callback(src_path, len(self.seen_paths))
            else:
                self.logger.info(
                    f"File {src_path} too small ({size} < {self.min_size}). "
                    f"Not triggering callback"
                )


class TaggedJSONEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, datetime):
            return {"$type": "datetime", "value": obj.isoformat()}
        if isinstance(obj, date):
            return {"$type": "date", "value": obj.isoformat()}
        return super().default(obj)


class TaggedJSONDecoder(json.JSONDecoder):
    def __init__(self, *args, **kwargs):
        super().__init__(object_hook=self._hook, *args, **kwargs)

    @staticmethod
    def _hook(tagged_dict):
        tag = tagged_dict.get("$type")
        if tag == "datetime":
            return datetime.fromisoformat(tagged_dict["value"])
        if tag == "date":
            return date.fromisoformat(tagged_dict["value"])
        return tagged_dict
