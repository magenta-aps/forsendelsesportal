import os

PITU = {
    "certificate": os.environ.get("PITU_CLIENT_CERT"),
    "private_key": os.environ.get("PITU_CLIENT_CERT_KEY"),
    "root_ca": os.environ.get("PITU_SERVER_CERT"),
    "client_header": os.environ.get("PITU_UXP_CLIENT"),
    "base_url": os.environ.get("PITU_URL"),
}
