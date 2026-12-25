"""Frontend: receives checkout requests and forwards them to the orders service."""

import random

import httpx
from fastapi import HTTPException

from services.common import create_app, require_env

ORDERS_URL = require_env("ORDERS_URL")

app = create_app("frontend")
logger = app.state.logger


@app.get("/")
def index() -> dict:
    return {"service": "frontend", "version": app.state.version}


@app.post("/checkout")
def checkout() -> dict:
    order = {"item": random.choice(["book", "lamp", "mug"]), "amount": random.randint(5, 50)}
    try:
        response = httpx.post(f"{ORDERS_URL}/orders", json=order, timeout=3.0)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        logger.error("orders call failed: %s", exc)
        raise HTTPException(status_code=502, detail="orders service unavailable") from exc
    return response.json()
