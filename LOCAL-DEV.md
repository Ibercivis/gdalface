# Running LostAtNight locally

A local instance with a small sample of data, using **no data from production**.

The environment itself is additive: `Dockerfile.local`, `docker-compose.local.yml`,
`gdalface/settings_local.py`, `local_dev/` and one management command. No file the production
deployment reads is changed by any of it.

Signing in with an Ibercivis account, further down, is not additive — it is a change to the site,
and it touches `gdalface/settings.py`, `requirements.txt`, the sign-in templates, the personal
area and the Spanish catalogue. That section says what it changes.

## Why there is no production data in here

The only personal data this application holds lives in three tables — `auth_user`,
`account_emailaddress` and `user_profile_userprofile`. Everything else (batches, images,
georeferencing attempts) is NASA imagery metadata and coordinates, and carries nothing about
anybody.

That split is what makes a production extract unnecessary rather than merely undesirable:

- **The realistic half can be rebuilt from the public source.** The photographs are ISS night
  frames from NASA's Gateway to Astronaut Photography of Earth. They are public domain and
  `eol.jsc.nasa.gov` serves the JPEGs without an API key, so the sample uses the real images with
  their real published coordinates.
- **The half that would have carried personal data is the half that is cheapest to invent.**
  Accounts exist here only as actors: somebody has to own a batch, and somebody has to have
  completed attempts so the rankings are not empty. Any five made-up people do that job as well as
  five real ones.

So there is nothing to anonymise, because nothing personal is copied in the first place. GDPR does
not come into it.

## What you need

Docker. Nothing else — Python 3.12, PostgreSQL 16, Redis and the GDAL binaries all live in the
containers.

## Start it

```bash
docker compose -f docker-compose.local.yml up -d --build
docker compose -f docker-compose.local.yml exec web python manage.py migrate
docker compose -f docker-compose.local.yml exec web python manage.py seed_local
```

Then open <http://localhost:8000/>. The caught-mail inbox is at <http://localhost:8025/>.

If something already holds port 8000, set `WEB_PORT` for every command in the session (and
`MAIL_UI_PORT` if 8025 is taken too):

```bash
export WEB_PORT=8010
docker compose -f docker-compose.local.yml up -d
```

## Languages

The site answers in the language the browser asks for, from the catalogues in `locale/` — eight of
them, Spanish included. A string missing from the catalogue for that language renders in English,
and no catalogue here is complete.

The catalogues are compiled when the container starts, so a `.po` you edit takes effect on the next
`restart` and not before.

## What the sample contains

`seed_local` creates, by default, 6 images, 3 volunteers and 18 attempts:

| | |
|---|---|
| **Images** | Real ISS night frames with city lights, over northern Spain, the sea off Andalusia and the Kantō region of Japan. Their `photoCenterPoint` and `spacecraftNadirPoint` are the coordinates NASA publishes for those frames. |
| **Batch** | One, of type `LIST`, owned by the invented researcher account. |
| **Attempts** | A third `DONE` (with control points and timings), a third `ASSIGNED`, a third `PENDING`, so the task page always has something to hand out. |
| **People** | One superuser, one batch owner, three volunteers — all invented, with profiles, countries and statistics that agree with their attempts. |

The frames are genuine *night* photographs, which matters: most of NASA's archive is daylight, and
a daylight frame is a useless sample for an application that georeferences city lights. They were
chosen by measuring the images, not by trusting their captions — `local_dev/find_night_frames.py`
is the script that applies the test (mostly black, with bright points in it) and can find more.

Options:

```bash
python manage.py seed_local --images 9 --volunteers 3 --replicas 5
python manage.py seed_local --no-download     # rows only, no JPEGs
python manage.py seed_local --reset           # remove what a previous run created
```

Re-running it is safe, and is how you refill the `PENDING` queue after draining it.

**What it does not create:** challenges, teams, diplomas, the review queue and the NASA photo
catalogue. Those pages render, empty, and the rankings show only what the seeded attempts add up
to. Signing in and reading a profile is what this environment is for; everything else is scenery,
and seeding it would mean inventing a plausible community rather than a handful of actors.

## Accounts

Every account's password is `devpass12345` (`--password` changes it). The addresses are on the
reserved `.invalid` domain, so none of them can reach a mailbox.

| Account | Role |
|---|---|
| `admin@lostatnight.invalid` | superuser, for `/admin/` |
| `researcher@lostatnight.invalid` | staff, owns the batch |
| `volunteer1@lostatnight.invalid` … `volunteer3@` | volunteers with contributions |

`ACCOUNT_EMAIL_VERIFICATION` stays `'mandatory'` as in production, so the seeded accounts are
given confirmed `EmailAddress` rows and can sign in at once.

## Mail

**No mail leaves the machine, and none of it reaches a real mailbox.** The flows themselves are
unchanged — sign-up really does demand a confirmation, password reset really does send a link — but
every message is caught by the `mailpit` container.

Open the inbox at **<http://localhost:8025/>** and click the link in the message. That is the whole
loop: sign up, open the inbox, confirm, sign in. Set `MAIL_UI_PORT` if 8025 is taken.

This matters beyond convenience. `ACCOUNT_EMAIL_VERIFICATION` is `'mandatory'`, so typing a real
address into a local sign-up form would, with a working mail backend, send a real person a real
message from a development machine. The catcher makes that impossible rather than unlikely.

If you run `manage.py` outside compose, `EMAIL_HOST` is unset and mail is printed to the console
instead, so nothing fails for want of an SMTP server. To read mail from the log that way:

```bash
docker compose -f docker-compose.local.yml logs -f web
```

## What `settings_local.py` changes, and why

| Override | Reason |
|---|---|
| `DEBUG`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS` | Serve on localhost. The last two default to that and are read from the environment, so another compose file can serve this site at a hostname of its own — see below. |
| `EMAIL_BACKEND` → SMTP to mailpit, else console | No AWS SES credentials locally, and no message should ever reach a real mailbox. |
| `STATICFILES_STORAGE` → plain | `ManifestStaticFilesStorage` needs a `collectstatic` manifest. |
| `STATICFILES_DIRS` → `[]` | `settings.py` lists `BASE_DIR/'static'`, which is not in the repository. |
| `SECRET_KEY` | A value local to that file. |
| `RQ_QUEUES[*]['HOST']` | Redis is a container, not `localhost`. |
| `CACHES['default']['LOCATION']` | The same reason, and not optional: the homepage, `/ranking/` and the metrics read through this cache, and all three answer 500 when it cannot be reached. |
| `TEMPLATES[0]['DIRS']` | See the first known issue below. |

## Served at a hostname instead of a port

`ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS` are read from the environment, as comma-separated
lists, and default to exactly what they were before: `localhost`, `127.0.0.1`, `0.0.0.0`, `web`,
`testserver`, and `http://localhost:8000`. `docker-compose.local.yml` sets neither, so nothing
above changes.

They exist because this site is also started by a second compose file, in
[`Ibercivis/citsci-federation`](https://github.com/Ibercivis/citsci-federation). That one runs this
application together with the other Ibercivis citizen science applications and a shared sign-in
service, behind one reverse proxy: every application is reached by a hostname of its own and
publishes no port on localhost, so that cookies, redirect URIs and CORS behave as they do in
production rather than only on a laptop. The reasoning lives in that repository's
[`docs/adr/`](https://github.com/Ibercivis/citsci-federation/tree/main/docs/adr). Nothing in this
repository depends on it, and none of it runs unless you start it.

## Signing in with an Ibercivis account

The site accepts a second way in: an account held by the sign-in service the Ibercivis citizen
science sites share, reached over OpenID Connect. `django-allauth` ships that provider, so the
whole hook is configuration in `gdalface/settings.py` — three values read from the environment:

| | |
|---|---|
| `IBERCIVIS_ACCOUNT_ISSUER` | the service's address |
| `IBERCIVIS_ACCOUNT_CLIENT_ID` | the name this site is registered there under |
| `IBERCIVIS_ACCOUNT_CLIENT_SECRET` | what authenticates this site when it exchanges the code |

**The stack in this file declares none of them, so no button appears here.** That is deliberate:
this stack starts the site on its own, and there is no sign-in service beside it to reach. The
composition in [`Ibercivis/citsci-federation`](https://github.com/Ibercivis/citsci-federation)
starts both, and that is where signing in this way is tried — its README says how.

What it changes in the site:

- **Local sign-up is closed.** `/accounts/signup/` no longer creates an account; it sends a
  newcomer to the Ibercivis button instead. Two adapters in `gdalface/adapters.py` do it, and both
  are needed: allauth's social adapter answers "may this person sign up?" by asking the account
  adapter, so closing the form without the second class would close the Ibercivis door with it.
- **Nothing about the accounts that already exist.** Email and password still sign in, address
  confirmation is still mandatory for them, password reset is untouched, and there is no date on
  which any of it stops working.
- **No address is confirmed twice, and none is confirmed here.**
  `SOCIALACCOUNT_EMAIL_VERIFICATION` is `'none'` in `gdalface/settings.py`: the site sends no
  confirmation of its own for an account arriving from a provider, which is right for Google,
  because Google has confirmed the address before it says so. The Ibercivis service answers the
  same question in `email_verified`, and when it answers no, the account is still created and
  signed in on an address nobody checked. allauth offers no per-provider override of that setting,
  so holding the Ibercivis door to the stricter rule would take code in
  `gdalface/adapters.py`; it is not written, and the case in
  `gdalface/tests_ibercivis_account.py` says plainly what the site does today.
- **The personal area shows the identifier** the Ibercivis account is known by. It is the same
  string on every Ibercivis site, which is the point of it, and it is the only thing the site
  stores about the account: nothing says which Google, ORCID or password the person used.
- An account created this way has **no password on this site** to recover or to lose.
- **Signing out ends the Ibercivis session too**, or the next press of the Ibercivis button, here or
  at another Ibercivis site, would sign whoever is at the keyboard straight back in. The service
  signs out without asking only when handed the ID token it issued, and allauth keeps none, so
  `gdalface/urls.py` answers the sign-in callback ahead of allauth with a view in
  `gdalface/adapters.py` that keeps it. A session that kept no token, a password sign-in among
  them, signs out of this site alone. Deleting the account signs out the same way.
- **A browser stays signed in for 10 hours from signing in, however it signed in.** At Django's
  default of two weeks, somebody who leaves a shared computer without signing out would stay signed
  in here that long, whenever the Ibercivis account let go. `SESSION_COOKIE_AGE` holds the 10 hours,
  and `gdalface/session_lifetime.py` says why the setting alone is not enough. "Remember me" keeps
  the browser signed in across restarts, still within those 10 hours. A session already open when
  this is deployed gets its 10 hours from its next request, so nobody is signed out on the spot. An
  anonymous visitor's session ends after 10 idle hours too, so the tutorial log
  (`TutorialEvent.session_key`) sees a visitor who returns the next day as a new one.
- **An address already in use here gets no second account, and no first one either.** An address
  is one account on this site, so somebody who already signs in with a password cannot arrive at
  the same address from Ibercivis and be handed a second one: nobody is signed in, nothing is
  created, and allauth writes to the address itself — the only party entitled to know it exists —
  rather than saying so on screen. `/accounts/signup/` says this, and a case pins it. With
  `IBERCIVIS_ACCOUNT_ONLY` on, the person is asked first: see the next section.

  This is the one place where the Ibercivis provider is configured away from the site's own
  default. `SOCIALACCOUNT_EMAIL_AUTHENTICATION` is `True` here: an address a provider affirms,
  already held by an account on this site, signs into that account — and allauth wipes that
  account's password when it does. That is the decision this site made for Google, which has
  worked that way for years, and nothing changes it. It is not extended to this provider:
  `'email_authentication': False` sits in the provider's own `settings` block, which allauth reads
  before the global one. An account that already exists here joins an Ibercivis account only
  when its owner accepts, on the page in the next section.
- **Nothing anonymous changes.** Measured on 19 November 2026 against `main`'s latest commit:
  `/`, `/gettask`, `/contact`, `/ranking/`, `GET /api/v1/image/` and `GET /api/v1/geoattempt/`
  answer without an account, `/api/v1/geoattempts-calendar/` answers 403 as it always did, and
  `/user-profile/` still answers 302 to the sign-in pages.
- **Nothing outside the web registered an account before this change, and nothing does now.**
  `api/v1/` is the georeferencing surface only: `georeferencing/urls.py` carries no registration
  route and no token endpoint, and no `dj-rest-auth` or equivalent is installed. So closing the
  form closes the only door there was.

### Connecting an account the site already holds

Built, and **off** unless `IBERCIVIS_ACCOUNT_ONLY` is set. That setting is the one for the day this
site's own sign-in closes, with the same name on every Ibercivis site. Today it turns on only this
offer. The password form, Google, the password reset and the sign-up page will read it when their
closure is built. Until then, the sign-up page still says that an Ibercivis account cannot sign in
to an account already here.
`gdalface/existing_account.py` is the code.

With the setting on, somebody who arrives from Ibercivis with the email of an account here is not
refused at once. The site sends them to `/accounts/ibercivis/connect/`, which asks whether to
connect that account to their Ibercivis account.

- **Accepting** connects the two and signs in to the account that was already here. Nothing about
  the account changes, so its profile, its georeferencing and its statistics stay where they were,
  and so does its password. The acceptance is a row in `IbercivisAccountConnection`, with the
  version of the text that was shown.
- **Declining** writes nothing. The visitor is not signed in, and no second account is made.

The site asks only when all of these hold:

- the Ibercivis ID token says that the service confirmed the email;
- this site confirmed it too: allauth's `EmailAddress` row for it is verified;
- exactly one account holds it, in `auth_user` and in `EmailAddress`, in any letter case;
- that account is active, and not connected to another Ibercivis account.

Anything else is refused as before. An email this site never confirmed is refused too, with the
setting on or off. The page is the only way an Ibercivis account joins an account here, and once
joined it stays: nobody removes it themselves. The page's text is a placeholder
until the wording the Ibercivis sites share is agreed.

**It is meant to be switched on the day this site's own sign-in closes**, which is one date for
every Ibercivis site. Do not switch it on in production before then. This stack has no sign-in
service, so to try the page, set `IBERCIVIS_ACCOUNT_ONLY=true` where the site runs beside one, and
arrive from Ibercivis with the email of an account here.

The cases are in `gdalface/tests_ibercivis_account.py`, `gdalface/tests_existing_account.py`,
`gdalface/tests_session_lifetime.py`, `user_profile/tests.py` and
`gdalface/tests_signup_page_in_spanish.py`:

```bash
docker compose -f docker-compose.local.yml exec web python manage.py test
```

They talk to no network and need no sign-in service, so they run in this stack as they stand.

## Known issues in the application, found while setting this up

These are pre-existing and reproduce on a fresh clone of `main`. None of them is caused by this
setup. The first is fixed here; the second the local environment works around; the rest stand.

1. **A challenge page and `/contact` returned 500 on any fresh clone — fixed on this branch.**
   Both templates included `_google_analytics.html`, a path `.gitignore` excludes;
   `frontend/templatetags/optional_includes.py` says why, and they now go through
   `{% include_if_present %}` instead. That was every error the CI suite reported.

   **Nothing on the serving host changes and there is nothing to reconcile there** — the ignored
   path is neither added nor moved. A committed stand-in was the other way to go and it is the
   wrong one: `BASE_DIR / 'templates'` is searched before an app's own directory, so a tracked copy
   would shadow the real snippet and switch the site's analytics off on the next deploy.

2. **`NASA_API_KEY` has no default**, so four of the application's own tests in
   `georeferencing/test_import_task_list.py` error out where the variable is unset. They build the
   cache directory they read and make no request, so `docker-compose.local.yml` and
   `.github/workflows/django.yml` both hand them a placeholder. The catalogue commands
   (`fetch_nasa_cache`, `enrich_images`, `import_task_list`) do make real requests and need a real
   key.

3. **On `main`, the Django CI workflow still fails before it runs anything.** Two causes, either
   of which is enough: it asks for `actions/cache@v2`, which GitHub has closed down and fails any
   run that requests, and it passes `${{ matrix.python-version }}` to `actions/setup-python`
   without declaring a matrix. The job dies in "Set up job", so neither `pylint` nor the test suite
   has ever run on `main`. Both are fixed on this branch, where the workflow also installs
   `gettext` and the gdal binaries, runs `collectstatic` — `settings.py` serves static files
   through `ManifestStaticFilesStorage`, which 500s every template until the manifest exists — and
   `compilemessages`. It is green there, `pylint` and the suite both.

4. **The `PENDING` queue drains as you work.** Handing a task out moves it off `PENDING`, so a
   short sample runs out sooner than you expect. Re-run `seed_local` to refill it, or seed with
   `--replicas 5` as production does.

5. **`drf-yasg` 1.21.7 imports `pkg_resources`**, which pip no longer installs by default on Python
   3.12. `Dockerfile.local` asks for `setuptools<81` explicitly. A production venv created before
   this change still has it, so the matching deployment has not noticed yet.

6. **No page declares the language it is served in.** A template either hardcodes
   `<html lang="en">`, whatever the browser asked for, or writes `{{ LANGUAGE_CODE }}`, which
   renders empty because the `i18n` context processor is not in `TEMPLATES`. The sign-in pages are
   left as they are: correcting one page is a new inconsistency, and correcting them all is one
   change across the whole template tree.

## Limits of the local instance

- **The map's base and overlay tiles are fetched from the internet** — Esri World Dark Gray as the
  basemap, the VIIRS night-lights layer from `lostatnight.org` and NASA's Black Marble from GIBS.
  All three answer fine from a laptop, so the map works, but the instance is not fully offline.
- **Georeferencing a task end to end** runs `gdal_translate` and `gdalwarp`, which are in the
  image, but has not been exercised here beyond the task page rendering.
- **The batch-creation flow through the UI needs a `NASA_API_KEY`**, because it searches NASA's
  metadata API, which does require a key. `seed_local` sidesteps it: the static image files need no
  key, and the coordinates are baked into the command.
