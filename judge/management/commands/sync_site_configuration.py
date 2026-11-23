import json
import re
import sys

from django.contrib.flatpages.models import FlatPage
from django.contrib.redirects.models import Redirect
from django.contrib.sites.models import Site
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from judge.models import NavigationBar, validate_regex


class Command(BaseCommand):
    help = 'synchronize DMOJ site navigation and About page configuration from JSON on stdin'

    def handle(self, *args, **options):
        try:
            payload = json.load(sys.stdin)
        except (json.JSONDecodeError, TypeError) as error:
            raise CommandError('Expected a valid site configuration JSON payload on stdin') from error

        self._validate_payload(payload)
        result = self._synchronize(payload)
        self.stdout.write(json.dumps(result, sort_keys=True))

    @staticmethod
    def _validate_payload(payload):
        if not isinstance(payload, dict) or set(payload) != {'schema_version', 'hostname', 'navigation', 'about_page'}:
            raise CommandError('Site configuration fields do not match schema version 1')
        if type(payload['schema_version']) is not int or payload['schema_version'] != 1:
            raise CommandError('Unsupported site configuration schema version')

        hostname = payload['hostname']
        hostname_valid = (
            isinstance(hostname, str) and len(hostname) <= 253 and
            re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?', hostname) and '..' not in hostname
        )
        if not hostname_valid:
            raise CommandError('Site hostname is invalid')

        navigation = payload['navigation']
        if not isinstance(navigation, list) or not navigation:
            raise CommandError('Site navigation must be a non-empty list')
        keys = set()
        orders = set()
        for item in navigation:
            if not isinstance(item, dict) or set(item) != {'key', 'order', 'label', 'path', 'regex'}:
                raise CommandError('Site navigation entry fields are invalid')
            if (not isinstance(item['key'], str) or
                    not re.fullmatch(r'[a-z][a-z0-9_-]{0,9}', item['key']) or
                    not isinstance(item['label'], str) or not 1 <= len(item['label']) <= 20 or
                    type(item['order']) is not int or item['order'] < 1 or
                    not isinstance(item['path'], str) or not item['path'].startswith('/') or
                    item['path'].startswith('//') or len(item['path']) > 255 or
                    not isinstance(item['regex'], str) or not item['regex']):
                raise CommandError('Site navigation entry values are invalid')
            try:
                validate_regex(item['regex'])
            except ValidationError as error:
                raise CommandError('Site navigation regex is invalid') from error
            if item['key'] in keys or item['order'] in orders:
                raise CommandError('Site navigation keys and order values must be unique')
            keys.add(item['key'])
            orders.add(item['order'])

        about = payload['about_page']
        if not isinstance(about, dict) or set(about) != {'url', 'title', 'content'}:
            raise CommandError('About page fields are invalid')
        about_valid = (
            isinstance(about['url'], str) and about['url'].startswith('/') and
            not about['url'].startswith('//') and about['url'].endswith('/') and len(about['url']) <= 100 and
            isinstance(about['title'], str) and 1 <= len(about['title']) <= 200 and
            isinstance(about['content'], str) and bool(about['content'])
        )
        if not about_valid:
            raise CommandError('About page values are invalid')

    @staticmethod
    @transaction.atomic
    def _synchronize(payload):
        created = 0
        for item in payload['navigation']:
            navigation_item = NavigationBar.objects.filter(key=item['key']).first()
            if navigation_item is None:
                matches = list(NavigationBar.objects.filter(
                    label=item['label'], path=item['path'], parent__isnull=True,
                ).order_by('pk')[:2])
                if len(matches) > 1:
                    raise CommandError('Multiple existing navigation items match the configured label and path')
                navigation_item = matches[0] if matches else None
            if navigation_item is None:
                navigation_item = NavigationBar()
                created += 1
            navigation_item.key = item['key']
            navigation_item.order = item['order']
            navigation_item.label = item['label']
            navigation_item.path = item['path']
            navigation_item.regex = item['regex']
            navigation_item.parent = None
            navigation_item.save()

        about = payload['about_page']
        page, _ = FlatPage.objects.update_or_create(
            url=about['url'],
            defaults={
                'title': about['title'],
                'content': about['content'],
                'enable_comments': False,
                'registration_required': False,
                'template_name': '',
            },
        )

        site = Site.objects.get_current()
        duplicate = Site.objects.filter(domain=payload['hostname']).exclude(pk=site.pk).first()
        if duplicate:
            for related_page in FlatPage.objects.filter(sites=duplicate):
                related_page.sites.add(site)
                related_page.sites.remove(duplicate)
            Redirect.objects.filter(site=duplicate).update(site=site)
            duplicate.delete()

        site.domain = payload['hostname']
        site.name = payload['hostname']
        site.save(update_fields=['domain', 'name'])
        page.sites.add(site)

        return {
            'about_title': page.title,
            'about_url': page.url,
            'navigation_created': created,
            'navigation_items': len(payload['navigation']),
            'site_domain': site.domain,
        }
