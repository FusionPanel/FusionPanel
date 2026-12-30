from datetime import timedelta

from django.db.models import Sum
from django.db.models.functions import TruncDate
from django.utils import timezone

from .models import Usage


def weekly(customer=None):
    """UTC calendar days across all usage periods, including resets."""
    midnight = timezone.now().replace(hour=0, minute=0, second=0, microsecond=0)
    today = midnight.date()
    first = today - timedelta(days=6)
    samples = Usage.objects.filter(
        created_at__gte=midnight - timedelta(days=6), created_at__lt=midnight + timedelta(days=1)
    )
    if customer:
        samples = samples.filter(counter__device__customer=customer)
    grouped = samples.values(day=TruncDate("created_at")).annotate(
        up=Sum("uploaded"), down=Sum("downloaded")
    )
    totals = {row["day"]: (int(row["up"]), int(row["down"])) for row in grouped}
    if not totals:
        return None
    days = [first + timedelta(days=i) for i in range(7)]
    return {
        "peak": max(max(pair) for pair in totals.values()) or 1,
        "days": [(day, *totals.get(day, (0, 0))) for day in days],
    }
