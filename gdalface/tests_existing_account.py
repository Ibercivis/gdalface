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

import re
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock
from urllib.parse import parse_qs, urlparse

import requests
from allauth.account.models import EmailAddress
from allauth.socialaccount.models import SocialAccount
from django.contrib.auth import SESSION_KEY, get_user_model
from django.core import mail
from django.conf import settings
from django.test import SimpleTestCase, override_settings
from django.utils import translation
from django.utils.translation import gettext

from gdalface import existing_account
from gdalface.tests_ibercivis_account import (
    IBERCIVIS_ACCOUNT,
    IBERCIVIS_DISCOVERY,
    IBERCIVIS_SAYS,
    IBERCIVIS_SIGN_IN_PATH,
    PASSWORD,
    SignInCase,
    an_id_token,
    the_sign_in_service,
)
from gdalface.tests_signup_page_in_spanish import compile_spanish_into, marked_strings
from user_profile.models import IbercivisAccountConnection, UserProfile

User = get_user_model()

CONNECT_PATH = "/accounts/ibercivis/connect/"
CONNECT_PAGE = Path(settings.BASE_DIR) / "templates" / "account" / "connect_existing_account.html"

# Other emails that PostgreSQL's `iexact` takes for the arrival's: in
# PostgreSQL, `UPPER` of U+0131 (dotless i) is `I`, and `UPPER` of U+017F
# (long s) is `S`.
TAKEN_FOR_THE_ARRIVAL_S = ("arr\u0131val@lostatnight.invalid", "arrival@lo\u017ftatnight.invalid")

# A second OpenID Connect provider beside the Ibercivis one, served by the same
# stand-in service. Like the Ibercivis one, it signs nobody in at an email an
# account here already has.
ANOTHER_PROVIDER_TOO = {
    "openid_connect": {
        **IBERCIVIS_ACCOUNT["openid_connect"],
        "APPS": [
            *IBERCIVIS_ACCOUNT["openid_connect"]["APPS"],
            {**IBERCIVIS_ACCOUNT["openid_connect"]["APPS"][0],
             "provider_id": "elsewhere", "name": "Elsewhere", "client_id": "elsewhere"},
        ],
    }
}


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
        return self.arrive_with(an_id_token(**claims))

    def arrive_with(self, id_token, provider_id="ibercivis"):
        """The same, with the ID token given, through the provider named."""
        with mock.patch.object(
            requests.Session,
            "request",
            autospec=True,
            side_effect=the_sign_in_service(id_token),
        ):
            out = self.client.get(f"/accounts/oidc/{provider_id}/login/")
            state = parse_qs(urlparse(out["Location"]).query)["state"][0]
            return self.client.get(
                f"/accounts/oidc/{provider_id}/login/callback/",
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

    def test_a_session_signed_in_since_the_question_is_not_shown_it(self):
        self.arrive()
        self.client.force_login(self.an_account("someone@lostatnight.invalid", username="someone"))

        page = self.client.get(CONNECT_PATH)

        self.assertRedirects(page, "/accounts/login/", fetch_redirect_response=False)
        self.assertNotIn(existing_account.PENDING, self.client.session)

    def test_with_the_setting_turned_off_since_the_question_is_dropped(self):
        self.arrive()
        with self.settings(IBERCIVIS_ACCOUNT_ONLY=False):
            off = self.client.get(CONNECT_PATH)

        on_again = self.client.get(CONNECT_PATH)

        self.assertRedirects(off, "/accounts/login/", fetch_redirect_response=False)
        self.assertRedirects(on_again, "/accounts/login/", fetch_redirect_response=False)

    def test_an_email_the_database_takes_for_the_account_s_is_not_offered_it(self):
        for number, other in enumerate(TAKEN_FOR_THE_ARRIVAL_S):
            with self.subTest(other=other):
                self.client.logout()

                response = self.arrive(sub=f"other-{number}", email=other)

                self.assert_not_asked(response)
                self.assertNotEqual(self.client.session.get(SESSION_KEY), str(self.account.pk))
                self.assertFalse(self.account.socialaccount_set.exists())

    def test_an_account_at_an_email_taken_for_this_one_does_not_stop_the_question(self):
        for number, other in enumerate(TAKEN_FOR_THE_ARRIVAL_S):
            self.an_account(other, username=f"other-{number}")

        self.assert_asked(self.arrive())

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


class WhoIsNotAsked(ConnectingCase):
    """The arrivals that are refused as before, with the setting on.

    An email is evidence only when both sides confirmed it, and only when it
    names one account here: an email two accounts hold connects neither,
    because picking one would pick silently.
    """

    def assert_refused(self, response):
        self.assert_not_asked(response)
        self.assertNotIn(SESSION_KEY, self.client.session)
        self.assertFalse(SocialAccount.objects.exists())

    def test_an_email_the_sign_in_service_did_not_confirm(self):
        self.assert_refused(self.arrive(email_verified=False))

    def test_an_email_this_site_never_confirmed(self):
        EmailAddress.objects.filter(user=self.account).update(verified=False)

        self.assert_refused(self.arrive())

    def test_an_email_two_accounts_hold_in_different_letter_case(self):
        self.an_account(IBERCIVIS_SAYS["email"].upper(), username="other")

        self.assert_refused(self.arrive())

    def test_an_email_another_account_has_an_address_row_for(self):
        other = User.objects.create_user(
            username="other", email="other@lostatnight.invalid", password=PASSWORD
        )
        EmailAddress.objects.create(
            user=other, email=IBERCIVIS_SAYS["email"].upper(), verified=False, primary=False
        )

        self.assert_refused(self.arrive())

    def test_an_account_that_is_not_active(self):
        User.objects.filter(pk=self.account.pk).update(is_active=False)

        self.assert_refused(self.arrive())

    def test_an_account_already_connected_to_another_ibercivis_account(self):
        SocialAccount.objects.create(
            user=self.account, provider="ibercivis", uid="another-identifier"
        )

        response = self.arrive()

        self.assert_not_asked(response)
        self.assertNotIn(SESSION_KEY, self.client.session)
        self.assertEqual(SocialAccount.objects.count(), 1)

    def test_an_arrival_into_a_session_already_signed_in(self):
        self.client.force_login(self.an_account("someone@lostatnight.invalid", username="someone"))

        self.assert_not_asked(self.arrive())
        self.assertFalse(SocialAccount.objects.exists())


class OnlyThePageConnects(ConnectingCase):
    """The page is the one way an Ibercivis account joins an account here,
    and once joined it stays."""

    def arrive_to_connect(self):
        with mock.patch.object(
            requests.Session,
            "request",
            autospec=True,
            side_effect=the_sign_in_service(an_id_token(email="someone-else@lostatnight.invalid")),
        ):
            out = self.client.get(IBERCIVIS_SIGN_IN_PATH, {"process": "connect"})
            state = parse_qs(urlparse(out["Location"]).query)["state"][0]
            return self.client.get(
                "/accounts/oidc/ibercivis/login/callback/",
                {"code": "a-code", "state": state},
            )

    def test_a_signed_in_account_cannot_connect_an_ibercivis_account_itself(self):
        self.client.force_login(self.account)

        self.arrive_to_connect()

        self.assertFalse(SocialAccount.objects.exists())

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=False)
    def test_nor_with_the_setting_off(self):
        self.client.force_login(self.account)

        self.arrive_to_connect()

        self.assertFalse(SocialAccount.objects.exists())

    def test_a_signed_in_account_cannot_remove_its_ibercivis_account(self):
        connected = SocialAccount.objects.create(
            user=self.account, provider="ibercivis", uid=IBERCIVIS_SAYS["sub"]
        )
        self.client.force_login(self.account)

        self.client.post("/accounts/3rdparty/", {"account": connected.pk})

        self.assertTrue(SocialAccount.objects.filter(pk=connected.pk).exists())


class TheAnswer(ConnectingCase):
    """What each answer on the page does."""

    def answer(self, answer, wording=existing_account.WORDING_VERSION, question=None):
        """Post an answer, by default to the question the session holds now."""
        if question is None:
            question = self.client.session.get(existing_account.PENDING, {}).get("question", "")
        return self.client.post(
            CONNECT_PATH, {"answer": answer, "wording": wording, "question": question}
        )

    def question_on_the_page(self):
        page = self.client.get(CONNECT_PATH)
        return re.search(r'name="question" value="([^"]+)"', page.content.decode()).group(1)

    def test_the_page_takes_no_other_method_than_get_and_post(self):
        self.arrive()

        response = self.client.put(CONNECT_PATH)

        self.assertEqual(response.status_code, 405)
        self.assertFalse(SocialAccount.objects.exists())

    def test_accepting_signs_in_to_the_account_already_here(self):
        self.arrive()

        self.answer("accept")

        self.assertEqual(int(self.client.session[SESSION_KEY]), self.account.pk)

    def test_accepting_connects_the_identifier_to_that_account(self):
        self.arrive()

        self.answer("accept")

        self.assertEqual(
            list(SocialAccount.objects.values_list("user_id", "provider", "uid")),
            [(self.account.pk, "ibercivis", IBERCIVIS_SAYS["sub"])],
        )

    def test_accepting_re_keys_nothing_and_keeps_the_password(self):
        profile = UserProfile.objects.get(user=self.account).pk
        password = self.account.password
        self.arrive()

        self.answer("accept")

        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(UserProfile.objects.get(user=self.account).pk, profile)
        self.account.refresh_from_db()
        self.assertEqual(self.account.password, password)

    def test_accepting_records_the_acceptance_and_the_text_shown(self):
        self.arrive()

        self.answer("accept")

        [accepted] = IbercivisAccountConnection.objects.all()
        self.assertEqual(accepted.social_account.user_id, self.account.pk)
        self.assertEqual(accepted.wording, existing_account.WORDING_VERSION)

    def test_a_second_accept_of_the_same_question_signs_in_too(self):
        # A double click sends the answer twice. The second request read the
        # session before the first one changed it, so it still has the question.
        self.arrive()
        asked = self.client.session[existing_account.PENDING]
        self.answer("accept")
        self.client.logout()
        session = self.client.session
        session[existing_account.PENDING] = asked
        session.save()

        self.answer("accept")

        self.assertEqual(int(self.client.session[SESSION_KEY]), self.account.pk)
        self.assertEqual(SocialAccount.objects.count(), 1)
        self.assertEqual(IbercivisAccountConnection.objects.count(), 1)

    def test_after_accepting_the_next_sign_in_is_not_asked_again(self):
        self.arrive()
        self.answer("accept")
        self.client.logout()

        response = self.arrive()

        self.assert_not_asked(response)
        self.assertEqual(int(self.client.session[SESSION_KEY]), self.account.pk)

    def test_after_accepting_signing_out_ends_at_the_sign_in_service_too(self):
        self.arrive()
        self.answer("accept")

        response = self.client.post("/accounts/logout/")

        self.assertTrue(
            response["Location"].startswith(IBERCIVIS_DISCOVERY["end_session_endpoint"])
        )

    def test_a_later_ibercivis_arrival_drops_a_question_left_unanswered(self):
        self.arrive()
        self.arrive(sub="somebody-else", email_verified=False)

        self.answer("accept")

        self.assertNotIn(SESSION_KEY, self.client.session)
        self.assertFalse(SocialAccount.objects.exists())

    @override_settings(SOCIALACCOUNT_PROVIDERS=ANOTHER_PROVIDER_TOO)
    def test_another_provider_s_sign_in_leaves_the_question_s_sign_out_as_it_was(self):
        asked_with = an_id_token()
        self.arrive_with(asked_with)
        # Refused, so nobody is signed in when its callback is done.
        self.arrive_with(an_id_token(aud="elsewhere"), provider_id="elsewhere")
        self.answer("accept")

        response = self.client.post("/accounts/logout/")

        self.assertEqual(
            parse_qs(urlparse(response["Location"]).query)["id_token_hint"], [asked_with]
        )

    def test_accepting_on_a_page_whose_question_a_later_sign_in_replaced_connects_nothing(self):
        # Two tabs: the first one shows this email, and the second sign-in then
        # asks about another account.
        self.arrive()
        shown_first = self.question_on_the_page()
        self.an_account("other@lostatnight.invalid", username="other")
        self.arrive(sub="another-identifier", email="other@lostatnight.invalid")

        self.answer("accept", question=shown_first)

        self.assertNotIn(SESSION_KEY, self.client.session)
        self.assertFalse(SocialAccount.objects.exists())

    def test_declining_writes_nothing_and_signs_nobody_in(self):
        self.arrive()

        self.answer("decline")

        self.assertNotIn(SESSION_KEY, self.client.session)
        self.assertFalse(SocialAccount.objects.exists())
        self.assertFalse(IbercivisAccountConnection.objects.exists())
        self.assertEqual(User.objects.count(), 1)

    def test_declining_says_that_nothing_has_changed(self):
        self.arrive()

        page = self.answer("decline")

        self.assertContains(page, "Nothing has changed")

    def test_declining_leaves_no_question_to_answer_later(self):
        self.arrive()
        self.answer("decline")

        self.answer("accept")

        self.assertFalse(SocialAccount.objects.exists())

    def test_a_question_left_too_long_connects_nothing(self):
        asked_at = existing_account.now()
        self.arrive()

        with mock.patch.object(
            existing_account, "now", return_value=asked_at + existing_account.ANSWER_WITHIN + 1
        ):
            self.answer("accept")

        self.assertNotIn(SESSION_KEY, self.client.session)
        self.assertFalse(SocialAccount.objects.exists())

    def test_accepting_too_late_says_that_the_account_was_not_connected(self):
        asked_at = existing_account.now()
        self.arrive()

        with mock.patch.object(
            existing_account, "now", return_value=asked_at + existing_account.ANSWER_WITHIN + 1
        ):
            page = self.answer("accept")

        self.assertContains(page, "could not be connected")

    def test_opening_the_page_too_late_drops_the_question(self):
        asked_at = existing_account.now()
        self.arrive()

        with mock.patch.object(
            existing_account, "now", return_value=asked_at + existing_account.ANSWER_WITHIN + 1
        ):
            page = self.client.get(CONNECT_PATH)

        self.assertRedirects(page, "/accounts/login/", fetch_redirect_response=False)
        self.assertNotIn(existing_account.PENDING, self.client.session)

    def test_an_answer_to_another_version_of_the_text_connects_nothing(self):
        self.arrive()

        self.answer("accept", wording="an-older-text")

        self.assertFalse(SocialAccount.objects.exists())

    def test_a_question_asked_before_the_text_changed_is_not_shown(self):
        self.arrive()

        with mock.patch.object(existing_account, "WORDING_VERSION", "a-newer-text"):
            page = self.client.get(CONNECT_PATH)

        self.assertRedirects(page, "/accounts/login/", fetch_redirect_response=False)
        self.assertNotIn(existing_account.PENDING, self.client.session)

    def test_an_answer_shown_the_old_text_after_it_changed_connects_nothing(self):
        self.arrive()

        with mock.patch.object(existing_account, "WORDING_VERSION", "a-newer-text"):
            self.answer("accept")

        self.assertNotIn(SESSION_KEY, self.client.session)
        self.assertFalse(SocialAccount.objects.exists())

    def test_a_session_signed_in_since_the_question_cannot_accept_it(self):
        self.arrive()
        someone = self.an_account("someone@lostatnight.invalid", username="someone")
        self.client.force_login(someone)

        self.answer("accept")

        self.assertFalse(SocialAccount.objects.exists())
        self.assertEqual(int(self.client.session[SESSION_KEY]), someone.pk)

    def test_with_the_setting_turned_off_since_the_question_accepting_connects_nothing(self):
        self.arrive()

        with self.settings(IBERCIVIS_ACCOUNT_ONLY=False):
            self.answer("accept")

        self.assertFalse(SocialAccount.objects.exists())

    def test_an_identifier_connected_elsewhere_while_the_page_was_open_connects_nothing(self):
        self.arrive()
        elsewhere = self.an_account("elsewhere@lostatnight.invalid", username="elsewhere")
        SocialAccount.objects.create(user=elsewhere, provider="ibercivis", uid=IBERCIVIS_SAYS["sub"])

        self.answer("accept")

        self.assertNotIn(SESSION_KEY, self.client.session)
        self.assertEqual(
            list(SocialAccount.objects.values_list("user_id", flat=True)), [elsewhere.pk]
        )
        self.assertFalse(IbercivisAccountConnection.objects.exists())

    def test_an_email_unconfirmed_while_the_page_was_open_connects_nothing(self):
        self.arrive()
        EmailAddress.objects.filter(user=self.account).update(verified=False)

        self.answer("accept")

        self.assertNotIn(SESSION_KEY, self.client.session)
        self.assertFalse(SocialAccount.objects.exists())


class ThePageInSpanish(SimpleTestCase):
    """A visitor who reads Spanish is asked in Spanish.

    The same check `gdalface/tests_signup_page_in_spanish.py` makes for the
    closed sign-up page, which says why it compiles a copy of the catalogue.
    """

    def test_every_string_the_page_marks_has_a_spanish_translation(self):
        if shutil.which("msgfmt") is None:
            self.skipTest("no msgfmt here, so no catalogue can be compiled")
        marked = marked_strings(CONNECT_PAGE)
        self.assertNotEqual(marked, [])
        with TemporaryDirectory() as directory:
            compile_spanish_into(directory)
            with override_settings(LOCALE_PATHS=[directory]):
                with translation.override("es"):
                    in_english = [s for s in marked if gettext(s) == s]
        self.assertEqual(in_english, [])
