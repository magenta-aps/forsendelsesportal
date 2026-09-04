# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0
import logging
from urllib.parse import parse_qs, urlencode

from django.conf import settings
from django.contrib.auth import login as auth_login
from django.contrib.auth.hashers import check_password
from django.contrib.auth.mixins import LoginRequiredMixin as DjangoLoginRequiredMixin
from django.contrib.auth.models import AnonymousUser
from django.template.response import TemplateResponse
from django_otp.plugins.otp_totp.models import TOTPDevice
from login.models import User
from login.util import get_request_ip
from project.util import omit

logger = logging.getLogger(__name__)


class LoginRequiredMixin(DjangoLoginRequiredMixin):

    API_KEY = "api_key"

    @property
    def two_factor_setup_required(self):
        return TemplateResponse(
            request=self.request,
            status=403,
            template="two_factor/core/otp_required.html",
        )

    def get_context_data(self, **kwargs):
        user = self.request.user
        return super().get_context_data(
            **{
                **kwargs,
                "user_twofactor_enabled": user.is_authenticated
                and TOTPDevice.objects.filter(user=user).exists(),
            }
        )

    def dispatch(self, request, *args, **kwargs):

        api_key: str | None = request.GET.get(LoginRequiredMixin.API_KEY)
        if api_key is not None:
            for user in User.objects.filter(api_key_hash__isnull=False):
                if check_password(api_key, user.api_key_hash):
                    auth_login(request, user)
                    break

            # Eat api_key, so it doesn't propagate to e.g. ?next=
            query_string = request.META["QUERY_STRING"]
            query_dict = omit(parse_qs(query_string), LoginRequiredMixin.API_KEY)
            encoded = urlencode(query_dict, safe="/", doseq=True)
            request.META["QUERY_STRING"] = encoded
            if request.user.is_authenticated:
                logger.info(
                    f"User '{request.user.username}' logged in with api "
                    f"key from {get_request_ip(request)}"
                )
            else:
                logger.info(
                    f"User failed to log in with api key from {get_request_ip(request)}"
                )

        self.user: User = request.user
        if (
            not isinstance(self.user, AnonymousUser)
            and not settings.BYPASS_2FA
            and settings.REQUIRE_2FA
            and getattr(self.user, "needs_totp", True)
            and not self.user.is_verified()
        ):
            logger.info(
                f"User '{self.user.username}' is logged in, but needs 2FA auth"
                f" from {get_request_ip(request)}"
            )
            return self.two_factor_setup_required
        else:
            return super().dispatch(request, *args, **kwargs)
