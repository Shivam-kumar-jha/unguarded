"""Healthchecks changes four settings when it is started as `manage.py test`. This does the same for pytest."""

from hc.settings import *  # noqa: F403

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
BLOCKING_EMAILS = True
MAILERS = {"default": {"BACKEND": "django.core.mail.backends.smtp.EmailBackend", "OPTIONS": {}}}
