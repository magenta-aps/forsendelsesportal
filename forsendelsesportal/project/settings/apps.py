# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0

from project.settings.base import TESTING

INSTALLED_APPS = [
    "daphne",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django_otp",
    "django_otp.plugins.otp_static",
    "django_otp.plugins.otp_totp",
    "django_extended_makemessages",
    "simple_history",
    "common",
    "login",
    "compressor",
    "csp_helpers",
    "two_factor",
    "django_bootstrap5",
    "django_tables2",
    "forsendelsesportal",
    "ninja",
    "ninja_extra",
    "django_rq",
]
if not TESTING:
    INSTALLED_APPS = [
        *INSTALLED_APPS,
        "debug_toolbar",
    ]
