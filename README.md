<h1 align="center">
  <img src="https://github.com/DMOJ/online-judge/blob/master/logo.png?raw=true" width="120px">
  <br>
  DMOJ: Modern Online Judge
</h1>
<p align="center">
  <a href="https://github.com/DMOJ/online-judge/actions?query=workflow%3Abuild">
    <img alt="Build Status" src="https://img.shields.io/github/actions/workflow/status/DMOJ/online-judge/build.yml?branch=master"/>
  </a>
  <a href="LICENSE.md">
    <img alt="License" src="https://img.shields.io/github/license/DMOJ/online-judge"/>
  </a>
  <a href="https://dmoj.ca/about/discord/">
    <img src="https://img.shields.io/discord/677340492651954177?color=%237289DA&label=Discord"/>
  </a>
</p>

A modern open-source online judge and contest platform system. It has been used to host thousands of competitions, including several national olympiads.

See it live at [dmoj.ca](https://dmoj.ca/)!

## Features

* [Support for over **60 language runtimes**](https://github.com/DMOJ/judge-server#supported-platforms-and-runtimes)
* Highly robust judging system:
   * Supports **interactive** and **signature-graded** tasks
   * Supports **runtime data generators** and **custom output validators**
   * Specifying **per-language resource limits**
   * Capable of scaling to hundreds of judging servers
* Extremely configurable contest system:
   * Supports ICPC/IOI/AtCoder/ECOO formats out-of-the-box
   * **System testing** supported
   * **Hidden scoreboards** and **virtual participation**
   * [Elo-MMR](https://arxiv.org/abs/2101.00400)-style **rating**
   * **Plagiarism detection** via [Stanford MOSS](https://theory.stanford.edu/~aiken/moss/)
   * Restricting contest access to particular organizations or users
* Rich problem statements, with support for **LaTeX math and diagrams**
   * Automatic **PDF generation** for easy distribution
   * Built-in support for **editorials**
* **Live updates** for submissions
* Internationalized site interface
* Home page blog and activity stream
* Fine-grained permission control for staff
* OAuth login with Google, Facebook, and Github
* Two-factor authentication support

## Installation

Check out the install documentation at [docs.dmoj.ca](https://docs.dmoj.ca/#/site/installation). Feel free to reach out to us on [Discord](https://dmoj.ca/about/discord/) if you have any questions.

### OIDC login

The source uses Django 5.2 LTS and social-auth's native OIDC backend. OIDC is
opt-in: enable `judge.social_auth.OIDCAuth` in the deployment's
`AUTHENTICATION_BACKENDS`, preserving `django.contrib.auth.backends.ModelBackend`
for recovery. Issuer, client ID, client access role and secret are required
runtime settings, with no deployment-specific defaults. For example, the
approved dev Keycloak deployment uses these nonsecret settings:

```python
SOCIAL_AUTH_OIDC_OIDC_ENDPOINT = 'https://auth.home.arpa/realms/education-dev'
SOCIAL_AUTH_OIDC_KEY = 'code-dev-web'
SOCIAL_AUTH_OIDC_ACCESS_ROLE = 'access'
SOCIAL_AUTH_OIDC_TITLE = 'Keycloak'
```

Deliver `SOCIAL_AUTH_OIDC_SECRET` through protected deployment configuration.
Missing or unsafe settings for an enabled backend stop Django startup, including
management commands, before the existing startup profile reconciliation. Issuer
must be an HTTPS URL without credentials, query, fragment or trailing slash.
The endpoint is also the expected ID-token issuer; a separately supplied
`SOCIAL_AUTH_OIDC_ID_TOKEN_ISSUER` must match it. Startup validation is local:
it does not prove provider reachability, CA trust or secret correctness.

The form detects the native `oidc` provider name, not a Python class name, and
uses `SOCIAL_AUTH_OIDC_TITLE` (default: "OpenID Connect") as its login label.
The OIDC button submits a CSRF-protected POST, as required by social-auth's
login-start view, and preserves the requested destination.
Existing social providers are unchanged and need not be configured.
The callback remains `/complete/oidc/`. Native code handles discovery, JWT
validation, state, nonce, PKCE S256 and trusted partial-pipeline restoration.
Application policy requires the signed ID token's
`resource_access[configured_client].roles` to contain the configured access role,
including repeat and resumed login. The provider/client must map this claim
into ID tokens. UserInfo must contain the same subject. Expired onboarding or a
changed issuer/client/role requires restarting login.

Links use a stable SHA-256 UID of the issuer/subject tuple, with `id_key=iss+sub`,
so the same subject in another realm cannot reuse an account. This hash is only
an identifier encoding for bounded native UID storage, not JWT validation.
Issuer and subject are retained in minimal extra data for review. Earlier
subject-only links are not automatically migrated or associated by email; any
existing-account linking still needs an explicit reviewed procedure.

An email and boolean `email_verified: true` claim are required. Synthetic dev
fixture addresses may be marked verified by the operator; this does not establish
real-user email ownership. SMTP and real-user enrollment remain outside the pilot.
OIDC never associates by email, username, or an unrelated authenticated local
account. New accounts retain username/Profile onboarding and have unusable
passwords and no staff/superuser privileges. Curated DMOJ grants survive login.
Reviewed linking of existing accounts is a separate, deferred procedure.

Bearer tokens are removed before partial onboarding storage. Completed links
retain only issuer and subject in extra data; partials temporarily retain native
validated claims. Local logout only clears the Django session. To also end
Keycloak SSO, use Keycloak's account-console logout; DMOJ does not implement
single logout or retain an ID token for it. Immediate revocation requires
removing Keycloak admission/ending its sessions **and** disabling the DMOJ user
and invalidating that user's Django sessions, including cached copies. Role
removal alone blocks subsequent authentication, not existing Django sessions.
The runtime owner must provide trusted home-CA HTTPS, the approved eight-hour
non-sliding session policy, and coordinated configuration/secret rollout before
enabling this provider.

OIDC tests live in `judge/tests/test_oidc.py`, with configuration and login cases
separated for extension. Run `python manage.py test judge.tests.test_oidc` with
the usual test database/cache configured; `python manage.py test judge.tests`
discovers the package and `python manage.py test judge` also checks the existing
application regressions. No live identity provider is required for these tests;
they are not wired into CI.

## Screenshots

### Sleek problem statements
Problems are written in Markdown, with LaTeX-enabled math and figures, as well as syntax highlighting. Problem statements can be saved to PDF for ease of distribution to contestants.

![](https://i.imgur.com/7KD7h5r.png)

### Submit in over 60 languages
Contestants may submit in over 60 programming languages with syntax highlighting. Problem authors can restrict problems to specific languages, and set language-specific resource limits.

![](https://i.imgur.com/8CjfHQb.png)

### Live submission status
Submission pages feature live updates, and submissions may be aborted by both submission authors and administrators. Compilation errors and warnings for a number of languages feature color highlighting.

![](https://i.imgur.com/Hom0U3R.png)

Global, per-problem, and per-contest submission lists are live-updating, and can be filtered by status and language.

![](https://i.imgur.com/rc7orzj.png)

### Extensible contest system
Contests feature an optional rating system, and can be configured to run in any timeframe. Users are also able to participate virtually after the contest ends. ICPC, IOI, AtCoder, and ECOO contest formats are supported out-of-the-box, and new formats can be added with custom code.

![](https://i.imgur.com/0V1fzZi.png)

Contests may be limited to particular organizations, or require access codes to join. Hidden scoreboards are supported. The contest system integrates with [Stanford MOSS](https://theory.stanford.edu/~aiken/moss/) to provide plagiarism checking.
Editorial support is built-in, and editorials are automatically published once a contest ends.

### Home page blog and activity stream

Announcements from administrators, ongoing contests, recent comments and new problems are easily accessible from the home page.

![](https://i.imgur.com/zpQAoDB.png)

### Internationalized interface
Use the site in whatever language you're most comfortable in &mdash; visit [translate.dmoj.ca](https://translate.dmoj.ca/) to check the translation status of your preferred language. Problem authors can provide statements in multiple languages, and DMOJ will display the most relevant one to a reader.

![](https://i.imgur.com/OeuI0o5.png)

### Highly featured administration interface
The DMOJ admin interface is highly versatile, and can be efficiently used for anything from managing users to authoring problem statements.

![](https://static.dmoj.ca/data/_other/readme/problem-admin.png)

![](https://static.dmoj.ca/data/_other/readme/admin-dashboard.png)

## Supported languages

Check out [**DMOJ/judge-server**](https://github.com/DMOJ/judge-server) for all 60+ supported languages and more judging backend details.

Supported languages include:
* C++ 11/14/17/20/23 (GCC and Clang)
* C 99/11/23
* Java 8/25
* Python 2/3
* PyPy 2/3
* Pascal
* Mono C#/F#/VB

## Mokla Forgejo PR checks

Trusted same-repository pull requests into `main` queue a test image build in
[lab Actions](https://git.home.arpa/MoklaEducation/lab/actions). The PR dispatch
check confirms queuing only; see the lab run for Zot publication and site smoke
test results. PR images are not promoted or deployed.
