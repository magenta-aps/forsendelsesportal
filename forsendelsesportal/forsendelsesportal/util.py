from typing import Any, Dict


def omit(item: Dict[str, Any], *keys: str) -> Dict[str, Any]:
    return {key: value for key, value in item.items() if key not in keys}


def opt_int(item: str | None):
    return None if item is None else int(item)
