import os

from project.util import strtobool

PITU = {
    # settings for outgoing requests
    "certificate": os.environ.get("PITU_CLIENT_CERT"),
    "private_key": os.environ.get("PITU_CLIENT_CERT_KEY"),
    "root_ca": os.environ.get("PITU_SERVER_CERT"),
    "client_header": os.environ.get("PITU_UXP_CLIENT"),
    "base_url": os.environ.get("PITU_URL"),
    "cpr_service": os.environ.get("PITU_CPR_SERVICE"),
    "cpr_path": os.environ.get("PITU_CPR_PATH", "{cpr}"),
    "cvr_service": os.environ.get("PITU_CVR_SERVICE"),
    "cvr_path": os.environ.get("PITU_CVR_PATH", "{cvr}"),
    "load_dummy": strtobool(os.environ.get("PITU_LOAD_DUMMY", False)),
    "healthcheck_cvr": os.environ.get("PITU_HEALTH_CHECK_CVR", "12345678"),
    # settings for incoming requests
    "accepted_client_ips": os.environ.get("PITU_ACCEPTED_CLIENT_IPS", "").split(","),
    "accepted_client_cert": os.environ.get("PITU_ACCEPTED_CLIENT_CERT", ""),
}
