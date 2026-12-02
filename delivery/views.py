from datetime import timedelta

from asgiref.sync import sync_to_async
from django.conf import settings
from django.db.models import Q
from django.http import JsonResponse
from django.utils import timezone
from rest_framework import generics, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError

from .geo import eta_minutes, haversine_km, valid_coords
from .models import Order, OrderEvent, RiderProfile
from .serializers import OrderSerializer, TransitionSerializer
from .services import NoRiderAvailable, NotAllowed, TransitionError, assign_nearest_rider, transition


def visible_orders(user):
    qs = Order.objects.prefetch_related("events")
    if user.is_staff:
        return qs
    return qs.filter(Q(customer=user) | Q(rider__user=user))


class OrderListCreateView(generics.ListCreateAPIView):
    serializer_class = OrderSerializer

    def get_queryset(self):
        return visible_orders(self.request.user).order_by("-created_at")

    def perform_create(self, serializer):
        order = serializer.save(customer=self.request.user)
        OrderEvent.objects.create(order=order, status=order.status, actor=self.request.user)


class OrderDetailView(generics.RetrieveAPIView):
    serializer_class = OrderSerializer

    def get_queryset(self):
        return visible_orders(self.request.user)


class OrderAssignView(APIView):
    permission_classes = [IsAdminUser]

    def post(self, request, pk):
        try:
            order, km = assign_nearest_rider(pk, request.user)
        except Order.DoesNotExist:
            return Response(status=status.HTTP_404_NOT_FOUND)
        except TransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        except NoRiderAvailable:
            return Response({"detail": "No rider available nearby."}, status=status.HTTP_409_CONFLICT)
        body = OrderSerializer(order).data | {"pickup_distance_km": round(km, 2), "pickup_eta_minutes": eta_minutes(km)}
        return Response(body)


class OrderTransitionView(APIView):
    def post(self, request, pk):
        if not visible_orders(request.user).filter(pk=pk).exists():
            return Response(status=status.HTTP_404_NOT_FOUND)
        s = TransitionSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        try:
            order = transition(pk, s.validated_data["status"], request.user)
        except TransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        except NotAllowed as exc:
            raise PermissionDenied() from exc
        return Response(OrderSerializer(order).data)


_jwt = JWTAuthentication()


async def nearby_riders(request):
    """Native async Django view (DRF views are sync-only): the dispatcher's live rider map.

    The ORM's async API (``async for``) keeps the event loop free while Postgres works, so a
    single ASGI worker serves many dashboard polls concurrently.
    """
    try:
        auth = await sync_to_async(_jwt.authenticate)(request)
    except (InvalidToken, TokenError):
        auth = None
    if auth is None or not auth[0].is_staff:
        return JsonResponse({"detail": "Staff access required."}, status=403)
    try:
        lat, lng = float(request.GET["lat"]), float(request.GET["lng"])
    except (KeyError, ValueError):
        return JsonResponse({"detail": "lat and lng are required."}, status=400)
    if not valid_coords(lat, lng):
        return JsonResponse({"detail": "Invalid coordinates."}, status=400)

    cutoff = timezone.now() - timedelta(seconds=settings.DISPATCH["RIDER_STALE_AFTER_SECONDS"])
    riders = []
    async for r in RiderProfile.objects.filter(last_seen_at__gte=cutoff, last_lat__isnull=False).select_related("user"):
        km = haversine_km(lat, lng, r.last_lat, r.last_lng)
        riders.append(
            {"rider_id": r.pk, "name": r.user.get_username(), "available": r.is_available, "distance_km": round(km, 2)}
        )
    riders.sort(key=lambda x: x["distance_km"])
    return JsonResponse({"riders": riders[:10]})
