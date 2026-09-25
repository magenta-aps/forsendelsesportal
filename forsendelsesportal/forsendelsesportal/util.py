from typing import Any, Dict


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
