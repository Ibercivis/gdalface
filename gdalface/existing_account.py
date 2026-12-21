"""
Connecting an account this site already holds to an Ibercivis account, on its
owner's first Ibercivis sign-in.

Off unless `IBERCIVIS_ACCOUNT_ONLY` is set. That setting is the one for the day
this site's own sign-in closes, and today it turns on only what this module
does: the password form, Google and the password reset do not read it yet.
"""

from django.conf import settings


def connects_existing_accounts():
    """Whether an arrival at an email an account here holds is asked to connect.

    The one place the setting is read, so that what it switches is in one place.
    """
    return settings.IBERCIVIS_ACCOUNT_ONLY
