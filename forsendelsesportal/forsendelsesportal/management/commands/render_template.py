# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0
import os
from os import makedirs

from django.conf import settings
from django.core.management.base import BaseCommand

from forsendelsesportal.models import Template
from forsendelsesportal.odt import ODTUtil


class Command(BaseCommand):

    def handle(self, *args, **options):
        # Just for local testing and experimentation.
        # This file is omitted in .coveragerc
        template = Template.objects.get(name="template1")
        odt_output_dir, odt_file_map = ODTUtil.render_template(
            template.full_path(), {"Lars": {"name": "Lars"}, "Peter": {"name": "Peter"}}
        )
        pdf_output_dir, pdf_file_map = ODTUtil.to_pdf(odt_file_map)

        real_output_dir = os.path.join(settings.MEDIA_ROOT, "rendered_templates")
        makedirs(real_output_dir, exist_ok=True)
        for file in os.listdir(pdf_output_dir.name):
            os.rename(
                os.path.join(pdf_output_dir.name, file),
                os.path.join(real_output_dir, file),
            )
