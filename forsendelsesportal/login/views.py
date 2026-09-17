# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0
import logging

from django.conf import settings
from django.contrib.auth import REDIRECT_FIELD_NAME, logout
from django.http import HttpResponse
from django.shortcuts import redirect
from django.views import View
from django.views.generic import RedirectView
from django_otp.plugins.otp_totp.models import TOTPDevice
from login.forms import AuthenticationForm, AuthenticationTokenForm
from login.util import get_request_ip
from login.view_mixins import LoginRequiredMixin
from project.util import add_parameters_to_url
from two_factor.views import LoginView as TwoFactorLoginView
from two_factor.views import SetupView

logger = logging.getLogger(__name__)


class LoginView(TwoFactorLoginView):
    AUTH_STEP = TwoFactorLoginView.AUTH_STEP
    TOKEN_STEP = TwoFactorLoginView.TOKEN_STEP
    template_name = "login/login.html"

    form_list = (
        (AUTH_STEP, AuthenticationForm),
        (TOKEN_STEP, AuthenticationTokenForm),
    )

    def get_form_list(self):
        form_list = super().get_form_list()
        # In case we wish to bypass 2FA we should never go to the token step.
        if settings.BYPASS_2FA and self.TOKEN_STEP in form_list:
            del form_list[self.TOKEN_STEP]
        return form_list

    def get_form(self, step=None, data=None, files=None):
        """
        Returns the form for the step. Overwritten because the default method hard-codes
        the form for the token-step as AuthenticationTokenForm instead of
        BeskAuthenticationTokenForm
        """
        if step is None:
            step = self.steps.current

        form_class = self.get_form_list()[step]
        kwargs = self.get_form_kwargs(step)
        kwargs.update(
            {
                "data": data,
                "files": files,
                "prefix": self.get_form_prefix(step, form_class),
                "initial": self.get_form_initial(step),
            }
        )
        return form_class(**kwargs)

    def get_success_url(self):
        return self.back or super().get_success_url()

    def get(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.login_django(request, *args, **kwargs)
        else:
            return redirect(self.get_success_url())

    def post(self, request, *args, **kwargs):
        response = super().post(request, *args, **kwargs)
        self.log_login(request, response)
        if self.back:
            response.set_cookie(
                "back",
                self.back,
                secure=True,
                httponly=True,
                samesite="None",
            )
        return response

    def log_login(self, request, response):
        ip: str = get_request_ip(request)

        if request.user.is_authenticated:
            # Successful login
            username: str = request.user.username
            logger.info(f"User '{username}' logged in from {ip}")

        else:
            form = response.context_data["form"]
            if type(form) is AuthenticationForm and not form.is_valid():
                # User attempted wrong password
                username: str = request.POST.get("auth-username")
                logger.info(
                    f"User '{username}' failed to log in (wrong password) from {ip}"
                )

            elif type(form) is AuthenticationTokenForm and not form.is_valid():
                # User entered wrong 2FA token
                device: TOTPDevice = response.context_data["device"]
                username: str = device.user.username
                throttling_failure_count: int = device.throttling_failure_count
                if throttling_failure_count == 0:
                    logger.info(f"User '{username}' needs to set up 2FA from {ip}")
                else:
                    logger.info(
                        f"User '{username}' failed to log in "
                        f"(wrong 2FA token, failed attempt number "
                        f"{throttling_failure_count}) from {ip}"
                    )

            else:
                # We didn't foresee this
                logger.info(  # pragma: no cover
                    f"Login failure (form type {type(form)}, valid: {form.is_valid()})"
                )

    def login_django(self, request, *args, **kwargs) -> HttpResponse:
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **context):
        return super().get_context_data(
            **{
                **context,
                "back": self.back,
            }
        )

    @property
    def back(self):
        return (
            self.request.GET.get("back")
            or self.request.GET.get(REDIRECT_FIELD_NAME)
            or self.request.COOKIES.get("back")
        )


class TwoFactorSetup(SetupView):
    form_list = [("method", AuthenticationTokenForm)]

    def get_success_url(self):
        return add_parameters_to_url(
            "/",
            {"two_factor_success": 1},
        )


class LogoutView(RedirectView):
    def get_redirect_url(self, *args, **kwargs):
        if self.request.user.is_authenticated:
            username: str = self.request.user.username
            ip: str = get_request_ip(self.request)
            logout(self.request)
            logger.info(f"User '{username}' logged out from {ip}")
        return settings.LOGOUT_REDIRECT_URL


class LoginRequiredView(LoginRequiredMixin, View):
    def get(self, request, *args, **kwargs):
        return HttpResponse(b"logged in")
