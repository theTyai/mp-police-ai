"""Analytics page: approved exact counts, optionally explained by the local model."""
from fastapi import APIRouter, Depends, HTTPException

from backend import analytics, audit
from backend.security import CurrentUser, current_user, require_content_reader

router = APIRouter(prefix="/api/analytics", tags=["analytics"])


@router.get("")
def analytics_list(user: CurrentUser = Depends(current_user)):
    return {k: v[0] for k, v in analytics.QUERIES.items()}


@router.get("/{name}")
def analytics_run(name: str, explain: bool = False, user: CurrentUser = Depends(current_user)):
    require_content_reader(user)
    if name not in analytics.QUERIES:
        raise HTTPException(status_code=404, detail="Unknown analysis")
    data = analytics.explain(user, name) if explain else analytics.run(user, name)
    audit.log(user.user_id, user.username, "analytics", {"name": name, "explain": explain})
    return data
