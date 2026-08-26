from django.contrib.auth.models import AbstractUser
from django.db.models.fields import BooleanField, CharField
from simple_history.models import HistoricalRecords


class User(AbstractUser):
    history = HistoricalRecords()
    api_key_hash = CharField(
        null=True,
        blank=True,
        max_length=100,
    )
    needs_totp = BooleanField(default=True)
