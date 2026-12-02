import logging

from celery import shared_task
from django.core.mail import send_mail

log = logging.getLogger(__name__)


@shared_task(autoretry_for=(Exception,), retry_backoff=True, max_retries=5)
def notify_customer(order_id: int) -> None:
    from .models import Order

    order = Order.objects.select_related("customer").get(pk=order_id)
    if not order.customer.email:
        log.info("order %s delivered; customer has no email", order_id)
        return
    send_mail(
        subject=f"Your order #{order.pk} was delivered",
        message="Thanks for ordering with Dispatchly.",
        from_email=None,
        recipient_list=[order.customer.email],
    )
