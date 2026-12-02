from django.conf import settings
from django.db import models


class OIDCIdentity(models.Model):
    """Links an external OpenID Connect identity (issuer + subject) to a local user.

    Users are matched on (iss, sub), never on email alone, because the subject is the only
    identifier an OIDC provider guarantees to be stable and unique.
    """

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="oidc_identities")
    issuer = models.URLField()
    subject = models.CharField(max_length=255)
    email = models.EmailField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["issuer", "subject"], name="uniq_oidc_identity")]

    def __str__(self) -> str:
        return f"{self.issuer} / {self.subject}"
