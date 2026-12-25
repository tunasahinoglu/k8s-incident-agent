"""Payment: approves charges. Needs an API key that comes from a Kubernetes Secret."""

import uuid

from pydantic import BaseModel

from services.common import create_app, require_env

# Not used for anything real; it exists so a missing Secret breaks the service.
PAYMENT_API_KEY = require_env("PAYMENT_API_KEY")

app = create_app("payment")


class Charge(BaseModel):
    amount: int


@app.post("/pay")
def pay(charge: Charge) -> dict:
    return {"status": "approved", "amount": charge.amount, "transaction_id": str(uuid.uuid4())}
