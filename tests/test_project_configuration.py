from django.conf import settings


def test_debug_is_configurable():
    assert isinstance(settings.DEBUG, bool)


def test_tests_use_sqlite():
    assert settings.DATABASES["default"]["ENGINE"] == "django.db.backends.sqlite3"
