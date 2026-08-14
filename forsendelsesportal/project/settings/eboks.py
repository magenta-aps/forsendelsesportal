import os

EBOKS = {
    "client_certificate": {
        "cert": os.environ.get("EBOKS_CERTIFICATE_FILE"),
        "key": os.environ.get("EBOKS_CERTIFICATE_KEY"),
    },
    "verify": os.environ.get("EBOKS_VERIFY"),
    "client_id": os.environ.get("EBOKS_CLIENT_ID"),
    "system_id": os.environ.get("EBOKS_SYSTEM_ID"),
    "host": os.environ.get("EBOKS_HOST"),
    "content_type": int(os.environ.get("EBOKS_CONTENT_TYPE") or 0),
}
