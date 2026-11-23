import io
import json
from unittest.mock import patch

from django.conf import settings
from django.contrib.flatpages.models import FlatPage
from django.contrib.redirects.models import Redirect
from django.contrib.sites.models import Site
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from judge.models import NavigationBar


HOSTNAME = 'dev.cluster.home.arpa'
CONFIGURATION = {
    'schema_version': 1,
    'hostname': HOSTNAME,
    'navigation': [
        {'order': 10, 'key': 'problems', 'label': 'Problems', 'path': '/problems/',
         'regex': '^/problems(/|$)'},
        {'order': 20, 'key': 'submit', 'label': 'Submissions', 'path': '/submissions/',
         'regex': '^/submissions(/|$)'},
        {'order': 30, 'key': 'user', 'label': 'Users', 'path': '/users/',
         'regex': '^/users(/|$)'},
        {'order': 40, 'key': 'contest', 'label': 'Contests', 'path': '/contests/',
         'regex': '^/contests(/|$)'},
        {'order': 50, 'key': 'about', 'label': 'About', 'path': '/about/',
         'regex': '^/about(/|$)'},
    ],
    'about_page': {
        'url': '/about/',
        'title': 'About this DMOJ dev site',
        'content': 'Development data only.',
    },
}


class SyncSiteConfigurationTests(TestCase):
    def setUp(self):
        Site.objects.update_or_create(
            pk=settings.SITE_ID,
            defaults={'domain': 'example.com', 'name': 'example.com'},
        )
        Site.objects.clear_cache()

    def synchronize(self, payload=None):
        output = io.StringIO()
        with patch('sys.stdin', io.StringIO(json.dumps(payload or CONFIGURATION))):
            call_command('sync_site_configuration', stdout=output)
        return json.loads(output.getvalue())

    def test_synchronization_is_idempotent_and_preserves_unmanaged_records(self):
        NavigationBar.objects.create(
            order=90,
            key='custom',
            label='Custom',
            path='/custom/',
            regex='^/custom/$',
        )
        duplicate = Site.objects.create(domain=HOSTNAME, name=HOSTNAME)
        legacy_page = FlatPage.objects.create(url='/legacy/', title='Legacy', content='Keep me')
        legacy_page.sites.add(duplicate)
        redirect = Redirect.objects.create(site=duplicate, old_path='/old/', new_path='/new/')

        first_result = self.synchronize()
        second_result = self.synchronize()

        self.assertEqual(first_result['navigation_created'], 5)
        self.assertEqual(second_result['navigation_created'], 0)
        self.assertEqual(NavigationBar.objects.count(), 6)
        self.assertEqual(
            list(NavigationBar.objects.order_by('order').values_list('label', flat=True)),
            ['Problems', 'Submissions', 'Users', 'Contests', 'About', 'Custom'],
        )

        site = Site.objects.get_current()
        self.assertEqual(site.pk, settings.SITE_ID)
        self.assertEqual(site.domain, HOSTNAME)
        self.assertEqual(Site.objects.count(), 1)
        self.assertTrue(FlatPage.objects.filter(pk=legacy_page.pk, sites=site).exists())
        self.assertTrue(FlatPage.objects.filter(url='/about/', sites=site).exists())
        redirect.refresh_from_db()
        self.assertEqual(redirect.site_id, site.pk)

    def test_invalid_configuration_fails_before_writing(self):
        payload = json.loads(json.dumps(CONFIGURATION))
        payload['navigation'][0]['regex'] = '['

        with self.assertRaises(CommandError):
            self.synchronize(payload)

        self.assertEqual(NavigationBar.objects.count(), 0)
        self.assertFalse(FlatPage.objects.filter(url='/about/').exists())

    def test_synchronization_adopts_legacy_keys_without_duplicate_tabs(self):
        NavigationBar.objects.create(
            order=30,
            key='users',
            label='Users',
            path='/users/',
            regex='^/users(/|$)',
        )
        NavigationBar.objects.create(
            order=40,
            key='contests',
            label='Contests',
            path='/contests/',
            regex='^/contests(/|$)',
        )

        result = self.synchronize()

        self.assertEqual(result['navigation_created'], 3)
        self.assertEqual(NavigationBar.objects.count(), 5)
        self.assertEqual(
            set(NavigationBar.objects.values_list('key', flat=True)),
            {item['key'] for item in CONFIGURATION['navigation']},
        )
