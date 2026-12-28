# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0
import os

import django.conf.locale

LANGUAGE_CODE = "da"
LANGUAGES = [
    ("kl", "Kalaallisut"),
    ("da", "Dansk"),
]

django.conf.locale.LANG_INFO["kl"] = {
    "code": "kl",
    "name": "Kalaallisut",
    "name_local": "Kalaallisut",
    "bidi": False,
}

TIME_ZONE = os.environ["TZ"]

USE_I18N = True
USE_L10N = True
USE_TZ = True
THOUSAND_SEPARATOR = "."
DECIMAL_SEPARATOR = ","
