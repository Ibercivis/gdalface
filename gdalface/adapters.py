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
"""

from urllib.parse import urlencode

from allauth.account.adapter import DefaultAccountAdapter
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from allauth.socialaccount.models import SocialApp
from allauth.socialaccount.providers.oauth2.views import OAuth2CallbackView
from allauth.socialaccount.providers.openid_connect.views import (
    OpenIDConnectOAuth2Adapter,
)
from allauth.utils import build_absolute_uri
from django.http import Http404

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

    This class exists only to say so. allauth's own social adapter answers
    `is_open_for_signup` by asking the account adapter above, which says no —
    so without this, closing the local sign-up form would also close the one
    way in that remains, and the site would accept nobody new at all.
    """

    def is_open_for_signup(self, request, sociallogin):
        """Yes: arriving from Ibercivis is how an account is made now."""
        return True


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
    it here. The address is kept for an ID token allauth accepted, and only if
    somebody is signed in when the callback is done. That person may be one
    who was already signed in here and whose Ibercivis sign-in was then
    turned away; the session at the service still exists, so their sign-out
    ends it too.
    """
    adapter = ProviderSignOutKeepingAdapter(request, provider_id)
    try:
        response = OAuth2CallbackView.adapter_view(adapter)(request)
    except SocialApp.DoesNotExist as unknown:
        # What allauth's own callback answers for a provider nobody configured.
        raise Http404 from unknown
    if adapter.sign_out_url and request.user.is_authenticated:
        request.session[PROVIDER_SIGN_OUT_URL] = adapter.sign_out_url
    return response
