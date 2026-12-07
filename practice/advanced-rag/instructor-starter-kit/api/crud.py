import secrets
from contextlib import contextmanager
from pathlib import Path

from dotenv import dotenv_values
from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/crud", tags=["CRUD"])

ENV_PATH = Path(__file__).resolve().parents[1] / ".env"
EXPECTED_ACCOUNT = ("ax2_yg920_user", "ax2_yg920")


class CrudBody(BaseModel):
    content: str = Field(min_length=1, max_length=1000)


def crud_config():
    return dotenv_values(ENV_PATH, interpolate=False)


def check_authorization(authorization: str, config):
    if config.get("CRUD_ENABLED") != "1":
        raise HTTPException(403, "CRUD is disabled")

    token = config.get("CRUD_API_TOKEN")
    if not token:
        raise HTTPException(503, "CRUD API token is not configured")

    scheme, _, supplied_token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not secrets.compare_digest(
        supplied_token.encode("utf-8"),
        token.encode("utf-8"),
    ):
        raise HTTPException(403, "Unauthorized CRUD request")


@contextmanager
def crud_connection(config):
    if config.get("CRUD_ENABLED") != "1":
        raise HTTPException(403, "CRUD is disabled")

    key_map = {
        "host": "DB_HOST",
        "port": "DB_PORT",
        "dbname": "DB_NAME",
        "user": "DB_USER",
        "password": "DB_PASSWORD",
        "sslmode": "DB_SSLMODE",
    }
    params = {arg: config.get(key) for arg, key in key_map.items()}

    if not all(params.values()) or config.get("DB_SCHEMA") != EXPECTED_ACCOUNT[1]:
        raise HTTPException(503, "CRUD database configuration is incomplete or invalid")

    import psycopg

    try:
        with psycopg.connect(**params, connect_timeout=10) as conn:
            actual = conn.execute(
                "SELECT current_user, current_schema()"
            ).fetchone()

            if actual != EXPECTED_ACCOUNT:
                raise HTTPException(403, "DB account or schema mismatch")

            yield conn
    except psycopg.Error:
        raise HTTPException(503, "CRUD database request failed") from None


@router.get("/health")
def crud_health(authorization: str = Header(default="")):
    config = crud_config()
    check_authorization(authorization, config)

    with crud_connection(config):
        pass

    return {
        "status": "ok",
        "module": "crud",
        "database_connected": True,
    }


@router.get("/items")
def list_items():
    with crud_connection(crud_config()) as conn:
        rows = conn.execute("""
            SELECT id, content, created_at
            FROM ax2_yg920.crud_test
            ORDER BY id DESC
            LIMIT 20
        """).fetchall()

    return {
        "items": [
            {"id": item_id, "content": content, "created_at": created_at}
            for item_id, content, created_at in rows
        ]
    }


@router.post("", status_code=201)
@router.post("/items", status_code=201)
def create_item(body: CrudBody, authorization: str = Header(default="")):
    config = crud_config()
    check_authorization(authorization, config)

    content = body.content.strip()
    if not content:
        raise HTTPException(422, "Content cannot be blank")

    with crud_connection(config) as conn:
        item_id, saved_content, created_at = conn.execute(
            """
            INSERT INTO ax2_yg920.crud_test (content)
            VALUES (%s)
            RETURNING id, content, created_at
            """,
            (content,),
        ).fetchone()

    return {
        "status": "success",
        "operation": "CREATE",
        "id": item_id,
        "content": saved_content,
        "created_at": created_at,
    }
