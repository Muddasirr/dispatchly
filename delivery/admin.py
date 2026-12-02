from django.contrib import admin

from .models import Order, OrderEvent, RiderProfile


class OrderEventInline(admin.TabularInline):
    model = OrderEvent
    extra = 0
    readonly_fields = ["status", "actor", "at"]


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ["id", "customer", "rider", "status", "created_at"]
    list_filter = ["status"]
    inlines = [OrderEventInline]


@admin.register(RiderProfile)
class RiderProfileAdmin(admin.ModelAdmin):
    list_display = ["user", "is_available", "last_seen_at"]
