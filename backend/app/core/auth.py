import logging
from typing import Dict, Any, Optional
import jwt
from jwt import PyJWKClient, InvalidTokenError, ExpiredSignatureError
from fastapi import Header, HTTPException, status

from backend.app.config.settings import settings

logger = logging.getLogger(__name__)

_jwks_client: Optional[PyJWKClient] = None

def get_jwks_client() -> Optional[PyJWKClient]:
    global _jwks_client
    if _jwks_client is None and settings.supabase_url:
        jwks_url = f"{settings.supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json"
        _jwks_client = PyJWKClient(jwks_url)
    return _jwks_client

def verify_and_decode_token(token: str) -> Dict[str, Any]:
    """
    Cryptographically verifies the Supabase JWT signature and claims.
    Verifies asymmetric keys (ES256/RS256) via Supabase JWKS, or HS256 with project secret.
    Rejects forged, tampered, or expired tokens with 401 Unauthorized.
    """
    jwks_client = get_jwks_client()
    payload = None

    # 1. Asymmetric verification via Supabase JWKS (ES256)
    if jwks_client:
        try:
            signing_key = jwks_client.get_signing_key_from_jwt(token)
            payload = jwt.decode(
                token,
                signing_key.key,
                algorithms=["ES256", "RS256"],
                audience="authenticated",
                options={"verify_aud": True}
            )
        except (InvalidTokenError, ExpiredSignatureError) as err:
            logger.debug(f"JWKS verification failed: {err}")
            if not settings.supabase_jwt_secret:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail=f"Cryptographic signature verification failed: {err}"
                )
        except Exception as e:
            logger.warning(f"Error checking JWKS keys: {e}")
            if not settings.supabase_jwt_secret:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Authentication provider key verification failed."
                )

    # 2. Symmetric verification fallback via SUPABASE_JWT_SECRET (HS256)
    if payload is None and settings.supabase_jwt_secret:
        try:
            payload = jwt.decode(
                token,
                settings.supabase_jwt_secret,
                algorithms=["HS256"],
                audience="authenticated",
                options={"verify_aud": True}
            )
        except (InvalidTokenError, ExpiredSignatureError) as sec_err:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=f"Cryptographic signature verification failed: {sec_err}"
            )

    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Failed to cryptographically verify token signature against Supabase identity provider."
        )

    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token missing subject identifier (sub)"
        )

    return {
        "user_id": user_id,
        "email": payload.get("email"),
        "role": payload.get("role", "authenticated")
    }

async def get_current_user(
    authorization: Optional[str] = Header(None)
) -> Dict[str, Any]:
    """
    FastAPI dependency that extracts and verifies the authenticated user from the Supabase JWT.
    Rejects any unauthenticated, invalid, or forged request with HTTP 401 Unauthorized.
    """
    if not authorization:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Please sign in."
        )

    if not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authorization header must follow 'Bearer <token>' format"
        )

    token = authorization.split("Bearer ", 1)[1].strip()
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token missing."
        )

    return verify_and_decode_token(token)
