from django.contrib.auth.base_user import BaseUserManager
from django.contrib.auth.models import AbstractUser, Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.db.models import Q, QuerySet
from django.db.models.fields import BooleanField, CharField
from simple_history.models import HistoricalRecords


class UserQuerySet(QuerySet):

    def filter_permission(self, model, action) -> "UserQuerySet":
        content_type = ContentType.objects.get_for_model(
            model, for_concrete_model=False
        )
        permission_needed = Permission.objects.get(
            codename=f"{action}_{content_type.model}",
            content_type=content_type,
        )
        return self.filter(
            Q(groups__in=Group.objects.filter(permissions=permission_needed))
            | Q(user_permissions=permission_needed)
            | Q(is_superuser=True)
        )


UserManager = BaseUserManager.from_queryset(
    queryset_class=UserQuerySet, class_name="UserManager"
)


class User(AbstractUser):

    objects = UserManager()  # type: ignore[misc,assignment]

    history = HistoricalRecords()
    api_key_hash = CharField(
        null=True,
        blank=True,
        max_length=100,
    )
    needs_totp = BooleanField(default=True)
    uxp_client = CharField(
        null=True,
        blank=True,
        max_length=100,
        unique=True,
    )
