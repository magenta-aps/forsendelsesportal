from typing import Any, Dict

from django.http import HttpResponse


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
