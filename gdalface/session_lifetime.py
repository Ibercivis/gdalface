"""
A browser stays signed in for `SESSION_COOKIE_AGE` from signing in, and no longer.

The setting alone does not hold that. Django counts a session's expiry from
the last time the session was written, so every view that stores something in
it moves the end further away. allauth's password form makes it worse: it sets
the expiry itself, after signing in, to a number of seconds that is counted
the same way. A session used every few hours would never end.

So the end is written down once, when somebody signs in, and
`SessionLifetimeMiddleware` signs them out on the first request after it,
whatever has happened to the session's own expiry in the meantime. Every way
in goes through Django's `login()`, which is what sends `user_logged_in`: the
password form, an Ibercivis account, Google and the admin alike.
"""

from django.conf import settings
from django.contrib.auth import logout
from django.contrib.auth.signals import user_logged_in
from django.dispatch import receiver
from django.utils import timezone

# Where, in the session, the moment it stops being signed in is kept, as a
# Unix timestamp. Signing out empties the session, so it goes with the sign-in
# it belongs to.
SIGNED_IN_UNTIL = "signed_in_until"


def _now():
    return timezone.now().timestamp()


def _start_the_clock(session):
    session[SIGNED_IN_UNTIL] = _now() + settings.SESSION_COOKIE_AGE


@receiver(user_logged_in)
def record_when_the_sign_in_ends(sender, request, user, **kwargs):  # pylint: disable=unused-argument
    """Count `SESSION_COOKIE_AGE` from this sign-in."""
    _start_the_clock(request.session)


class SessionLifetimeMiddleware:  # pylint: disable=too-few-public-methods
    """Signs out a session whose sign-in has run its course.

    It needs `request.user`, so it comes after `AuthenticationMiddleware`.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated:
            until = request.session.get(SIGNED_IN_UNTIL)
            if until is None:
                # Signed in before this rule existed, so nobody wrote down
                # when. The clock starts at the first request it sees instead
                # of signing everybody out at once. Two weeks after this is
                # deployed no such session is left, and this only catches a
                # sign-in that somehow went round `login()`.
                _start_the_clock(request.session)
            elif _now() >= until:
                logout(request)
        return self.get_response(request)
