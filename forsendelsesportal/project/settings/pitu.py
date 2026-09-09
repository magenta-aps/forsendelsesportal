import os

from project.util import strtobool

PITU = {
    "certificate": os.environ.get("PITU_CLIENT_CERT"),
    "private_key": os.environ.get("PITU_CLIENT_CERT_KEY"),
    "root_ca": os.environ.get("PITU_SERVER_CERT"),
    "client_header": os.environ.get("PITU_UXP_CLIENT"),
    "base_url": os.environ.get("PITU_URL"),
    "cpr_service": os.environ.get("PITU_CPR_SERVICE"),
    "cpr_path": os.environ.get("PITU_CPR_PATH", "{cpr}"),
    "cvr_service": os.environ.get("PITU_CVR_SERVICE"),
    "cvr_path": os.environ.get("PITU_CVR_PATH", "{cvr}"),
}


PITU_LOAD_DUMMY = strtobool(os.environ.get("PITU_LOAD_DUMMY", False))
