STATIC_ROOT = '/tmp/dmoj-static'
COMPRESS_ROOT = '/tmp/dmoj-static'
SECRET_KEY = 'workload-image-smoke-only-not-for-deployment'
ALLOWED_HOSTS = ['localhost']
CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'workload-image-smoke-only',
    },
}
