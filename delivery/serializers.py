from rest_framework import serializers

from .models import Order, OrderEvent


class OrderEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = OrderEvent
        fields = ["status", "actor", "at"]


class OrderSerializer(serializers.ModelSerializer):
    events = OrderEventSerializer(many=True, read_only=True)

    class Meta:
        model = Order
        fields = [
            "id",
            "status",
            "rider",
            "pickup_lat",
            "pickup_lng",
            "dropoff_lat",
            "dropoff_lng",
            "created_at",
            "updated_at",
            "events",
        ]
        read_only_fields = ["id", "status", "rider", "created_at", "updated_at", "events"]
        extra_kwargs = {
            "pickup_lat": {"min_value": -90, "max_value": 90},
            "dropoff_lat": {"min_value": -90, "max_value": 90},
            "pickup_lng": {"min_value": -180, "max_value": 180},
            "dropoff_lng": {"min_value": -180, "max_value": 180},
        }


class TransitionSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=["picked_up", "delivered", "cancelled"])
