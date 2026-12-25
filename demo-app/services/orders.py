"""Orders: charges the payment service and stores the order in Postgres."""

import httpx
import psycopg
from fastapi import HTTPException
from pydantic import BaseModel

from services.common import create_app, require_env

PAYMENT_URL = require_env("PAYMENT_URL")
DB_URL = require_env("DB_URL")


class Order(BaseModel):
    item: str
    amount: int


def check_database() -> bool:
    # Creating the table here (not at import) lets the pod start before
    # Postgres is up; it simply stays unready until the DB answers.
    try:
        with psycopg.connect(DB_URL, connect_timeout=2) as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS orders ("
                "id SERIAL PRIMARY KEY, item TEXT NOT NULL, amount INT NOT NULL, "
                "created_at TIMESTAMPTZ DEFAULT now())"
            )
    except psycopg.Error as exc:
        logger.warning("database not ready: %s", exc)
        return False
    return True


app = create_app("orders", ready_check=check_database)
logger = app.state.logger


@app.post("/orders")
def create_order(order: Order) -> dict:
    try:
        response = httpx.post(f"{PAYMENT_URL}/pay", json={"amount": order.amount}, timeout=2.0)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        logger.error("payment call to %s failed: %s", PAYMENT_URL, exc)
        raise HTTPException(status_code=502, detail="payment failed") from exc

    with psycopg.connect(DB_URL, connect_timeout=2) as conn:
        row = conn.execute(
            "INSERT INTO orders (item, amount) VALUES (%s, %s) RETURNING id",
            (order.item, order.amount),
        ).fetchone()
    order_id = row[0] if row else None
    return {"order_id": order_id, "payment": response.json()}
