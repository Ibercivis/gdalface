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

import secrets
import time

from allauth.account.models import EmailAddress
from allauth.core.exceptions import ImmediateHttpResponse
from allauth.socialaccount.models import SocialAccount, SocialLogin
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.shortcuts import redirect
from django.utils.translation import gettext_lazy as _

from user_profile.models import IbercivisAccountConnection

User = get_user_model()

# What the sign-in page says after declining.
DECLINED = _(
    "Nothing has changed: you are not signed in, the account with that email "
    "address stays as it is, and no second account has been made."
)

# What it says when an answer can no longer connect the account.
NOT_CONNECTED = _(
    "The account could not be connected, and nothing has changed. Sign in "
    "with your Ibercivis account again to be asked again."
)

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

    This site's half of the evidence is allauth's confirmation of the email:
    an `EmailAddress` row marked verified, for that email, on the account
    that holds it. An email nobody confirmed here is refused, with the
    setting on or off.

    A stored email is the same as `email` only if `iexact` finds it and
    `lower()` agrees. `iexact` alone does not say so: PostgreSQL compares
    `UPPER` of both, which turns a few letters that are not ASCII into ASCII
    ones. `casefold()` does the same to one of them, and `lower()` alone does
    it to another that `UPPER` leaves as it is. The rows at another email are
    dropped before the rows are counted, so they do not count as holders.

    Both tables must then name the same single account. allauth keeps its own
    table unique, but not `auth_user`, so `A@` and `a@` can be two accounts
    there. An email two accounts hold connects neither: picking one would pick
    silently, so a person decides.

    The account must also be active, and not connected to another Ibercivis
    account already.
    """
    holders = [
        held
        for held in User.objects.filter(email__iexact=email)
        if held.email.lower() == email.lower()
    ]
    if len(holders) != 1:
        return None
    [account] = holders
    rows = [
        row
        for row in EmailAddress.objects.filter(email__iexact=email)
        if row.email.lower() == email.lower()
    ]
    if len(rows) != 1 or rows[0].user_id != account.pk or not rows[0].verified:
        return None
    if not account.is_active:
        return None
    if account.socialaccount_set.filter(provider=settings.IBERCIVIS_ACCOUNT_PROVIDER).exists():
        return None
    return account


def offer(request, sociallogin):
    """Stop the sign-in and ask, when the arrival may be connected to an account.

    allauth calls this through `SocialAccountAdapter.pre_social_login`, before
    it decides between signing somebody in and signing them up. An Ibercivis
    account this site has already seen is not asked: it signs in as before.

    Every Ibercivis arrival first drops a question an earlier one left
    unanswered in this session. Only the arrival that asks may be answered.
    """
    if sociallogin.account.provider != settings.IBERCIVIS_ACCOUNT_PROVIDER:
        return
    forget(request)
    if (
        not connects_existing_accounts()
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
        "question": secrets.token_urlsafe(16),
        "asked_at": now(),
    }
    setattr(request, ASKED_NOW, True)
    raise ImmediateHttpResponse(redirect("ibercivis_connect_existing_account"))


def question(request):
    """The question in this session, whether or not it can still be answered."""
    return request.session.get(PENDING)


def answerable(asked):
    """Whether the question was asked less than `ANSWER_WITHIN` seconds ago,
    with the text the page shows now.

    A deploy can change `WORDING_VERSION` while a question waits. The page
    would then show the new text, and the acceptance would record the old one.
    """
    return (
        now() - asked.get("asked_at", 0) <= ANSWER_WITHIN
        and asked.get("wording") == WORDING_VERSION
    )


def pending(request):
    """The question waiting in this session, if it can still be answered."""
    asked = question(request)
    if not asked or not answerable(asked):
        return None
    return asked


def forget(request):
    """Drop the question from the session, whatever the answer was."""
    request.session.pop(PENDING, None)


def connect(request, asked, wording, question):
    """Connect the account the question named, and record the acceptance.

    Returns the sign-in allauth was completing, for allauth to finish now
    that the account is connected, or None if it can no longer be connected.
    This site's half is held to its conditions again, under a lock on the
    account: while the page was open, the email may have changed hands or been
    unconfirmed. The sign-in service's half was read when the question was
    asked, the only time this site holds an ID token.

    `wording` is the version the visitor's answer came with. Any other version
    than the question's is not what they were shown.

    `question` is the value the page sent with the answer. A later Ibercivis
    sign-in in another tab replaces the question in the session. The first
    tab then sends the old value, and its answer connects nothing: it showed
    another email.
    """
    if (
        not connects_existing_accounts()
        or not answerable(asked)
        or wording != asked["wording"]
        or question != asked.get("question")
        or request.user.is_authenticated
    ):
        return None
    sociallogin = SocialLogin.deserialize(asked["sociallogin"])
    with transaction.atomic():
        account = User.objects.select_for_update().filter(pk=asked["account"]).first()
        if account is None:
            return None
        # A double click sends the same answer twice, and the first one has
        # connected the account. The second signs in to it, as the first did.
        if account.socialaccount_set.filter(
            provider=sociallogin.account.provider, uid=sociallogin.account.uid
        ).exists():
            return sociallogin
        if account_to_connect(asked["email"]) != account:
            return None
        # The lock is on the account, not on the Ibercivis identifier, so two
        # answers for one identifier to two accounts can both get this far.
        # The unique `(provider, uid)` on the table decides between them.
        try:
            with transaction.atomic():
                social_account = SocialAccount.objects.create(
                    user=account,
                    provider=sociallogin.account.provider,
                    uid=sociallogin.account.uid,
                    extra_data=sociallogin.account.extra_data,
                )
        except IntegrityError:
            return None
        IbercivisAccountConnection.objects.create(
            social_account=social_account, wording=asked["wording"]
        )
    return sociallogin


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
