import re
from html.parser import HTMLParser
from time import time
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.apps import apps
from django.contrib.auth import authenticate
from django.contrib.auth.models import AnonymousUser, Group, Permission, User
from django.contrib.sessions.backends.cached_db import SessionStore
from django.core.exceptions import ImproperlyConfigured
from django.http import HttpResponse
from django.test import Client, RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from social_core.exceptions import AuthConfigurationError, AuthPolicyError, AuthResponseError, AuthSessionError
from social_django.models import DjangoStorage, Partial, UserSocialAuth
from social_django.strategy import DjangoStrategy

from judge.forms import CustomAuthenticationForm
from judge.models import Language, Profile
from judge.social_auth import OIDCAuth

ISSUER = 'https://login.example.test/realms/school'
CLIENT_ID = 'judge-web'
ACCESS_ROLE = 'login'
OIDC_SETTINGS = {
    'AUTHENTICATION_BACKENDS': ['judge.social_auth.OIDCAuth', 'django.contrib.auth.backends.ModelBackend'],
    'SOCIAL_AUTH_OIDC_OIDC_ENDPOINT': ISSUER,
    'SOCIAL_AUTH_OIDC_KEY': CLIENT_ID,
    'SOCIAL_AUTH_OIDC_SECRET': 'test-only',
    'SOCIAL_AUTH_OIDC_ACCESS_ROLE': ACCESS_ROLE,
}


class AlternateOIDCAuth(OIDCAuth):
    pass


class _FormInputs(HTMLParser):
    def __init__(self):
        super().__init__()
        self.values = {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'input' and 'name' in attrs:
            self.values[attrs['name']] = attrs.get('value', '')


@override_settings(**OIDC_SETTINGS)
class OIDCConfigurationTests(SimpleTestCase):
    def test_enabled_backend_fails_at_startup_without_required_settings(self):
        for key in ('OIDC_ENDPOINT', 'KEY', 'SECRET', 'ACCESS_ROLE'):
            setting = 'SOCIAL_AUTH_OIDC_' + key
            with self.subTest(setting=setting), override_settings(**{setting: None}):
                with patch.object(OIDCAuth, 'oidc_config') as discovery:
                    with self.assertRaises(ImproperlyConfigured) as error:
                        apps.get_app_config('judge').ready()
                    self.assertIn(setting, str(error.exception))
                    self.assertNotIn(OIDC_SETTINGS['SOCIAL_AUTH_OIDC_SECRET'], str(error.exception))
                    discovery.assert_not_called()

    def test_invalid_or_unsafe_settings_fail_at_startup(self):
        invalid = (
            ('OIDC_ENDPOINT', 'http://login.example.test'),
            ('OIDC_ENDPOINT', 'not-a-url'),
            ('OIDC_ENDPOINT', ISSUER + '/'),
            ('OIDC_ENDPOINT', ISSUER + '?other=realm'),
            ('OIDC_ENDPOINT', 'https://user:password@login.example.test/realms/school'),
            ('ID_TOKEN_ISSUER', 'https://login.example.test/realms/other'),
            ('ID_KEY', 'email'),
            ('USE_PKCE', False),
            ('PKCE_CODE_CHALLENGE_METHOD', 'plain'),
            ('VERIFY_SSL', False),
            ('JWT_DECODE_OPTIONS', {'verify_signature': False}),
        )
        for key, value in invalid:
            with self.subTest(setting=key), override_settings(**{'SOCIAL_AUTH_OIDC_' + key: value}):
                with self.assertRaises(ImproperlyConfigured):
                    apps.get_app_config('judge').ready()

    def test_login_option_uses_provider_name_and_runtime_label(self):
        with override_settings(
            AUTHENTICATION_BACKENDS=[
                'judge.tests.test_oidc.AlternateOIDCAuth', 'django.contrib.auth.backends.ModelBackend',
            ],
            SOCIAL_AUTH_OIDC_TITLE='School sign-in',
        ):
            form = CustomAuthenticationForm()
            self.assertTrue(form.has_oidc_auth)
            self.assertEqual(form.oidc_title, 'School sign-in')
        with override_settings(AUTHENTICATION_BACKENDS=['django.contrib.auth.backends.ModelBackend']):
            self.assertFalse(CustomAuthenticationForm().has_oidc_auth)
        with override_settings(SOCIAL_AUTH_OIDC_SECRET=None):
            self.assertFalse(CustomAuthenticationForm().has_oidc_auth)

    def test_plain_protocol_backend_cannot_bypass_application_policy(self):
        with override_settings(AUTHENTICATION_BACKENDS=['social_core.backends.open_id_connect.OpenIdConnectAuth']):
            with self.assertRaises(ImproperlyConfigured):
                apps.get_app_config('judge').ready()


@override_settings(**OIDC_SETTINGS)
class OIDCLoginTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.language = Language.get_python3()

    def setUp(self):
        self.request = RequestFactory().get('/complete/oidc/')
        self.request.user = AnonymousUser()
        self.request.session = SessionStore()
        self.backend = self.backend_for(self.request)
        self.claims = {
            'iss': ISSUER,
            'sub': 'pilot-subject',
            'aud': CLIENT_ID,
            'exp': int(time()) + 300,
            'resource_access': {CLIENT_ID: {'roles': [ACCESS_ROLE]}},
        }
        self.backend.id_token = self.claims
        self.response = {
            'sub': 'pilot-subject',
            'preferred_username': 'pilot',
            'email': 'pilot@example.invalid',
            'email_verified': True,
            'access_token': 'test-access-token',
            'refresh_token': 'test-refresh-token',
            'id_token': 'test-id-token',
        }

    def backend_for(self, request):
        return OIDCAuth(DjangoStrategy(DjangoStorage, request), redirect_uri='/complete/oidc/')

    def test_login_button_starts_oidc_with_csrf_protected_post(self):
        client = Client(enforce_csrf_checks=True)
        next_url = '/problems/'
        page = client.get(reverse('auth_login'), {'next': next_url})
        self.assertEqual(page.status_code, 200)
        begin = reverse('social:begin', args=['oidc'])
        form = re.search(r'<form action="%s" method="post">(.*?)</form>' % re.escape(begin),
                         page.content.decode(), re.DOTALL)
        self.assertIsNotNone(form)
        inputs = _FormInputs()
        inputs.feed(form.group(1))
        self.assertTrue(inputs.values['csrfmiddlewaretoken'])
        self.assertEqual(inputs.values['next'], next_url)
        self.assertEqual(client.post(begin, {'next': next_url}).status_code, 403)
        discovery = {'authorization_endpoint': ISSUER + '/protocol/openid-connect/auth'}
        with patch.object(OIDCAuth, 'oidc_config', return_value=discovery):
            response = client.post(begin, inputs.values)
        self.assertEqual(response.status_code, 302)
        parameters = parse_qs(urlsplit(response.url).query)
        self.assertEqual(parameters['client_id'], [CLIENT_ID])
        self.assertEqual(parameters['code_challenge_method'], ['S256'])
        self.assertEqual(client.session['next'], next_url)

    def start(self, user=None):
        with patch('judge.social_auth.render', return_value=HttpResponse('onboarding')):
            return self.backend.strategy.authenticate(self.backend, response=self.response, user=user)

    def test_denied_claims_never_start_onboarding(self):
        invalid = (
            {},
            dict(self.claims, iss='https://login.example.test/realms/other'),
            dict(self.claims, sub=''),
            dict(self.claims, aud='other-client'),
            dict(self.claims, azp='other-client'),
            dict(self.claims, exp=time() - 1),
            dict(self.claims, exp=float('inf')),
            dict(self.claims, resource_access={'other-client': {'roles': [ACCESS_ROLE]}}),
            dict(self.claims, resource_access={CLIENT_ID: {'roles': ACCESS_ROLE}}),
        )
        for claims in invalid:
            with self.subTest(claims=claims):
                self.backend.id_token = claims
                with self.assertRaises(AuthPolicyError):
                    self.start()
                self.assertFalse(User.objects.exists())
                self.assertFalse(Profile.objects.exists())
                self.assertFalse(Partial.objects.exists())

    def test_userinfo_subject_is_required_and_matches(self):
        for response in ({}, {'sub': 'another-subject'}):
            with self.subTest(response=response), self.assertRaises(AuthResponseError):
                self.backend.validate_userinfo_sub(response)

    def test_email_requires_boolean_verification(self):
        for verified in (False, None, 'true'):
            with self.subTest(verified=verified):
                self.response['email_verified'] = verified
                with self.assertRaises(AuthPolicyError):
                    self.start()
                self.assertFalse(User.objects.exists())
        self.response['email'] = ''
        with self.assertRaises(AuthResponseError):
            self.start()

    def test_no_email_or_authenticated_account_linking(self):
        local = User.objects.create_user('pilot', email=self.response['email'], password='test-only',
                                         is_staff=True, is_superuser=True)
        with self.assertRaises(AuthSessionError):
            self.start(user=local)
        self.request.POST = {'username': 'pilot_new'}
        self.start()
        new = User.objects.get(username='pilot_new')
        self.assertNotEqual(new.pk, local.pk)
        self.assertFalse(new.has_usable_password())
        self.assertFalse(new.is_staff)
        self.assertFalse(new.is_superuser)
        self.assertFalse(new.groups.exists())
        self.assertFalse(new.user_permissions.exists())
        self.assertFalse(UserSocialAuth.objects.filter(user=local).exists())
        self.assertTrue(Profile.objects.filter(user=new).exists())

    def test_username_collision_is_still_rejected(self):
        User.objects.create_user('taken')
        self.request.POST = {'username': 'taken'}
        self.start()
        self.assertEqual(User.objects.count(), 1)
        self.assertFalse(Profile.objects.exists())
        self.assertFalse(UserSocialAuth.objects.exists())

    def test_repeat_login_preserves_curated_privileges_and_identity(self):
        self.claims['sub'] = 's' * 255
        self.response['sub'] = self.claims['sub']
        user = User.objects.create_user('curated', email='curated@example.invalid', is_staff=True)
        Profile.objects.create(user=user, language=self.language)
        group = Group.objects.create(name='curated-setters')
        permission = Permission.objects.get(codename='change_problem')
        group.permissions.add(permission)
        user.groups.add(group)
        user.user_permissions.add(permission)
        social = UserSocialAuth.objects.create(
            user=user, provider='oidc', uid=self.backend.get_user_id({}, self.response), id_key='iss+sub',
        )
        password = user.password
        result = self.start()
        user.refresh_from_db()
        social.refresh_from_db()
        self.assertEqual(result.pk, user.pk)
        self.assertEqual(user.username, 'curated')
        self.assertEqual(user.email, 'curated@example.invalid')
        self.assertEqual(user.password, password)
        self.assertTrue(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertEqual(list(user.groups.all()), [group])
        self.assertEqual(list(user.user_permissions.all()), [permission])
        self.assertEqual(social.extra_data, {'iss': ISSUER, 'sub': self.claims['sub']})
        self.backend.id_token = dict(self.claims, resource_access={})
        with self.assertRaises(AuthPolicyError):
            self.start()
        self.assertEqual(UserSocialAuth.objects.count(), 1)

    def test_same_subject_from_another_issuer_cannot_reuse_an_account(self):
        user = User.objects.create_user('curated', email=self.response['email'], is_staff=True)
        Profile.objects.create(user=user, language=self.language)
        old_uid = self.backend.get_user_id({}, self.response)
        UserSocialAuth.objects.create(user=user, provider='oidc', uid=old_uid, id_key='iss+sub')
        other_issuer = 'https://login.example.test/realms/another-school'
        with override_settings(SOCIAL_AUTH_OIDC_OIDC_ENDPOINT=other_issuer):
            self.backend = self.backend_for(self.request)
            self.backend.id_token = dict(self.claims, iss=other_issuer)
            with self.assertRaises(AuthSessionError):
                self.start(user=user)
            self.request.POST = {'username': 'other_school'}
            self.start()
            new = User.objects.get(username='other_school')
            self.assertNotEqual(new.pk, user.pk)
            self.assertFalse(new.is_staff)
            self.assertNotEqual(old_uid, self.backend.get_user_id({}, self.response))
        user.refresh_from_db()
        self.assertTrue(user.is_staff)

    def test_partial_resume_rechecks_expiry_before_username_and_profile_writes(self):
        for post in ({}, {'username': 'pilot_resume'}):
            with self.subTest(stage='profile' if post else 'username'):
                self.request.POST = post
                self.request.session = SessionStore()
                self.backend = self.backend_for(self.request)
                self.backend.id_token = self.claims
                self.start()
                partial = self.backend.strategy.partial_load(self.request.session['partial_pipeline_token'])
                self.assertNotIn('access_token', partial.kwargs['response'])
                self.assertNotIn('refresh_token', partial.kwargs['response'])
                self.assertNotIn('id_token', partial.kwargs['response'])
                counts = (User.objects.count(), Profile.objects.count(), UserSocialAuth.objects.count())
                resumed = self.backend_for(self.request)
                with patch('judge.social_auth.time', return_value=self.claims['exp'] + 1):
                    with self.assertRaises(AuthPolicyError):
                        resumed.continue_pipeline(partial)
                after = (User.objects.count(), Profile.objects.count(), UserSocialAuth.objects.count())
                self.assertEqual(counts, after)

    def test_partial_resume_rechecks_changed_issuer_client_and_role(self):
        self.claims['resource_access']['other-client'] = {'roles': [ACCESS_ROLE]}
        self.start()
        partial = self.backend.strategy.partial_load(self.request.session['partial_pipeline_token'])
        for key, value in (
            ('OIDC_ENDPOINT', 'https://login.example.test/realms/other'),
            ('KEY', 'other-client'),
            ('ACCESS_ROLE', 'other-role'),
        ):
            with self.subTest(setting=key), override_settings(**{'SOCIAL_AUTH_OIDC_' + key: value}):
                resumed = self.backend_for(self.request)
                with self.assertRaises(AuthPolicyError):
                    resumed.continue_pipeline(partial)
                self.assertFalse(User.objects.exists())
                self.assertFalse(Profile.objects.exists())

    def test_native_pkce_callback_and_local_recovery_remain_available(self):
        discovery = {'authorization_endpoint': ISSUER + '/protocol/openid-connect/auth'}
        with patch.object(self.backend, 'oidc_config', return_value=discovery):
            parameters = parse_qs(urlsplit(self.backend.auth_url()).query)
        self.assertEqual(parameters['client_id'], [CLIENT_ID])
        self.assertEqual(parameters['code_challenge_method'], ['S256'])
        self.assertTrue(parameters['code_challenge'][0])
        self.assertTrue(parameters['nonce'][0])
        self.assertEqual(reverse('social:complete', args=['oidc']), '/complete/oidc/')
        with override_settings(AUTHENTICATION_BACKENDS=['django.contrib.auth.backends.ModelBackend']):
            recovery = User.objects.create_user('local_recovery', password='test-only')
            self.assertEqual(authenticate(username='local_recovery', password='test-only'), recovery)
        with override_settings(SOCIAL_AUTH_OIDC_SECRET=None):
            with self.assertRaises(AuthConfigurationError):
                self.backend.auth_url()

    def test_valid_startup_configuration_does_not_fetch_discovery(self):
        with patch.object(OIDCAuth, 'oidc_config') as discovery:
            apps.get_app_config('judge').ready()
            discovery.assert_not_called()
