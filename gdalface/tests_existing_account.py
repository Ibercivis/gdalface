"""
Connecting an account this site already holds, on its owner's first Ibercivis
sign-in. `gdalface/existing_account.py` is the code.

Each case signs in the way a browser does, out to the sign-in service and back
through the callback, with only the service's two answers stood in for. So the
callback's own view and allauth's whole flow run as they do for real.
"""
# Each case's name is the sentence it asserts, so a docstring under it would
# say the same thing twice.
# pylint: disable=missing-function-docstring

from unittest import mock
from urllib.parse import parse_qs, urlparse

import requests
from allauth.account.models import EmailAddress
from allauth.socialaccount.models import SocialAccount
from django.contrib.auth import SESSION_KEY, get_user_model
from django.core import mail
from django.test import override_settings

from gdalface.tests_ibercivis_account import (
    IBERCIVIS_ACCOUNT,
    IBERCIVIS_SAYS,
    IBERCIVIS_SIGN_IN_PATH,
    PASSWORD,
    SignInCase,
    an_id_token,
    the_sign_in_service,
)

User = get_user_model()

CONNECT_PATH = "/accounts/ibercivis/connect/"


@override_settings(SOCIALACCOUNT_PROVIDERS=IBERCIVIS_ACCOUNT, IBERCIVIS_ACCOUNT_ONLY=True)
class ConnectingCase(SignInCase):
    """An account here at the email the sign-in service vouches for."""

    def setUp(self):
        super().setUp()
        self.account = self.an_account(IBERCIVIS_SAYS["email"])

    def an_account(self, email, username="held", verified=True):
        account = User.objects.create_user(username=username, email=email, password=PASSWORD)
        EmailAddress.objects.create(user=account, email=email, verified=verified, primary=True)
        return account

    def arrive(self, **claims):
        """Out to the sign-in service and back, as a browser does."""
        with mock.patch.object(
            requests.Session,
            "request",
            autospec=True,
            side_effect=the_sign_in_service(an_id_token(**claims)),
        ):
            out = self.client.get(IBERCIVIS_SIGN_IN_PATH)
            state = parse_qs(urlparse(out["Location"]).query)["state"][0]
            return self.client.get(
                "/accounts/oidc/ibercivis/login/callback/",
                {"code": "a-code", "state": state},
            )

    def assert_asked(self, response):
        self.assertRedirects(response, CONNECT_PATH, fetch_redirect_response=False)

    def assert_not_asked(self, response):
        self.assertNotEqual(response.get("Location"), CONNECT_PATH)


class TheOffer(ConnectingCase):
    """What arriving at an email an account here holds does before anything is written."""

    def test_an_arrival_at_a_confirmed_email_is_asked_first(self):
        response = self.arrive()

        self.assert_asked(response)

    def test_being_asked_writes_nothing_and_signs_nobody_in(self):
        accounts = User.objects.count()

        self.arrive()

        self.assertNotIn(SESSION_KEY, self.client.session)
        self.assertFalse(SocialAccount.objects.exists())
        self.assertEqual(User.objects.count(), accounts)
        self.assertEqual(mail.outbox, [])

    def test_the_page_names_the_email_of_the_account(self):
        self.arrive()

        page = self.client.get(CONNECT_PATH)

        self.assertContains(page, self.account.email)
        self.assertContains(page, 'value="accept"')

    def test_the_page_names_the_language_it_is_shown_in(self):
        self.arrive()

        page = self.client.get(CONNECT_PATH, headers={"accept-language": "es"})

        self.assertContains(page, '<html lang="es">')

    def test_the_page_with_no_question_waiting_sends_to_the_sign_in_page(self):
        page = self.client.get(CONNECT_PATH)

        self.assertRedirects(page, "/accounts/login/", fetch_redirect_response=False)

    def test_the_browser_is_told_not_to_keep_the_page(self):
        self.arrive()

        page = self.client.get(CONNECT_PATH)

        self.assertIn("no-store", page["Cache-Control"])

    def test_an_identifier_this_site_has_seen_signs_in_without_being_asked(self):
        SocialAccount.objects.create(
            user=self.account, provider="ibercivis", uid=IBERCIVIS_SAYS["sub"]
        )

        response = self.arrive()

        self.assert_not_asked(response)
        self.assertEqual(int(self.client.session[SESSION_KEY]), self.account.pk)

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=False)
    def test_with_the_setting_off_the_arrival_is_refused_as_before(self):
        response = self.arrive()

        self.assert_not_asked(response)
        self.assertNotIn(SESSION_KEY, self.client.session)
        self.assertFalse(SocialAccount.objects.exists())
