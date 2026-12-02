from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer


def order_group(order_id: int) -> str:
    return f"order.{order_id}"


def order_snapshot(order) -> dict:
    return {
        "type": "status",
        "order_id": order.pk,
        "status": order.status,
        "rider_id": order.rider_id,
        "updated_at": order.updated_at.isoformat(),
    }


def broadcast_status(order) -> None:
    async_to_sync(get_channel_layer().group_send)(
        order_group(order.pk), {"type": "order.update", "payload": order_snapshot(order)}
    )
