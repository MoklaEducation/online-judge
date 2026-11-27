from django.apps import AppConfig
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import DatabaseError
from django.utils.translation import gettext_lazy


class JudgeAppConfig(AppConfig):
    name = 'judge'
    verbose_name = gettext_lazy('Online Judge')

    def ready(self):
        from social_core.backends.utils import load_backends
        from social_core.exceptions import AuthConfigurationError
        from social_django.utils import load_strategy

        from judge.social_auth import OIDCAuth

        backend = load_backends(settings.AUTHENTICATION_BACKENDS).get('oidc')
        if backend is not None:
            if not issubclass(backend, OIDCAuth):
                raise ImproperlyConfigured('The oidc provider must use judge.social_auth.OIDCAuth or a subclass.')
            try:
                backend(load_strategy()).validate_configuration()
            except AuthConfigurationError as error:
                raise ImproperlyConfigured('SOCIAL_AUTH_OIDC_%s: %s' % (error.parameter, error)) from error

        # WARNING: AS THIS IS NOT A FUNCTIONAL PROGRAMMING LANGUAGE,
        #          OPERATIONS MAY HAVE SIDE EFFECTS.
        #          DO NOT REMOVE THINKING THE IMPORT IS UNUSED.
        # noinspection PyUnresolvedReferences
        from . import signals, jinja2  # noqa: F401, imported for side effects

        from judge.models import Language, Profile
        from django.contrib.auth.models import User

        try:
            lang = Language.get_default_language()
            for user in User.objects.filter(profile=None):
                # These poor profileless users
                profile = Profile(user=user, language=lang)
                profile.save()
        except DatabaseError:
            pass
