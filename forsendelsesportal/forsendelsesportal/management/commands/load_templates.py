# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0
import os
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.db.models import Max
from django.utils import timezone

from forsendelsesportal.models import DocumentType, Template, file_checksum


class Command(BaseCommand):

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.verbosity = 1

    def print(self, message):  # pragma: no cover
        if self.verbosity >= 1:
            self.stdout.write(message)

    def handle(self, *args, **options):
        self.verbosity = options["verbosity"]
        if settings.FIXTURES_FOLDER is not None:
            fixtures_folder = Path(settings.FIXTURES_FOLDER)
            templates_folder = fixtures_folder / "templates"
            if templates_folder.is_dir():
                for typ in DocumentType:
                    type_folder = templates_folder / typ.name
                    if type_folder.is_dir():
                        for file_name in type_folder.iterdir():
                            self.handle_file(file_name, typ)

    def handle_file(self, file_path: Path, typ: DocumentType):
        if file_path.name.endswith(".odt"):
            file_name = file_path.name
            template_name = file_name.rsplit(".")[0]
            file_data = ContentFile(content=file_path.read_bytes(), name=file_name)
            modification_time = datetime.fromtimestamp(
                os.path.getmtime(file_path), tz=timezone.get_current_timezone()
            )
            try:
                template = Template.objects.get(name=template_name, type=typ)
                newest_version_date = template.history.aggregate(
                    max_date=Max("history_date")
                )["max_date"]
                if modification_time < newest_version_date:
                    self.print(
                        f"Skipping {typ.name}/{file_name} (existing file is newer)"
                    )
                elif file_checksum(file_data) == template.file_checksum:
                    self.print(f"Skipping {typ.name}/{file_name} (same checksum)")
                else:
                    template.template_file = file_data
                    # template.modification_time = modification_time
                    template.save(update_fields=("template_file",))
                    self.print(f"Updated {typ.name}/{file_name}")
            except Template.DoesNotExist:
                Template.objects.create(
                    name=template_name,
                    type=typ,
                    template_file=file_data,
                    # modification_time=modification_time,
                )
                self.print(f"Created {typ.name}/{file_name}")
