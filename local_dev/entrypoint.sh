#!/bin/sh
# Entrypoint of the local development image: compile the message catalogues,
# then run whatever the compose file asked for.
#
# Django reads `locale/<lang>/LC_MESSAGES/django.mo` and never the `django.po`
# beside it, and the repository tracks only the `.po` sources. With nothing
# compiled, every string the templates mark falls back to English however the
# browser asks -- including every language the repository already translates.
# `django-allauth` ships its own catalogues compiled inside the package, so
# its field labels and its messages translate regardless, and a page comes
# back in two languages at once.
#
# This cannot be a build step. `Dockerfile.local` installs the dependencies and
# copies no code: the application is the checkout, mounted over /app by both
# compose files. At build time there is no `locale/` to compile, and anything
# written at that path would be hidden by the mount.
#
# `flock` is for the web container and the worker, which share this image and
# that mount: they start together, and without it both compile into the same
# files at the same time.
set -e

# Docker clears the base image's CMD when an ENTRYPOINT is declared, so a
# bare `docker run` of this image would otherwise compile and exit 0.
: "${1:?no command given, and the compose file that starts this image gives one}"

flock locale python manage.py compilemessages

exec "$@"
