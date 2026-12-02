from django.urls import path

from .consumers import OrderTrackingConsumer, RiderConsumer

websocket_urlpatterns = [
    path("ws/orders/<int:order_id>/", OrderTrackingConsumer.as_asgi()),
    path("ws/rider/", RiderConsumer.as_asgi()),
]
