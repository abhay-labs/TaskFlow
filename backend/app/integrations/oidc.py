from dataclasses import dataclass
from typing import Optional, Protocol


@dataclass(frozen=True)
class OIDCIdentity:
    provider: str
    subject: str
    email: str
    full_name: str


class IdentityProvider(Protocol):
    """Extensible authentication provider contract for future OIDC (Keycloak, Entra ID, Okta)."""

    provider_name: str

    async def get_authorization_url(self, state: str, redirect_uri: str) -> str: ...
    async def exchange_code(self, code: str, redirect_uri: str) -> OIDCIdentity: ...


@dataclass(frozen=True)
class OIDCProviderConfig:
    enabled: bool
    provider_name: Optional[str]
    issuer_url: Optional[str]
    client_id: Optional[str]
