from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from .broadcast import order_group, order_snapshot
from .geo import eta_minutes, haversine_km, valid_coords
from .models import Order, OrderStatus, RiderProfile

UNAUTHENTICATED, FORBIDDEN = 4401, 4403
ACTIVE = (OrderStatus.ASSIGNED, OrderStatus.PICKED_UP)


@database_sync_to_async
def order_visible_to(order_id: int, user):
    order = Order.objects.select_related("rider").filter(pk=order_id).first()
    if order is None:
        return None
    if user.is_staff or order.customer_id == user.pk or (order.rider and order.rider.user_id == user.pk):
        return order
    return None


class OrderTrackingConsumer(AsyncJsonWebsocketConsumer):
    """Read-only live feed for one order: status changes and rider location with ETA."""

    async def connect(self):
        user = self.scope["user"]
        if not user.is_authenticated:
            return await self.close(code=UNAUTHENTICATED)
        order = await order_visible_to(int(self.scope["url_route"]["kwargs"]["order_id"]), user)
        if order is None:
            return await self.close(code=FORBIDDEN)  # same answer for "missing" and "not yours"
        self.group = order_group(order.pk)
        await self.channel_layer.group_add(self.group, self.channel_name)
        await self.accept()
        await self.send_json(order_snapshot(order))

    async def disconnect(self, code):
        if hasattr(self, "group"):
            await self.channel_layer.group_discard(self.group, self.channel_name)

    async def receive_json(self, content, **kwargs):
        if content.get("type") == "ping":
            await self.send_json({"type": "pong"})

    async def order_update(self, event):
        await self.send_json(event["payload"])


@database_sync_to_async
def rider_for(user):
    return RiderProfile.objects.filter(user=user).first()


@database_sync_to_async
def save_location_and_active_orders(rider_id: int, lat: float, lng: float):
    RiderProfile.objects.filter(pk=rider_id).update(last_lat=lat, last_lng=lng, last_seen_at=timezone.now())
    return list(Order.objects.filter(rider_id=rider_id, status__in=ACTIVE))


@database_sync_to_async
def set_availability(rider_id: int, available: bool):
    # A rider on an active delivery can't mark themselves available for another one.
    busy = Order.objects.filter(rider_id=rider_id, status__in=ACTIVE).exists()
    RiderProfile.objects.filter(pk=rider_id).update(is_available=available and not busy, last_seen_at=timezone.now())
    return available and not busy


class RiderConsumer(AsyncJsonWebsocketConsumer):
    """The rider app's channel: pushes GPS pings and availability; fans location out to customers."""

    async def connect(self):
        user = self.scope["user"]
        if not user.is_authenticated:
            return await self.close(code=UNAUTHENTICATED)
        self.rider = await rider_for(user)
        if self.rider is None:
            return await self.close(code=FORBIDDEN)
        await self.accept()

    async def receive_json(self, content, **kwargs):
        kind = content.get("type")
        if kind == "location":
            await self._location(content.get("lat"), content.get("lng"))
        elif kind == "availability":
            available = await set_availability(self.rider.pk, bool(content.get("available")))
            await self.send_json({"type": "availability", "available": available})
        else:
            await self.send_json({"type": "error", "detail": "unknown message type"})

    async def _location(self, lat, lng):
        if not valid_coords(lat, lng):
            return await self.send_json({"type": "error", "detail": "invalid coordinates"})
        # Atomic "set if absent" in the shared cache: at most one accepted ping per interval per
        # rider across every ASGI worker. Phones on bad networks burst-resend; this sheds the load.
        interval = settings.DISPATCH["LOCATION_MIN_INTERVAL_SECONDS"]
        if not await cache.aadd(f"loc-throttle:{self.rider.pk}", 1, timeout=interval):
            return
        for order in await save_location_and_active_orders(self.rider.pk, lat, lng):
            if order.status == OrderStatus.ASSIGNED:
                target = (order.pickup_lat, order.pickup_lng)
            else:
                target = (order.dropoff_lat, order.dropoff_lng)
            km = haversine_km(lat, lng, *target)
            payload = {
                "type": "location",
                "order_id": order.pk,
                "lat": lat,
                "lng": lng,
                "distance_km": round(km, 2),
                "eta_minutes": eta_minutes(km),
            }
            await self.channel_layer.group_send(order_group(order.pk), {"type": "order.update", "payload": payload})
