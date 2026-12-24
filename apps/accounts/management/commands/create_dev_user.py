from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from apps.accounts.models import Tenant

User = get_user_model()


class Command(BaseCommand):
    help = "Create a tenant and a user for local development and testing."

    def add_arguments(self, parser):
        parser.add_argument("--tenant", default="Dev Tenant")
        parser.add_argument("--username", default="dev")
        parser.add_argument("--email", default="dev@example.com")
        parser.add_argument("--password", required=True)
        parser.add_argument(
            "--role",
            choices=User.Role.values,
            default=User.Role.ADMIN,
        )

    def handle(self, *args, **options):
        tenant, _ = Tenant.objects.get_or_create(name=options["tenant"])
        user, created = User.objects.get_or_create(
            username=options["username"],
            defaults={
                "email": options["email"],
                "tenant": tenant,
                "role": options["role"],
            },
        )
        if created:
            user.set_password(options["password"])
            user.save(update_fields=["password"])
            self.stdout.write(f"Created user '{user.username}' in tenant '{tenant}'.")
        else:
            self.stdout.write(f"User '{user.username}' already exists; left unchanged.")
