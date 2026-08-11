# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0
import os
from pathlib import Path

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
        pdf_output_dir_path = Path(pdf_output_dir.name)

        real_output_dir = Path(settings.MEDIA_ROOT) / "rendered_templates"
        real_output_dir.mkdir(parents=True, exist_ok=True)
        for file_path in pdf_output_dir_path.iterdir():
            os.rename(
                pdf_output_dir_path / file_path.name,
                real_output_dir / file_path.name,
            )
