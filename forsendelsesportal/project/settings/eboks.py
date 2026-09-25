import os

from project.util import strtobool

EBOKS = {
    "client_certificate": {
        "cert": os.environ.get("EBOKS_CLIENT_CERT"),
        "key": os.environ.get("EBOKS_CLIENT_KEY"),
    },
    "verify": os.environ.get("EBOKS_HOST_VERIFY"),
    "client_id": os.environ.get("EBOKS_CLIENT_ID"),
    "system_id": os.environ.get("EBOKS_SYSTEM_ID"),
    "base_url": os.environ.get("EBOKS_BASE_URL"),
    "content_type": int(os.environ.get("EBOKS_CONTENT_TYPE_ID") or 0),
    "email_instead": strtobool(
        os.environ.get("EBOKS_EMAIL_INSTEAD", False)
    ),  # For development env
}


EMAIL_HOST = os.environ.get("EMAIL_HOST", None)
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", 25))
