import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from config.celery import app as celery_app
from delivery.models import Order, RiderProfile

celery_app.conf.task_always_eager = True

# Karachi landmarks used as coordinates throughout the tests.
SADDAR = (24.8556, 67.0222)
CLIFTON = (24.8138, 67.0300)
GULSHAN = (24.9180, 67.0971)
DHA = (24.8000, 67.0650)


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()


def make_user(username, **extra):
    return get_user_model().objects.create_user(username=username, password="pass-1234!", **extra)


@pytest.fixture
def customer(db):
    return make_user("ayesha", email="ayesha@example.com")


@pytest.fixture
def stranger(db):
    return make_user("stranger")


@pytest.fixture
def dispatcher(db):
    return make_user("dispatch", is_staff=True)


def make_rider(username, at, available=True):
    user = make_user(username)
    return RiderProfile.objects.create(
        user=user, is_available=available, last_lat=at[0], last_lng=at[1], last_seen_at=timezone.now()
    )


@pytest.fixture
def rider(db):
    return make_rider("bilal", CLIFTON)


@pytest.fixture
def order(customer):
    return Order.objects.create(
        customer=customer, pickup_lat=SADDAR[0], pickup_lng=SADDAR[1], dropoff_lat=DHA[0], dropoff_lng=DHA[1]
    )


def api(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


def token(user) -> str:
    return str(AccessToken.for_user(user))
