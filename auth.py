
import os
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel

from database import get_connection

router = APIRouter()
bearer_scheme = HTTPBearer(auto_error=False)
from dotenv import load_dotenv
load_dotenv()
JWT_SECRET = os.getenv("JWT_SECRET_KEY")
JWT_ALGORITHM = "HS256"

if not JWT_SECRET:
    raise RuntimeError("JWT_SECRET_KEY is missing")


class LoginRequest(BaseModel):
    email: str
    password: str


@router.post("/auth/login")
def login(data: LoginRequest):
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT u.user_id, u.organization_id,
                       u.password_hash
                FROM users u
                JOIN organizations o
                  ON u.organization_id = o.organization_id
                WHERE u.email = %s
                  AND u.is_active = TRUE
                  AND o.is_active = TRUE
                """,
                (data.email,)
            )
            user = cur.fetchone()

    if not user or not bcrypt.checkpw(
        data.password.encode("utf-8"),
        user[2].encode("utf-8")
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid email or password"
        )

    expiry = datetime.now(timezone.utc) + timedelta(
        minutes=30
    )

    payload = {
        "sub": str(user[0]),
        "exp": expiry
    }

    token = jwt.encode(
        payload,
        JWT_SECRET,
        algorithm=JWT_ALGORITHM
    )

    return {
        "access_token": token,
        "token_type": "bearer"
    }


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None
    = Depends(bearer_scheme)
):
    error = HTTPException(
        status_code=401,
        detail="Invalid or expired token",
        headers={"WWW-Authenticate": "Bearer"}
    )

    if credentials is None:
        raise error

    try:
        payload = jwt.decode(
            credentials.credentials,
            JWT_SECRET,
            algorithms=[JWT_ALGORITHM]
        )
        user_id = payload["sub"]
    except (jwt.InvalidTokenError, KeyError):
        raise error

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT u.user_id, u.organization_id
                FROM users u
                JOIN organizations o
                  ON u.organization_id = o.organization_id
                WHERE u.user_id = %s
                  AND u.is_active = TRUE
                  AND o.is_active = TRUE
                """,
                (user_id,)
            )
            user = cur.fetchone()

    if user is None:
        raise error

    return {
        "user_id": str(user[0]),
        "organization_id": str(user[1])
    }
