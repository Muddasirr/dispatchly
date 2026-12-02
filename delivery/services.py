"""Order lifecycle. All state changes go through here so rules, locking, auditing and
real-time broadcasts live in one place instead of being scattered across views."""

import math
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import F, FloatField, Value
from django.db.models.functions import Power
from django.utils import timezone

from .broadcast import broadcast_status
from .models import Order, OrderEvent, OrderStatus, RiderProfile
from .tasks import notify_customer

S = OrderStatus
TRANSITIONS = {
    S.PENDING: {S.ASSIGNED, S.CANCELLED},
    S.ASSIGNED: {S.PICKED_UP, S.CANCELLED},
    S.PICKED_UP: {S.DELIVERED},
    S.DELIVERED: set(),
    S.CANCELLED: set(),
}


class TransitionError(Exception):
    """The requested status change isn't allowed from the current state."""


class NotAllowed(Exception):
    """The actor may not perform this change on this order."""


class NoRiderAvailable(Exception):
    pass


def _can_actor(order: Order, to: str, user) -> bool:
    if user.is_staff:
        return True
    is_rider = order.rider is not None and order.rider.user_id == user.pk
    if to in (S.PICKED_UP, S.DELIVERED):
        return is_rider
    if to == S.CANCELLED:
        return order.customer_id == user.pk or is_rider
    return False  # ASSIGNED only happens through assign_nearest_rider


def _record(order: Order, actor) -> None:
    OrderEvent.objects.create(order=order, status=order.status, actor=actor)
    transaction.on_commit(lambda: broadcast_status(order))


def transition(order_id: int, to: str, actor) -> Order:
    with transaction.atomic():
        order = Order.objects.select_for_update(of=("self",)).select_related("rider").get(pk=order_id)
        if to not in TRANSITIONS[order.status]:
            raise TransitionError(f"Cannot go from {order.status} to {to}.")
        if not _can_actor(order, to, actor):
            raise NotAllowed()
        order.status = to
        order.save(update_fields=["status", "updated_at"])
        if to in (S.DELIVERED, S.CANCELLED) and order.rider:
            RiderProfile.objects.filter(pk=order.rider_id).update(is_available=True)
        _record(order, actor)
        if to == S.DELIVERED:
            transaction.on_commit(lambda: notify_customer.delay(order.pk))
    return order


def assign_nearest_rider(order_id: int, actor) -> tuple[Order, float]:
    """Assign the closest available, recently-seen rider.

    ``SELECT ... FOR UPDATE SKIP LOCKED`` makes this safe under concurrency: two dispatchers
    assigning two orders at the same moment lock different riders instead of both grabbing the
    nearest one or blocking on each other.
    """
    stale_cutoff = timezone.now() - timedelta(seconds=settings.DISPATCH["RIDER_STALE_AFTER_SECONDS"])
    with transaction.atomic():
        order = Order.objects.select_for_update().get(pk=order_id)
        if order.status != S.PENDING:
            raise TransitionError(f"Order is {order.status}, not pending.")
        # Equirectangular distance is plenty to *rank* riders across a city and runs in SQL.
        cos_lat = math.cos(math.radians(order.pickup_lat))
        rider = (
            RiderProfile.objects.filter(is_available=True, last_seen_at__gte=stale_cutoff, last_lat__isnull=False)
            .annotate(
                d2=Power(F("last_lat") - Value(order.pickup_lat), 2)
                + Power((F("last_lng") - Value(order.pickup_lng)) * Value(cos_lat, output_field=FloatField()), 2)
            )
            .order_by("d2")
            .select_for_update(skip_locked=True, of=("self",))
            .first()
        )
        if rider is None:
            raise NoRiderAvailable()
        rider.is_available = False
        rider.save(update_fields=["is_available"])
        order.rider = rider
        order.status = S.ASSIGNED
        order.save(update_fields=["rider", "status", "updated_at"])
        _record(order, actor)
    from .geo import haversine_km

    return order, haversine_km(rider.last_lat, rider.last_lng, order.pickup_lat, order.pickup_lng)
