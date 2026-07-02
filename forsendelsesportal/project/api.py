# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0

from ninja_extra import NinjaExtraAPI

from forsendelsesportal.api import DocumentAPI

api = NinjaExtraAPI(
    title="Forsendelsesportal",
    csrf=False,
)
api.register_controllers(DocumentAPI)
