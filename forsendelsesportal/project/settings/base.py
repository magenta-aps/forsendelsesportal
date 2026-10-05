# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0
import json
import logging
import os
import sys
from pathlib import Path
from typing import List

from project.util import strtobool

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent
VERSION = os.environ["COMMIT_TAG"]


# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = os.environ["DJANGO_SECRET_KEY"]

ENVIRONMENT = os.environ.get("ENVIRONMENT", "development")
DEBUG = strtobool(os.environ.get("DJANGO_DEBUG", "False"))
TESTING = len(sys.argv) > 1 and sys.argv[1] == "test"

HOST_DOMAIN = os.environ["HOST_DOMAIN"]
ALLOWED_HOSTS: List[str] = json.loads(os.environ.get("ALLOWED_HOSTS", "[]"))
CSRF_TRUSTED_ORIGINS = json.loads(os.environ.get("CSRF_TRUSTED_ORIGINS", "[]")) or [
    HOST_DOMAIN
]
if DEBUG:
    import socket

    hostname, _, ips = socket.gethostbyname_ex(socket.gethostname())
    INTERNAL_IPS = [ip[: ip.rfind(".")] + ".1" for ip in ips] + [
        "127.0.0.1",
        "10.0.2.2",
    ]

AUTH_USER_MODEL = "login.User"

MEDIA_ROOT = "/storage"

# QuarterlyReport payments less than the following (in DKK) will not be charged.
LOWER_PAYMENT_LIMIT = os.environ.get("LOWER_PAYMENT_LIMIT", 600)

ROOT_URLCONF = "project.urls"

WSGI_APPLICATION = "forsendelsesportal.wsgi.application"
ASGI_APPLICATION = "forsendelsesportal.asgi.application"

CRISPY_TEMPLATE_PACK = "uni_form"

CONTACT_EMAIL = os.environ.get("CONTACT_EMAIL", "")

# Password validation
# https://docs.djangoproject.com/en/5.2/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": (
            "django.contrib.auth.password_validation."
            "UserAttributeSimilarityValidator"
        ),
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]


class XMLFilter(logging.Filter):
    def filter(self, record):
        message = record.getMessage()
        if "Resource 'XMLSchema.xsd' is already loaded" in message:
            return False
        return True


FIXTURES_FOLDER = os.environ.get("FIXTURES_FOLDER")
SIMPLE_HISTORY_FILEFIELD_TO_CHARFIELD = True

X_FRAME_OPTIONS = f"ALLOW-FROM {HOST_DOMAIN}"
