from django.contrib import admin
from django.urls import path
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from accounts.views import oidc_callback, oidc_login
from delivery.views import OrderAssignView, OrderDetailView, OrderListCreateView, OrderTransitionView, nearby_riders

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/auth/token/", TokenObtainPairView.as_view(), name="token"),
    path("api/auth/token/refresh/", TokenRefreshView.as_view(), name="token-refresh"),
    path("api/auth/oidc/login/", oidc_login, name="oidc-login"),
    path("api/auth/oidc/callback/", oidc_callback, name="oidc-callback"),
    path("api/orders/", OrderListCreateView.as_view(), name="orders"),
    path("api/orders/<int:pk>/", OrderDetailView.as_view(), name="order-detail"),
    path("api/orders/<int:pk>/assign/", OrderAssignView.as_view(), name="order-assign"),
    path("api/orders/<int:pk>/transition/", OrderTransitionView.as_view(), name="order-transition"),
    path("api/riders/nearby/", nearby_riders, name="riders-nearby"),
]
