"""
A browser stays signed in for 10 hours from signing in, and no longer.

The clock is moved with freezegun, which moves it for the database's session
expiry as well as for the site's own code, so these cases see what a browser
would.
"""
# Each case's name is the sentence it asserts, so a docstring under it would
# say the same thing twice.
# pylint: disable=missing-function-docstring

from datetime import timedelta
from unittest import mock
from urllib.parse import parse_qs, urlparse

import requests
from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model
from django.test import override_settings
from freezegun import freeze_time

from gdalface.session_lifetime import SIGNED_IN_UNTIL
from gdalface.tests_ibercivis_account import (
    IBERCIVIS_ACCOUNT,
    IBERCIVIS_SIGN_IN_PATH,
    PASSWORD,
    SignInCase,
    an_id_token,
    the_sign_in_service,
)

User = get_user_model()

TEN_HOURS = timedelta(hours=10)


@override_settings(SOCIALACCOUNT_PROVIDERS=IBERCIVIS_ACCOUNT)
class ASessionLastsTenHoursFromSignIn(SignInCase):
    """`gdalface/session_lifetime.py` says why the setting alone is not enough."""

    def setUp(self):
        super().setUp()
        self.account = User.objects.create_user(
            username="volunteer9",
            email="volunteer9@lostatnight.invalid",
            password=PASSWORD,
        )
        EmailAddress.objects.create(
            user=self.account, email=self.account.email, verified=True, primary=True
        )

    def sign_in_with_password(self):
        """Through the form, with "Remember me" ticked: the longest it offers."""
        self.client.post(
            "/accounts/login/",
            {"login": self.account.email, "password": PASSWORD, "remember": "on"},
        )
        self.assertTrue(self.signed_in())

    def sign_in_through_ibercivis(self):
        """Out to the sign-in service and back, as `tests_ibercivis_account` does.

        The way back stores the address that signs out of the service in the
        session, so this sign-in writes to it after signing in.
        """
        with mock.patch.object(
            requests.Session, "request", autospec=True,
            side_effect=the_sign_in_service(an_id_token()),
        ):
            out = self.client.get(IBERCIVIS_SIGN_IN_PATH)
            state = parse_qs(urlparse(out["Location"]).query)["state"][0]
            self.client.get(
                "/accounts/oidc/ibercivis/login/callback/",
                {"code": "a-code", "state": state},
            )
        self.assertTrue(self.signed_in())

    def signed_in(self):
        return self.client.get("/user-profile/").status_code == 200

    def test_a_password_sign_in_is_over_ten_hours_later(self):
        with freeze_time("2026-12-07 08:00:00") as clock:
            self.sign_in_with_password()

            clock.tick(TEN_HOURS)

            self.assertFalse(self.signed_in())

    @override_settings(SESSION_SAVE_EVERY_REQUEST=True)
    def test_requests_that_write_to_the_session_do_not_make_it_last_longer(self):
        # Every request writes the session, as any view that stores something
        # in it does, and every write is when Django would recompute its
        # expiry from.
        with freeze_time("2026-12-07 08:00:00") as clock:
            self.sign_in_with_password()

            for _ in range(9):
                clock.tick(timedelta(hours=1))
                self.assertTrue(self.signed_in())
            clock.tick(timedelta(hours=1))

            self.assertFalse(self.signed_in())

    def test_the_ten_hours_count_from_signing_in_not_from_the_next_page(self):
        with freeze_time("2026-12-07 08:00:00") as clock:
            self.client.post(
                "/accounts/login/", {"login": self.account.email, "password": PASSWORD}
            )

            clock.tick(timedelta(hours=6))
            self.assertTrue(self.signed_in())
            clock.tick(timedelta(hours=4))

            self.assertFalse(self.signed_in())

    def test_a_session_younger_than_ten_hours_is_still_signed_in(self):
        with freeze_time("2026-12-07 08:00:00") as clock:
            self.sign_in_with_password()

            clock.tick(TEN_HOURS - timedelta(minutes=1))

            self.assertTrue(self.signed_in())

    def test_an_ibercivis_sign_in_is_over_ten_hours_later(self):
        with freeze_time("2026-12-07 08:00:00") as clock:
            self.sign_in_through_ibercivis()

            clock.tick(TEN_HOURS - timedelta(minutes=1))
            self.assertTrue(self.signed_in())
            clock.tick(timedelta(minutes=1))

            self.assertFalse(self.signed_in())

    def test_a_session_signed_in_before_this_rule_ends_ten_hours_after_it_is_next_used(self):
        with freeze_time("2026-12-07 08:00:00") as clock:
            # Saved as it was then: under Django's default of two weeks, and
            # with no note of when the sign-in ends.
            with override_settings(SESSION_COOKIE_AGE=60 * 60 * 24 * 14):
                self.client.force_login(self.account)
                session = self.client.session
                del session[SIGNED_IN_UNTIL]
                session.save()

            clock.tick(timedelta(days=3))
            self.assertTrue(self.signed_in())
            clock.tick(TEN_HOURS)

            self.assertFalse(self.signed_in())
