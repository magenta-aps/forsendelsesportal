# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0
from binascii import unhexlify
from http import HTTPStatus
from unittest.mock import patch
from urllib.parse import urlencode

from bs4 import BeautifulSoup
from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.http.response import HttpResponse
from django.test import TestCase
from django.test.utils import override_settings
from django.urls import reverse
from django_otp.oath import totp
from django_otp.util import random_hex
from login.models import User
from login.view_mixins import LoginRequiredMixin
from two_factor.utils import totp_digits


def totp_str(key):
    return str(totp(key)).zfill(totp_digits())


class LoginTestMixin(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # cls.group = Group.objects.create(name="Borgerservice")
        cls.staff_user = User.objects.create(username="test", is_staff=True)
        cls.staff_user.set_password("test")
        cls.staff_user.save()


class LoginGeneralTest(TestCase):

    # def test_redirect_to_login(self):
    #     response = self.client.get("/")
    #     self.assertEqual(response.status_code, 302)
    #     self.assertEqual(
    #         response.headers["Location"],
    #         reverse("login:login") + "?next=" + quote("/", safe="/"),
    #     )

    def test_logout_already_logged_out(self):
        response = self.client.get(reverse("login:logout"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], settings.LOGOUT_REDIRECT_URL)
        self.assertNotIn("_auth_user_id", dict(self.client.session).keys())


class LoginTest(LoginTestMixin, TestCase):
    def test_logging_successful_login(self):
        with patch("login.views.logger.info") as mock_log:
            self.client.post(
                reverse("login:login"),
                {
                    "auth-username": "test",
                    "auth-password": "test",
                    "login_view-current_step": "auth",
                },
            )
            mock_log.assert_called_with("User 'test' logged in from 127.0.0.1")


@override_settings(BYPASS_2FA=False, REQUIRE_2FA=True, LANGUAGE_CODE="da-dk")
class Django2FaLoginTest(LoginTestMixin, TestCase):

    def test_redirect_to_login_needs_2fa(self):
        self.client.force_login(self.staff_user)
        response = self.client.get("/")
        self.assertIn(
            "two_factor/core/otp_required.html", [t.name for t in response.templates]
        )

    @override_settings(REQUIRE_2FA=False)
    def test_context(self):
        self.client.force_login(self.staff_user)
        response = self.client.get(reverse("forsendelsesportal:root"))
        context = response.context
        self.assertTrue("user_twofactor_enabled" in context)
        self.assertEqual(context["user_twofactor_enabled"], False)

    def test_django_login_form(self):
        with patch("login.views.logger.info") as mock_log:
            response = self.client.post(
                reverse("login:login"),
                {
                    "auth-username": "test",
                    "auth-password": "test",
                    "login_view-current_step": "auth",
                },
            )
            self.assertEqual(response.status_code, 302)
            self.assertEqual(response.headers["Location"], "/")
            response = self.client.get(reverse("login:login") + "?back=/foobar")
            self.assertEqual(response.status_code, 302)
            self.assertEqual(response.headers["Location"], "/foobar")
            mock_log.assert_called_with("User 'test' logged in from 127.0.0.1")

    @override_settings()
    def test_django_login_form_incorrect(self):
        with patch("login.views.logger.info") as mock_log:
            self.client.get(reverse("login:login"))
            response = self.client.post(
                reverse("login:login"),
                {
                    "auth-username": "test",
                    "auth-password": "incorrect",
                    "login_view-current_step": "auth",
                },
            )
            self.assertEqual(response.status_code, 200)
            soup = BeautifulSoup(response.content, "html.parser")
            alert = soup.find(class_="alert")
            self.assertIsNotNone(alert)
            self.assertIn(
                "Indtast venligst korrekt brugernavn og adgangskode", str(alert)
            )
            mock_log.assert_called_with(
                "User 'test' failed to log in (wrong password) from 127.0.0.1"
            )

    def test_django_logout_redirect(self):
        with patch("login.views.logger.info") as mock_log:
            self.client.login(username="test", password="test")
            response = self.client.get(reverse("login:logout"))
            self.assertEqual(response.headers["Location"], settings.LOGOUT_REDIRECT_URL)
            mock_log.assert_called_with("User 'test' logged out from 127.0.0.1")

    def test_django_login_back(self):
        self.client.cookies["back"] = "/foobar"
        self.client.post(
            reverse("login:login"),
            {
                "auth-username": "test",
                "auth-password": "test",
                "login_view-current_step": "auth",
            },
        )
        response = self.client.get(reverse("login:login"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/foobar")

        self.client.logout()

        self.client.post(
            reverse("login:login") + "?back=/foobaz",
            {
                "auth-username": "test",
                "auth-password": "test",
                "login_view-current_step": "auth",
            },
        )
        response = self.client.get(reverse("login:login"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/foobaz")

    def test_token_step(self):
        with patch("login.views.logger.info") as mock_log:
            device = self.staff_user.totpdevice_set.create(
                name="default", key=random_hex()
            )
            data = {
                "auth-username": "test",
                "auth-password": "test",
                "login_view-current_step": "auth",
            }
            response = self.client.post(reverse("login:login"), data)
            self.assertContains(response, "Kode")
            mock_log.assert_called_with(
                "User 'test' failed to log in "
                "(wrong 2FA token, failed attempt number 0) from 127.0.0.1"
            )

            data = {
                "token-otp_token": "123456",
                "login_view-current_step": "token",
            }
            response = self.client.post(reverse("login:login"), data)
            self.assertEqual(
                response.context_data["wizard"]["form"].errors,
                {
                    "__all__": [
                        "Invalid token. Please make sure you have entered it correctly."
                    ]
                },
            )
            mock_log.assert_called_with(
                "User 'test' failed to log in "
                "(wrong 2FA token, failed attempt number 1) from 127.0.0.1"
            )

            data = {
                "token-otp_token": totp_str(device.bin_key),
                "login_view-current_step": "token",
            }
            device.throttle_reset()

            response = self.client.post(reverse("login:login"), data)
            self.assertEqual(response.status_code, 302)
            self.assertEqual(response.headers["Location"], "/")
            mock_log.assert_called_with("User 'test' logged in from 127.0.0.1")

    @override_settings(BYPASS_2FA=True)
    def test_bypass_token_step(self):
        self.staff_user.totpdevice_set.create(name="default", key=random_hex())

        data = {
            "auth-username": "test",
            "auth-password": "test",
            "login_view-current_step": "auth",
        }
        response = self.client.post(reverse("login:login"), data)

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/")

    def test_two_factor_setup(self):
        self.client.login(username="test", password="test")

        response = self.client.post(
            reverse("login:two_factor_setup"),
            data={"two_factor_setup-current_step": "generator"},
        )

        self.assertEqual(
            response.context_data["wizard"]["form"].errors,
            {"token": ["Dette felt er påkrævet."]},
        )

        response = self.client.post(
            reverse("login:two_factor_setup"),
            data={
                "two_factor_setup-current_step": "generator",
                "generator-token": "123456",
            },
        )
        self.assertEqual(
            response.context_data["wizard"]["form"].errors,
            {"token": ["Den indtastet kode er ikke gyldig."]},
        )

        key = response.context_data["keys"].get("generator")
        bin_key = unhexlify(key.encode())
        response = self.client.post(
            reverse("login:two_factor_setup"),
            data={
                "two_factor_setup-current_step": "generator",
                "generator-token": totp(bin_key),
            },
        )

        success_url = "/" + "?two_factor_success=1"

        self.assertEqual(1, self.staff_user.totpdevice_set.count())
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], success_url)

    def test_2fa_required(self):
        self.client.login(username="test", password="test")
        self.assertEqual(0, self.staff_user.totpdevice_set.count())

        response = self.client.get("/")

        self.assertTemplateUsed(response, "two_factor/core/otp_required.html")
        self.assertEqual(response.status_code, HTTPStatus.FORBIDDEN)


class TestView(LoginRequiredMixin):
    def get(self, request, *args, **kwargs):
        return HttpResponse(b"response")


class LoginApiKeyTest(LoginTestMixin, TestCase):

    def test_login_apikey_fail_no_such_user(self):
        with patch("login.view_mixins.logger.info") as mock_log:
            # User with api_key will be redirected if no such user exists in db
            response = self.client.get(
                reverse("login:login_test") + "?" + urlencode({"api_key": "test1234"})
            )
            self.assertEqual(response.status_code, 302)
            self.assertEqual(
                response.headers["Location"],
                reverse("login:login") + "?next=/login/test",
            )
            mock_log.assert_called_with(
                "User failed to log in with api key from 127.0.0.1"
            )

    def test_login_apikey_fail_wrong_key(self):
        with patch("login.view_mixins.logger.info") as mock_log:
            self.staff_user.api_key_hash = make_password("test1234")
            self.staff_user.needs_totp = False
            self.staff_user.save()

            # User with api_key will be redirected if no such user exists in db
            response = self.client.get(
                reverse("login:login_test") + "?" + urlencode({"api_key": "test1235"})
            )
            self.assertEqual(response.status_code, 302)
            self.assertEqual(
                response.headers["Location"],
                reverse("login:login")
                + "?"
                + urlencode(
                    {"next": "/login/test"},
                    safe="/",
                ),
            )
            mock_log.assert_called_with(
                "User failed to log in with api key from 127.0.0.1"
            )

    def test_login_apikey_fail_wrong_key_omits_apikey(self):
        self.staff_user.api_key_hash = make_password("test1234")
        self.staff_user.needs_totp = False
        self.staff_user.save()

        # User with api_key will be redirected if no such user exists in db
        params = {"foo": "bar", "bar": ["bat", "baz"]}
        response = self.client.get(
            reverse("login:login_test")
            + "?"
            + urlencode({"api_key": "test1235", **params}, doseq=True)
        )
        self.assertEqual(response.status_code, 302)
        # Check that api_key doesn't make it to the `next` parameter,
        # but other parameters do
        self.assertEqual(
            response.headers["Location"],
            reverse("login:login")
            + "?"
            + urlencode(
                {"next": "/login/test?" + urlencode(params, safe="/", doseq=True)},
                safe="/",
            ),
        )

    def test_login_apikey_success(self):
        with patch("login.view_mixins.logger.info") as mock_log:
            self.staff_user.api_key_hash = make_password("test1234")
            self.staff_user.needs_totp = False
            self.staff_user.save()

            # User without session or api_key will be redirected
            response = self.client.get(reverse("login:login_test"))
            self.assertEqual(response.status_code, 302)
            self.assertEqual(
                response.headers["Location"],
                reverse("login:login") + "?next=/login/test",
            )

            # User with api_key will be accepted
            response = self.client.get(
                reverse("login:login_test") + "?" + urlencode({"api_key": "test1234"})
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.content, b"logged in")

            # User authentication is stored in session
            response = self.client.get(reverse("login:login_test"))
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.content, b"logged in")

            mock_log.assert_called_with(
                "User 'test' logged in with api key from 127.0.0.1"
            )
