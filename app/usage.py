"""Usage recording and (optional) cost estimation.

Costs are only estimated from prices the operator configured in
CHEF_MODEL_PRICING; with no configured price the estimate is NULL rather than
a guess.
"""

from __future__ import annotations

import uuid
from typing import Optional

from sqlalchemy.orm import Session

from app.config import get_app_settings
from app.models import UsageRecord


def estimate_cost(model: str, input_tokens: int, output_tokens: int) -> Optional[float]:
    prices = get_app_settings().model_pricing.get(model)
    if not prices:
        return None
    return round((input_tokens * prices[0] + output_tokens * prices[1]) / 1_000_000, 6)


def record_usage(
    db: Session,
    *,
    user_id: uuid.UUID,
    kind: str,
    model: str,
    credential_source: str,
    input_tokens: int = 0,
    output_tokens: int = 0,
    agent_name: Optional[str] = None,
    project_id: Optional[uuid.UUID] = None,
    run_id: Optional[uuid.UUID] = None,
) -> None:
    db.add(UsageRecord(
        user_id=user_id, project_id=project_id, run_id=run_id, kind=kind, agent_name=agent_name, model=model,
        input_tokens=max(0, input_tokens), output_tokens=max(0, output_tokens),
        estimated_cost=estimate_cost(model, input_tokens, output_tokens), credential_source=credential_source,
    ))
