"""
allauth adapters.

The site has two ways in and they answer the question "may this person create an
account here?" differently, which is the first reason these classes exist.
`gdalface/settings.py` names both.

The second is signing out. Somebody who arrived with an Ibercivis account also
holds a session at the Ibercivis sign-in service, and signing out here has to
end that one too, or the next press of the Ibercivis button signs whoever is at
the keyboard straight back in. allauth signs in through OpenID Connect but has
nothing for signing out of the provider, so `ProviderSignOutKeepingAdapter` and
`openid_connect_callback` do it.

The third is an arrival from Ibercivis at the email of an account this site
already holds, which can be asked whether to connect the two:
`SocialAccountAdapter.pre_social_login` and `connect_existing_account`. What
they ask, and when, is in `gdalface/existing_account.py`.
"""

from urllib.parse import urlencode

from allauth.account.adapter import DefaultAccountAdapter
from allauth.core.exceptions import ImmediateHttpResponse
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from allauth.socialaccount.helpers import complete_social_login
from allauth.socialaccount.models import SocialApp
from allauth.socialaccount.providers.base import AuthProcess
from allauth.socialaccount.providers.oauth2.views import OAuth2CallbackView
from allauth.socialaccount.providers.openid_connect.views import (
    OpenIDConnectOAuth2Adapter,
)
from allauth.utils import build_absolute_uri
from django.conf import settings
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from gdalface import existing_account

# Where, in the session, the address that signs the person out of the provider
# they arrived from is kept. Signing out here empties the session, so it lasts
# exactly as long as the sign-in it belongs to.
PROVIDER_SIGN_OUT_URL = "provider_sign_out_url"


class AccountAdapter(DefaultAccountAdapter):
    """Email-and-password sign-in, with sign-up closed.

    Accounts that already exist keep signing in with their password, and
    nothing about that flow changes: the password form, the mandatory address
    confirmation and the password reset all behave as they always did.

    What is closed is the creation of *new* local accounts. Somebody arriving
    for the first time signs in with an Ibercivis account instead, which is the
    point of serving this site alongside the other Ibercivis citizen science
    sites: one account for all of them rather than one more password here.
    """

    def is_open_for_signup(self, request):
        """No: the sign-up form creates nothing."""
        return False

    def get_logout_redirect_url(self, request):
        """The provider's sign-out, when the person arrived from one.

        allauth asks this before it empties the session, which is why the
        address is still there to read. A session that kept none, a password
        sign-in among them, goes home as it always did.
        """
        return request.session.get(PROVIDER_SIGN_OUT_URL) or super().get_logout_redirect_url(
            request
        )


class SocialAccountAdapter(DefaultSocialAccountAdapter):
    """Signing in with an Ibercivis account, which does create accounts.

    allauth's own social adapter answers `is_open_for_signup` by asking the
    account adapter above, which says no. Without this class, closing the local
    sign-up form would also close the one way in that remains, and the site
    would accept nobody new at all.

    It also asks first, before it connects an Ibercivis account to an account
    this site already has. That page is the only way to connect the two, and
    nobody can remove the connection afterwards.
    """

    def is_open_for_signup(self, request, sociallogin):
        """Yes: arriving from Ibercivis is how an account is made now."""
        return True

    def pre_social_login(self, request, sociallogin):
        """Ask first, when the arrival is at the email of an account here.

        `gdalface/existing_account.py` says when it asks. Otherwise allauth
        goes on as it always did.
        """
        if (
            sociallogin.account.provider == settings.IBERCIVIS_ACCOUNT_PROVIDER
            and sociallogin.state.get("process") == AuthProcess.CONNECT
        ):
            # The page in `gdalface/existing_account.py` is the one way an
            # Ibercivis account joins an account here, so this connects
            # nothing and goes home.
            raise ImmediateHttpResponse(redirect(settings.LOGIN_REDIRECT_URL))
        existing_account.offer(request, sociallogin)

    def validate_disconnect(self, account, accounts):
        """An Ibercivis account, once connected, stays connected.

        An account that arrived from Ibercivis has no other way in, and one
        connected on the page was connected for good.
        """
        if account.provider == settings.IBERCIVIS_ACCOUNT_PROVIDER:
            raise ValidationError(_("An Ibercivis account cannot be removed here."))
        super().validate_disconnect(account, accounts)


class ProviderSignOutKeepingAdapter(OpenIDConnectOAuth2Adapter):
    """allauth's OpenID Connect sign-in, plus what signing out will need.

    Ending the session at the provider without its "Do you want to log out?"
    page takes the ID token it issued, sent back as `id_token_hint`, and
    allauth keeps only the claims it decoded from it. The token itself exists
    for the length of `complete_login`, so it is read there.

    The whole address is built now, from the discovery document the sign-in
    has already fetched. Signing out then asks the provider nothing, so a
    provider that cannot be reached cannot keep anybody signed in here.
    """

    sign_out_url = None

    def complete_login(self, request, app, token, **kwargs):
        # Only a token allauth has just accepted is kept: it raises on one it
        # refuses, and nothing below runs.
        login = super().complete_login(request, app, token, **kwargs)
        id_token = kwargs["response"].get("id_token")
        end_session = self.openid_config.get("end_session_endpoint")
        if id_token and end_session:
            # The provider admits one address to return to, the site's own,
            # and compares it as a string: the root with no trailing slash.
            # It is built the way the callback address is, which the
            # provider already accepts.
            site = build_absolute_uri(request, "/", self.redirect_uri_protocol).rstrip("/")
            self.sign_out_url = f"{end_session}?" + urlencode(
                {"id_token_hint": id_token, "post_logout_redirect_uri": site}
            )
        return login


def openid_connect_callback(request, provider_id):
    """allauth's callback, with the adapter above in place of its own.

    allauth builds its adapter inside its own view, so the only way to use
    another is to answer the callback address first: `gdalface/urls.py` routes
    it here.

    The sign-out address is kept only for an ID token allauth accepted. If
    somebody is signed in when the callback is done, the address goes in the
    session. That person may be one who was already signed in here and whose
    Ibercivis sign-in was then turned away; the session at the service still
    exists, so their sign-out ends it too. If nobody is signed in because the
    site asks whether to connect an existing account, the address waits with
    that question until the person accepts.
    """
    adapter = ProviderSignOutKeepingAdapter(request, provider_id)
    try:
        response = OAuth2CallbackView.adapter_view(adapter)(request)
    except SocialApp.DoesNotExist as unknown:
        # What allauth's own callback answers for a provider nobody configured.
        raise Http404 from unknown
    if adapter.sign_out_url and request.user.is_authenticated:
        request.session[PROVIDER_SIGN_OUT_URL] = adapter.sign_out_url
    elif adapter.sign_out_url:
        existing_account.keep_sign_out_url(request, adapter.sign_out_url)
    return response


@never_cache
@require_http_methods(["GET", "POST"])
def connect_existing_account(request):
    """The page that asks whether to connect the account this site holds at
    the email somebody arrived from Ibercivis with.

    The browser keeps no copy of it, because it shows that email. A session
    that signed in since the question was asked, or a site that turned the
    setting off since, is not shown it: the question is dropped instead.
    """
    if request.method == "GET":
        asked = existing_account.pending(request)
        if (
            asked is None
            or request.user.is_authenticated
            or not existing_account.connects_existing_accounts()
        ):
            existing_account.forget(request)
            return redirect("account_login")
        return render(
            request,
            "account/connect_existing_account.html",
            {
                "email": asked["email"],
                "wording": asked["wording"],
                "question": asked["question"],
            },
        )
    # Answered too late is still an answer, and `connect` refuses it, so the
    # page can say that nothing was connected.
    asked = existing_account.question(request)
    existing_account.forget(request)
    if asked is None:
        return redirect("account_login")
    if request.POST.get("answer") != "accept":
        return render(
            request,
            "account/connect_existing_account.html",
            {"outcome": existing_account.DECLINED},
        )
    sociallogin = existing_account.connect(
        request, asked, request.POST.get("wording"), request.POST.get("question")
    )
    if sociallogin is None:
        return render(
            request,
            "account/connect_existing_account.html",
            {"outcome": existing_account.NOT_CONNECTED},
        )
    # The account is connected now, so allauth finds it and signs in to it as
    # it does for any Ibercivis account it has seen before.
    response = complete_social_login(request, sociallogin)
    if asked.get("sign_out_url") and request.user.is_authenticated:
        request.session[PROVIDER_SIGN_OUT_URL] = asked["sign_out_url"]
    return response
