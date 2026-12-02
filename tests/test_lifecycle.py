from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone

from delivery.models import Order, OrderStatus, RiderProfile
from delivery.services import NoRiderAvailable, TransitionError, assign_nearest_rider

from .conftest import CLIFTON, GULSHAN, SADDAR, api, make_rider

pytestmark = pytest.mark.django_db(transaction=True)


def test_customer_creates_order(customer):
    resp = api(customer).post(
        "/api/orders/",
        {"pickup_lat": SADDAR[0], "pickup_lng": SADDAR[1], "dropoff_lat": 24.8, "dropoff_lng": 67.06},
        format="json",
    )
    assert resp.status_code == 201
    assert resp.json()["status"] == "pending" and len(resp.json()["events"]) == 1


def test_assigns_nearest_available_rider(order, dispatcher):
    far = make_rider("far", GULSHAN)
    near = make_rider("near", CLIFTON)
    make_rider("busy", SADDAR, available=False)  # closest, but not available
    resp = api(dispatcher).post(f"/api/orders/{order.pk}/assign/")
    assert resp.status_code == 200
    body = resp.json()
    assert body["rider"] == near.pk and body["status"] == "assigned"
    assert 4 < body["pickup_distance_km"] < 6 and body["pickup_eta_minutes"] >= 1
    near.refresh_from_db()
    far.refresh_from_db()
    assert near.is_available is False and far.is_available is True


def test_stale_riders_are_not_dispatched(order, dispatcher):
    stale = make_rider("ghost", CLIFTON)
    RiderProfile.objects.filter(pk=stale.pk).update(last_seen_at=timezone.now() - timedelta(minutes=10))
    with pytest.raises(NoRiderAvailable):
        assign_nearest_rider(order.pk, dispatcher)
    assert api(dispatcher).post(f"/api/orders/{order.pk}/assign/").status_code == 409


def test_only_staff_can_assign(order, customer, rider):
    assert api(customer).post(f"/api/orders/{order.pk}/assign/").status_code == 403


def test_full_happy_path_and_notification(order, dispatcher, rider, customer):
    assign_nearest_rider(order.pk, dispatcher)
    rider_api = api(rider.user)
    assert rider_api.post(f"/api/orders/{order.pk}/transition/", {"status": "picked_up"}).status_code == 200
    assert rider_api.post(f"/api/orders/{order.pk}/transition/", {"status": "delivered"}).status_code == 200

    order.refresh_from_db()
    rider.refresh_from_db()
    assert order.status == OrderStatus.DELIVERED
    assert rider.is_available is True  # freed up for the next job
    assert [e.status for e in order.events.all()] == ["assigned", "picked_up", "delivered"]
    assert len(mail.outbox) == 1 and mail.outbox[0].to == [customer.email]  # Celery task ran


def test_illegal_transitions_are_rejected(order, dispatcher):
    with pytest.raises(TransitionError):
        assign_nearest_rider(Order.objects.create(**_copy(order), status="delivered").pk, dispatcher)
    resp = api(order.customer).post(f"/api/orders/{order.pk}/transition/", {"status": "delivered"})
    assert resp.status_code == 409


def test_customer_cannot_mark_picked_up(order, dispatcher, rider):
    assign_nearest_rider(order.pk, dispatcher)
    resp = api(order.customer).post(f"/api/orders/{order.pk}/transition/", {"status": "picked_up"})
    assert resp.status_code == 403


def test_customer_can_cancel_and_rider_is_released(order, dispatcher, rider):
    assign_nearest_rider(order.pk, dispatcher)
    assert api(order.customer).post(f"/api/orders/{order.pk}/transition/", {"status": "cancelled"}).status_code == 200
    rider.refresh_from_db()
    assert rider.is_available


def test_orders_are_private(order, stranger):
    assert api(stranger).get(f"/api/orders/{order.pk}/").status_code == 404
    assert api(stranger).post(f"/api/orders/{order.pk}/transition/", {"status": "cancelled"}).status_code == 404


def _copy(order):
    return {f: getattr(order, f) for f in ("customer", "pickup_lat", "pickup_lng", "dropoff_lat", "dropoff_lng")}
