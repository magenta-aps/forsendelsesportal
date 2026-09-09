import os

EBOKS = {
    "client_certificate": {
        "cert": os.environ.get("EBOKS_CERTIFICATE_FILE"),
        "key": os.environ.get("EBOKS_CERTIFICATE_KEY"),
    },
    "verify": os.environ.get("EBOKS_VERIFY"),
    "client_id": os.environ.get("EBOKS_CLIENT_ID"),
    "system_id": os.environ.get("EBOKS_SYSTEM_ID"),
    "base_url": os.environ.get("EBOKS_BASE_URL"),
    "content_type": int(os.environ.get("EBOKS_CONTENT_TYPE") or 0),
    "email_instead": os.environ.get("EBOKS_EMAIL_INSTEAD"),  # For development env
}


EMAIL_HOST = os.environ.get("EMAIL_HOST", None)
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", 25))
