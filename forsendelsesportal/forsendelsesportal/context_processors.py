# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0

from forsendelsesportal.models import DocumentBatchStatus, DocumentStatus, DocumentType


def enum_context(request):
    return {
        "DocumentType": DocumentType,
        "DocumentStatus": DocumentStatus,
        "DocumentBatchStatus": DocumentBatchStatus,
    }
