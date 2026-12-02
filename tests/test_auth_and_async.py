from unittest import mock

import pytest
from django.contrib.auth import get_user_model
from django.test import AsyncClient

from accounts.models import OIDCIdentity
from accounts.oidc import oauth

from .conftest import GULSHAN, SADDAR, make_rider, make_user, token

pytestmark = pytest.mark.django_db(transaction=True)

CLAIMS = {
    "iss": "https://accounts.google.com",
    "sub": "1098765",
    "email": "Sana@Example.com",
    "email_verified": True,
    "given_name": "Sana",
}


def _callback(client, claims):
    with mock.patch.object(oauth.oidc, "authorize_access_token", return_value={"userinfo": claims}):
        return client.get("/api/auth/oidc/callback/?code=abc&state=xyz")


def test_oidc_login_redirects_with_pkce(client, settings):
    metadata = {"authorization_endpoint": "https://idp.example.com/authorize"}
    with mock.patch.object(oauth.oidc, "load_server_metadata", return_value=metadata):
        resp = client.get("/api/auth/oidc/login/")
    assert resp.status_code == 302
    location = resp["Location"]
    assert location.startswith("https://idp.example.com/authorize")
    assert "code_challenge_method=S256" in location and "state=" in location and "nonce=" in location


def test_oidc_callback_creates_user_and_returns_jwt(client):
    resp = _callback(client, CLAIMS)
    assert resp.status_code == 200 and {"access", "refresh"} <= resp.json().keys()
    identity = OIDCIdentity.objects.get(subject="1098765")
    assert identity.user.email == "sana@example.com" and identity.user.first_name == "Sana"
    assert not identity.user.has_usable_password()


def test_repeat_login_reuses_identity(client):
    _callback(client, CLAIMS)
    _callback(client, CLAIMS)
    assert get_user_model().objects.count() == 1


def test_links_existing_account_only_when_email_verified(client):
    existing = make_user("sana", email="sana@example.com")
    _callback(client, CLAIMS)
    assert OIDCIdentity.objects.get(subject="1098765").user == existing

    _callback(client, CLAIMS | {"sub": "999", "email_verified": False})
    assert OIDCIdentity.objects.get(subject="999").user != existing  # unverified email: new account


async def test_async_nearby_riders_view():
    from asgiref.sync import sync_to_async

    staff = await sync_to_async(make_user)("ops", is_staff=True)
    customer = await sync_to_async(make_user)("cust")
    await sync_to_async(make_rider)("near", SADDAR)
    await sync_to_async(make_rider)("far", GULSHAN)
    client = AsyncClient()

    url = f"/api/riders/nearby/?lat={SADDAR[0]}&lng={SADDAR[1]}"
    denied = await client.get(url, headers={"Authorization": f"Bearer {await sync_to_async(token)(customer)}"})
    assert denied.status_code == 403

    resp = await client.get(url, headers={"Authorization": f"Bearer {await sync_to_async(token)(staff)}"})
    riders = resp.json()["riders"]
    assert [r["name"] for r in riders] == ["near", "far"] and riders[0]["distance_km"] < 0.1
