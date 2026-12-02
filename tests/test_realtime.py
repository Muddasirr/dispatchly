import pytest
from asgiref.sync import sync_to_async
from channels.testing import WebsocketCommunicator

from config.asgi import application
from delivery.services import assign_nearest_rider

from .conftest import api, token

pytestmark = pytest.mark.django_db(transaction=True)

HEADERS = [(b"origin", b"http://localhost")]


async def connect(path, user=None):
    qs = f"?token={await sync_to_async(token)(user)}" if user else ""
    comm = WebsocketCommunicator(application, f"{path}{qs}", headers=HEADERS)
    connected, code = await comm.connect()
    return comm, connected, code


async def test_rejects_anonymous_and_strangers(order, stranger):
    _, ok, code = await connect(f"/ws/orders/{order.pk}/")
    assert not ok and code == 4401
    _, ok, code = await connect(f"/ws/orders/{order.pk}/", stranger)
    assert not ok and code == 4403


async def test_customer_gets_snapshot_then_live_status(order, dispatcher, rider):
    comm, ok, _ = await connect(f"/ws/orders/{order.pk}/", order.customer)
    assert ok
    assert (await comm.receive_json_from())["status"] == "pending"

    await sync_to_async(assign_nearest_rider)(order.pk, dispatcher)
    update = await comm.receive_json_from(timeout=2)
    assert update == update | {"type": "status", "status": "assigned", "rider_id": rider.pk}
    await comm.disconnect()


async def test_rider_location_streams_to_customer_with_eta(order, dispatcher, rider):
    await sync_to_async(assign_nearest_rider)(order.pk, dispatcher)
    customer_ws, _, _ = await connect(f"/ws/orders/{order.pk}/", order.customer)
    await customer_ws.receive_json_from()  # snapshot
    rider_ws, ok, _ = await connect("/ws/rider/", rider.user)
    assert ok

    await rider_ws.send_json_to({"type": "location", "lat": 24.84, "lng": 67.025})
    msg = await customer_ws.receive_json_from(timeout=2)
    assert msg["type"] == "location" and msg["order_id"] == order.pk
    assert 1 < msg["distance_km"] < 3 and msg["eta_minutes"] >= 1  # ~1.7 km from Saddar pickup

    # A second ping inside the throttle window is dropped, so the customer gets nothing new.
    await rider_ws.send_json_to({"type": "location", "lat": 24.845, "lng": 67.025})
    assert await customer_ws.receive_nothing(timeout=0.3)
    await rider_ws.disconnect()
    await customer_ws.disconnect()


async def test_rider_input_is_validated(rider):
    ws, _, _ = await connect("/ws/rider/", rider.user)
    await ws.send_json_to({"type": "location", "lat": 123, "lng": 67})
    assert (await ws.receive_json_from())["type"] == "error"
    await ws.disconnect()


async def test_busy_rider_cannot_go_available(order, dispatcher, rider):
    await sync_to_async(assign_nearest_rider)(order.pk, dispatcher)
    ws, _, _ = await connect("/ws/rider/", rider.user)
    await ws.send_json_to({"type": "availability", "available": True})
    assert (await ws.receive_json_from()) == {"type": "availability", "available": False}
    await ws.disconnect()


async def test_non_riders_cannot_open_rider_socket(customer):
    _, ok, code = await connect("/ws/rider/", customer)
    assert not ok and code == 4403


async def test_status_change_over_rest_reaches_socket(order, dispatcher, rider):
    await sync_to_async(assign_nearest_rider)(order.pk, dispatcher)
    ws, _, _ = await connect(f"/ws/orders/{order.pk}/", order.customer)
    await ws.receive_json_from()
    resp = await sync_to_async(api(rider.user).post)(f"/api/orders/{order.pk}/transition/", {"status": "picked_up"})
    assert resp.status_code == 200
    assert (await ws.receive_json_from(timeout=2))["status"] == "picked_up"
    await ws.disconnect()
