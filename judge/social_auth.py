import math
import re
from operator import itemgetter
from time import time
from urllib.parse import quote

from django import forms
from django.contrib.auth.models import User
from django.http import HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from requests import HTTPError
from reversion import revisions
from social_core.backends.github import GithubOAuth2
from social_core.backends.open_id_connect import OpenIdConnectAuth
from social_core.exceptions import (AuthConfigurationError, AuthPolicyError, AuthResponseError,
                                    SocialAuthBaseException)
from social_core.pipeline.partial import partial
from social_django.middleware import SocialAuthExceptionMiddleware as OldSocialAuthExceptionMiddleware

from judge.forms import ProfileForm
from judge.models import Language, Profile


class EducationDevOIDC(OpenIdConnectAuth):
    name = 'oidc'
    title = 'Keycloak'
    OIDC_ENDPOINT = 'https://auth.home.arpa/realms/education-dev'
    ID_TOKEN_ISSUER = OIDC_ENDPOINT
    DEFAULT_USE_PKCE = True

    def validate_configuration(self):
        expected = {
            'OIDC_ENDPOINT': self.OIDC_ENDPOINT,
            'ID_TOKEN_ISSUER': self.ID_TOKEN_ISSUER,
            'KEY': 'code-dev-web',
            'ID_KEY': 'sub',
            'USE_PKCE': True,
            'PKCE_CODE_CHALLENGE_METHOD': 'S256',
            'VERIFY_SSL': True,
            'JWT_ALGORITHMS': ['RS256'],
            'JWT_DECODE_OPTIONS': {},
        }
        for name, value in expected.items():
            if self.setting(name, None if name == 'KEY' else value) != value:
                raise AuthConfigurationError(self, code='invalid_setting', parameter=name)
        secret = self.setting('SECRET')
        if not isinstance(secret, str) or not secret:
            raise AuthConfigurationError(self, code='missing_setting', parameter='SECRET')

    def auth_url(self):
        self.validate_configuration()
        return super().auth_url()

    def auth_complete(self, *args, **kwargs):
        self.validate_configuration()
        return super().auth_complete(*args, **kwargs)

    def pipeline(self, pipeline, pipeline_index=0, *args, **kwargs):
        self.validate_configuration()
        claims = self.id_token or {}
        expiry = claims.get('exp')
        resource_access = claims.get('resource_access')
        client = resource_access.get('code-dev-web') if isinstance(resource_access, dict) else None
        roles = client.get('roles') if isinstance(client, dict) else None
        if (claims.get('iss') != self.ID_TOKEN_ISSUER or
                not isinstance(claims.get('sub'), str) or not claims['sub'] or
                isinstance(expiry, bool) or not isinstance(expiry, (int, float)) or
                not math.isfinite(expiry) or expiry <= time() or
                not isinstance(roles, list) or 'access' not in roles):
            raise AuthPolicyError(self, 'Keycloak access is missing or expired. Restart login or contact an admin.',
                                  code='authentication_disallowed', stage='pipeline')
        if pipeline_index == 0:
            self._validate_unbound_authenticated_user(kwargs.get('user'), kwargs.get('response', {}))

        # The native backend restores validated claims before resumed pipelines.
        # Remove bearer credentials before any partial onboarding is stored.
        kwargs['response'] = {key: value for key, value in kwargs.get('response', {}).items()
                              if key not in ('access_token', 'refresh_token', 'id_token')}
        return super().pipeline(pipeline, pipeline_index, *args, **kwargs)

    def validate_userinfo_sub(self, userinfo):
        if not isinstance(userinfo, dict) or not userinfo.get('sub'):
            raise AuthResponseError(self, code='missing_claim', claim='sub', stage='user_info')
        return super().validate_userinfo_sub(userinfo)

    def extra_data(self, user, uid, response, details, pipeline_kwargs):
        return {'sub': uid}


class GitHubSecureEmailOAuth2(GithubOAuth2):
    name = 'github-secure'

    def user_data(self, access_token, *args, **kwargs):
        data = self._user_data(access_token)
        try:
            emails = self._user_data(access_token, '/emails')
        except (HTTPError, ValueError, TypeError):
            emails = []

        emails = [(e.get('email'), e.get('primary'), 0) for e in emails if isinstance(e, dict) and e.get('verified')]
        emails.sort(key=itemgetter(1), reverse=True)
        emails = list(map(itemgetter(0), emails))

        if emails:
            data['email'] = emails[0]
        else:
            data['email'] = None

        return data


def slugify_username(username, renotword=re.compile(r'[^\w]')):
    return renotword.sub('', username.replace('-', '_'))


def verify_email(backend, details, *args, **kwargs):
    if not details['email']:
        raise AuthResponseError(backend, code='profile_email_missing', claim='email', stage='pipeline')
    if isinstance(backend, EducationDevOIDC) and backend.get_email_verified(kwargs.get('response', {})) is not True:
        raise AuthPolicyError(backend, 'A verified email claim is required for Keycloak onboarding.',
                              code='authentication_disallowed', stage='pipeline')


class UsernameForm(forms.Form):
    username = forms.RegexField(regex=r'^\w+$', max_length=30, label='Username',
                                error_messages={'invalid': 'A username must contain letters, numbers, or underscores.'})

    def clean_username(self):
        if User.objects.filter(username=self.cleaned_data['username']).exists():
            raise forms.ValidationError('Sorry, the username is taken.')
        return self.cleaned_data['username']


@partial
def choose_username(backend, user, username=None, *args, **kwargs):
    if not user:
        request = backend.strategy.request
        if request.POST:
            form = UsernameForm(request.POST)
            if form.is_valid():
                return {'username': form.cleaned_data['username']}
        else:
            form = UsernameForm(initial={'username': username})
        return render(request, 'registration/username_select.html', {
            'title': 'Choose a username', 'form': form,
        })


@partial
def make_profile(backend, user, response, is_new=False, *args, **kwargs):
    if is_new:
        if not hasattr(user, 'profile'):
            profile = Profile(user=user)
            profile.language = Language.get_default_language()
            profile.save()
            form = ProfileForm(instance=profile, user=user)
        else:
            data = backend.strategy.request_data()
            form = ProfileForm(data, instance=user.profile, user=user)
            if form.is_valid():
                with revisions.create_revision(atomic=True):
                    form.save()
                    revisions.set_user(user)
                    revisions.set_comment('Updated on registration')
                    return
        return render(backend.strategy.request, 'registration/profile_creation.html', {
            'title': 'Create your profile', 'form': form,
        })


class SocialAuthExceptionMiddleware(OldSocialAuthExceptionMiddleware):
    def process_exception(self, request, exception):
        if isinstance(exception, SocialAuthBaseException):
            return HttpResponseRedirect('%s?message=%s' % (reverse('social_auth_error'),
                                                           quote(self.get_message(request, exception))))
