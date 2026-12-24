from django.conf import settings
from django.test import Client


def test_debug_is_configurable():
    assert isinstance(settings.DEBUG, bool)


def test_tests_use_sqlite():
    assert settings.DATABASES["default"]["ENGINE"] == "django.db.backends.sqlite3"


def test_health_endpoint():
    response = Client().get("/health/")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
