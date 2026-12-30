import sys

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts.models import PanelUser


class Command(BaseCommand):
    help = "Create the first panel administrator from two lines on standard input."

    @transaction.atomic
    def handle(self, **options):
        if PanelUser.objects.filter(is_superuser=True, is_active=True).exists():
            raise CommandError("An active administrator already exists.")
        username = sys.stdin.readline().rstrip("\n")
        password = sys.stdin.readline().rstrip("\n")
        user = PanelUser(username=username, is_superuser=True, is_staff=True)
        try:
            user.full_clean(exclude=["password"])
            validate_password(password, user)
        except ValidationError as exc:
            raise CommandError(" ".join(exc.messages)) from None
        user.set_password(password)
        user.save()
