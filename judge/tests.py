from time import time
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import authenticate
from django.contrib.auth.models import AnonymousUser, Group, Permission, User
from django.contrib.sessions.backends.cached_db import SessionStore
from django.http import HttpResponse
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from social_core.exceptions import AuthConfigurationError, AuthPolicyError, AuthResponseError, AuthSessionError
from social_django.models import DjangoStorage, Partial, UserSocialAuth
from social_django.strategy import DjangoStrategy

from judge.forms import CustomAuthenticationForm
from judge.models import Language, Profile
from judge.social_auth import EducationDevOIDC


@override_settings(SOCIAL_AUTH_OIDC_KEY='code-dev-web', SOCIAL_AUTH_OIDC_SECRET='test-only')
class KeycloakLoginTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.language = Language.get_python3()

    def setUp(self):
        self.request = RequestFactory().get('/complete/oidc/')
        self.request.user = AnonymousUser()
        self.request.session = SessionStore()
        self.backend = self.backend_for(self.request)
        self.claims = {
            'iss': EducationDevOIDC.ID_TOKEN_ISSUER,
            'sub': 'pilot-subject',
            'aud': 'code-dev-web',
            'exp': int(time()) + 300,
            'resource_access': {'code-dev-web': {'roles': ['access']}},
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
        return EducationDevOIDC(DjangoStrategy(DjangoStorage, request), redirect_uri='/complete/oidc/')

    def start(self, user=None):
        with patch('judge.social_auth.render', return_value=HttpResponse('onboarding')):
            return self.backend.strategy.authenticate(self.backend, response=self.response, user=user)

    def test_denied_claims_never_start_onboarding(self):
        invalid = (
            {},
            dict(self.claims, iss='https://auth.home.arpa/realms/other'),
            dict(self.claims, sub=''),
            dict(self.claims, exp=time() - 1),
            dict(self.claims, exp=float('inf')),
            dict(self.claims, resource_access={'other-client': {'roles': ['access']}}),
            dict(self.claims, resource_access={'code-dev-web': {'roles': 'access'}}),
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
        user = User.objects.create_user('curated', email='curated@example.invalid', is_staff=True)
        Profile.objects.create(user=user, language=self.language)
        group = Group.objects.create(name='curated-setters')
        permission = Permission.objects.get(codename='change_problem')
        group.permissions.add(permission)
        user.groups.add(group)
        user.user_permissions.add(permission)
        social = UserSocialAuth.objects.create(user=user, provider='oidc', uid=self.claims['sub'], id_key='sub')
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
        self.assertEqual(social.extra_data, {'sub': self.claims['sub']})
        self.backend.id_token = dict(self.claims, resource_access={})
        with self.assertRaises(AuthPolicyError):
            self.start()
        self.assertEqual(UserSocialAuth.objects.count(), 1)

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

    def test_issuer_client_and_pkce_policy_cannot_be_reconfigured(self):
        for key, value in (
            ('OIDC_ENDPOINT', 'https://auth.home.arpa/realms/other'),
            ('ID_TOKEN_ISSUER', 'https://auth.home.arpa/realms/other'),
            ('KEY', 'other-client'),
            ('ID_KEY', 'email'),
            ('USE_PKCE', False),
            ('PKCE_CODE_CHALLENGE_METHOD', 'plain'),
            ('VERIFY_SSL', False),
            ('JWT_DECODE_OPTIONS', {'verify_signature': False}),
        ):
            with self.subTest(setting=key), override_settings(**{'SOCIAL_AUTH_OIDC_' + key: value}):
                with self.assertRaises(AuthConfigurationError):
                    self.backend.auth_url()

    def test_keycloak_login_is_optional_and_uses_native_pkce_callback(self):
        discovery = {
            'authorization_endpoint': EducationDevOIDC.OIDC_ENDPOINT + '/protocol/openid-connect/auth',
        }
        with patch.object(self.backend, 'oidc_config', return_value=discovery):
            parameters = parse_qs(urlsplit(self.backend.auth_url()).query)
        self.assertEqual(parameters['code_challenge_method'], ['S256'])
        self.assertTrue(parameters['code_challenge'][0])
        self.assertTrue(parameters['nonce'][0])
        self.assertEqual(reverse('social:complete', args=['oidc']), '/complete/oidc/')
        self.assertTrue(CustomAuthenticationForm().has_keycloak_auth)
        with override_settings(AUTHENTICATION_BACKENDS=['django.contrib.auth.backends.ModelBackend']):
            self.assertFalse(CustomAuthenticationForm().has_keycloak_auth)
        with override_settings(SOCIAL_AUTH_OIDC_SECRET=None):
            self.assertFalse(CustomAuthenticationForm().has_keycloak_auth)
            recovery = User.objects.create_user('local_recovery', password='test-only')
            self.assertEqual(authenticate(username='local_recovery', password='test-only'), recovery)
