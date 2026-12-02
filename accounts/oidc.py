from authlib.integrations.django_client import OAuth
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction

from .models import OIDCIdentity

oauth = OAuth()
oauth.register(
    name="oidc",
    server_metadata_url=settings.OIDC_DISCOVERY_URL,
    client_id=settings.OIDC_CLIENT_ID,
    client_secret=settings.OIDC_CLIENT_SECRET,
    # Authorization Code flow with PKCE; Authlib also generates and checks state and nonce,
    # and validates the ID token's signature (JWKS), issuer, audience and expiry.
    client_kwargs={"scope": "openid email profile", "code_challenge_method": "S256"},
)


@transaction.atomic
def link_identity(claims: dict):
    """Find or create the local user for a verified set of ID-token claims."""
    issuer, subject = claims["iss"], claims["sub"]
    identity = OIDCIdentity.objects.select_related("user").filter(issuer=issuer, subject=subject).first()
    if identity:
        return identity.user

    User = get_user_model()
    email = (claims.get("email") or "").lower()
    user = None
    # Only auto-link to an existing account when the provider vouches for the email address.
    if email and claims.get("email_verified") is True:
        user = User.objects.filter(email__iexact=email).first()
    if user is None:
        user = User.objects.create_user(
            username=f"oidc_{subject}"[:150],
            email=email,
            first_name=claims.get("given_name", "")[:150],
            last_name=claims.get("family_name", "")[:150],
        )
        user.set_unusable_password()
        user.save(update_fields=["password"])
    OIDCIdentity.objects.create(user=user, issuer=issuer, subject=subject, email=email)
    return user
