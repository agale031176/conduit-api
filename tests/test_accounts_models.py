from django.contrib.auth import get_user_model
from django.core.management import call_command

from apps.accounts.models import Tenant

User = get_user_model()


def test_user_belongs_to_tenant(db):
    tenant = Tenant.objects.create(name="Acme")

    user = User.objects.create_user(username="alice", password="pw", tenant=tenant)

    assert user.tenant == tenant
    assert list(tenant.users.all()) == [user]


def test_user_role_defaults_to_member(db):
    tenant = Tenant.objects.create(name="Acme")

    user = User.objects.create_user(username="alice", password="pw", tenant=tenant)

    assert user.role == User.Role.MEMBER


def test_create_dev_user_command_creates_tenant_and_admin(db):
    call_command("create_dev_user", password="local-dev-pass")

    user = User.objects.get(username="dev")
    assert user.tenant.name == "Dev Tenant"
    assert user.role == User.Role.ADMIN
    assert user.check_password("local-dev-pass")
