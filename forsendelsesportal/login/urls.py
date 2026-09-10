# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0

from typing import List

# from django.contrib.auth.views import (
#     PasswordResetCompleteView,
#     PasswordResetConfirmView,
#     PasswordResetDoneView,
#     PasswordResetView,
# )
# from django.urls reverse_lazy
from django.urls import URLPattern, URLResolver, path
from django.views.generic import TemplateView
from login.views import LoginRequiredView, LoginView, LogoutView, TwoFactorSetup

app_name = "login"


urlpatterns: List[URLResolver | URLPattern] = [
    path(
        "login",
        LoginView.as_view(),
        name="login",
    ),
    path(
        "logout",
        LogoutView.as_view(),
        name="logout",
    ),
    path(
        "logged_out",
        TemplateView.as_view(template_name="login/logged_out.html"),
        name="logged_out",
    ),
    path("two_factor/setup", TwoFactorSetup.as_view(), name="two_factor_setup"),
    # path(
    #     "password/reset/",
    #     PasswordResetView.as_view(
    #         template_name="login/reset_begin.html",
    #         success_url=reverse_lazy("login:password_reset_done"),
    #         email_template_name="login/password_reset_email.html",
    #     ),
    #     name="password_reset",
    # ),
    # path(
    #     "password/reset/sent/",
    #     PasswordResetDoneView.as_view(
    #         template_name="login/reset_done.html",
    #     ),
    #     name="password_reset_done",
    # ),
    # path(
    #     "password/reset/<uidb64>/<token>/",
    #     PasswordResetConfirmView.as_view(
    #         template_name="login/reset_confirm.html",
    #         success_url=reverse_lazy("login:password_reset_complete"),
    #     ),
    #     name="password_reset_confirm",
    # ),
    # path(
    #     "password/reset/complete/",
    #     PasswordResetCompleteView.as_view(
    #         template_name="login/reset_complete.html",
    #     ),
    #     name="password_reset_complete",
    # ),
    path("login/test", LoginRequiredView.as_view(), name="login_test"),
]
