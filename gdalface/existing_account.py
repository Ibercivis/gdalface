"""
Connecting an account this site already holds to an Ibercivis account, on its
owner's first Ibercivis sign-in.

Somebody arriving from Ibercivis with the email of one of this site's accounts
is asked first, on a page of this site's own. Without this, allauth refuses
them: the email is one account here, and it belongs to whoever registered it.

Off unless `IBERCIVIS_ACCOUNT_ONLY` is set. That setting is the one for the day
this site's own sign-in closes, and today it turns on only what this module
does: the password form, Google and the password reset do not read it yet.
Off, the refusal is the whole behaviour, as before.

This is not allauth's own "email authentication", which the provider's settings
keep off: that signs in on a matching email with no question asked, and wipes
the account's password when it does.

What the question carries between the sign-in service's answer and the
visitor's (the sign-in allauth was completing, which account, where signing
out goes) waits in the session and nowhere else. A visitor who walks away
leaves nothing behind but that session.
"""

import time

from allauth.account.models import EmailAddress
from allauth.core.exceptions import ImmediateHttpResponse
from django.conf import settings
from django.contrib.auth import get_user_model
from django.shortcuts import redirect

User = get_user_model()

# Where, in the session, the question waits for its answer.
PENDING = "ibercivis_existing_account"

# Set on the request whose callback asked the question, and on no other.
ASKED_NOW = "ibercivis_existing_account_asked"

# How long the question can be answered, in seconds.
ANSWER_WITHIN = 600

# Names the text on the page. The acceptance records it, so what somebody
# agreed to can be read back after the text changes: give it a new value with
# any change to that text, in any language. A placeholder until the wording
# shared by the Ibercivis sites is agreed.
WORDING_VERSION = "2026-12-placeholder"


def connects_existing_accounts():
    """Whether an arrival at an email an account here holds is asked to connect.

    The one place the setting is read, so that what it switches is in one place.
    """
    return settings.IBERCIVIS_ACCOUNT_ONLY


def now():
    """Seconds since the epoch. Its own name, so a test can move it alone."""
    return time.time()


def vouched_for(claims):
    """Whether the sign-in service says, on the ID token, that it confirmed
    the email. allauth checked that token's issuer, audience and expiry."""
    return bool(claims.get("email")) and claims.get("email_verified") is True


def account_to_connect(email):
    """The one account at `email` that may be connected, or None.

    This site's half of the evidence: allauth's confirmation of the email,
    an `EmailAddress` row marked verified, on the account that holds it.
    """
    holders = list(User.objects.filter(email__iexact=email)[:2])
    if len(holders) != 1:
        return None
    [account] = holders
    if not EmailAddress.objects.filter(user=account, email__iexact=email, verified=True).exists():
        return None
    return account


def offer(request, sociallogin):
    """Stop the sign-in and ask, when the arrival may be connected to an account.

    allauth calls this through `SocialAccountAdapter.pre_social_login`, before
    it decides between signing somebody in and signing them up. An Ibercivis
    account this site has already seen is not asked: it signs in as before.
    """
    if (
        sociallogin.account.provider != settings.IBERCIVIS_ACCOUNT_PROVIDER
        or not connects_existing_accounts()
        or sociallogin.is_existing
        or request.user.is_authenticated
    ):
        return
    claims = sociallogin.account.extra_data.get("id_token") or {}
    if not vouched_for(claims):
        return
    account = account_to_connect(claims["email"])
    if account is None:
        return
    request.session[PENDING] = {
        "sociallogin": sociallogin.serialize(),
        "account": account.pk,
        "email": account.email,
        "wording": WORDING_VERSION,
        "asked_at": now(),
    }
    setattr(request, ASKED_NOW, True)
    raise ImmediateHttpResponse(redirect("ibercivis_connect_existing_account"))


def question(request):
    """The question in this session, whether or not it can still be answered."""
    return request.session.get(PENDING)


def answerable(asked):
    """Whether the question was asked less than `ANSWER_WITHIN` seconds ago."""
    return now() - asked.get("asked_at", 0) <= ANSWER_WITHIN


def pending(request):
    """The question waiting in this session, if it can still be answered."""
    asked = question(request)
    if not asked or not answerable(asked):
        return None
    return asked


def keep_sign_out_url(request, sign_out_url):
    """Keep, with the question, the address that signs out of the service.

    The callback builds it and keeps it only for a session that is signed in
    when the callback is done. Somebody being asked is not signed in yet, so
    it waits here until they accept. Only the callback that asked the question
    keeps its address with it: any other callback in the same session belongs
    to another sign-in, and its ID token is not this question's.
    """
    asked = request.session.get(PENDING)
    if asked and getattr(request, ASKED_NOW, False):
        asked["sign_out_url"] = sign_out_url
        request.session.modified = True
