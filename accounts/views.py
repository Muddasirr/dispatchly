from authlib.integrations.base_client.errors import OAuthError
from django.http import JsonResponse
from django.urls import reverse
from rest_framework_simplejwt.tokens import RefreshToken

from .oidc import link_identity, oauth


def oidc_login(request):
    redirect_uri = request.build_absolute_uri(reverse("oidc-callback"))
    return oauth.oidc.authorize_redirect(request, redirect_uri)


def oidc_callback(request):
    try:
        token = oauth.oidc.authorize_access_token(request)
    except OAuthError as exc:
        return JsonResponse({"detail": f"OIDC login failed: {exc.error}"}, status=400)
    claims = token.get("userinfo")
    if not claims:
        return JsonResponse({"detail": "Provider did not return an ID token."}, status=400)
    user = link_identity(dict(claims))
    refresh = RefreshToken.for_user(user)
    return JsonResponse({"access": str(refresh.access_token), "refresh": str(refresh)})
