"""Keep the current routing API contract; gate new RF predictions on validation."""
import logging
from rf_server_v2 import get_model, predict_v2, public_status

LOG = logging.getLogger(__name__)


def status_for_account(db_path, uid):
    try:
        _, status = get_model(db_path, uid)
    except Exception:
        LOG.exception("East RF status unavailable; check shared DB/card snapshots")
        status = {"reason": "rf_unavailable"}
    result = public_status(status)
    result["trainingReady"] = result["mlReady"]
    result["mlReady"] = result["validationPassed"]
    return result


def apply_personalization(payload, db_path, uid):
    """Original route order/selection stays intact unless ALL scores are validated."""
    cards = payload["routes"]
    try:
        cards, status = predict_v2(db_path, uid, cards)
    except Exception:
        LOG.exception("East RF unavailable; preserving route results")
        cards = [{**card, "estimatedStars": None} for card in cards]
        status = {"reason": "rf_unavailable"}
    applied = bool(cards) and bool(status.get("validation_passed")) and all(
        card.get("estimatedStars") is not None for card in cards)
    details = public_status(status, applied)
    details["trainingReady"] = details["mlReady"]
    # Current public frontend expects mlReady to mean usable predictions.
    details["mlReady"] = applied
    payload["routes"] = cards
    payload["personalization"] = details
    payload["personalizationApplied"] = applied
    payload["personalizationInfo"] = {
        "modelReady": details["validationPassed"], "applied": applied,
        "reason": "rf_prediction" if applied else details["reason"],
        "label": "내 취향 반영" if applied else None,
    }
    if applied:
        payload["recommendedRouteId"] = max(cards, key=lambda card: card["estimatedStars"])["id"]
    for card in cards:
        active = applied and card["id"] == payload["recommendedRouteId"]
        card["personalizationApplied"] = active
        card["personalizationLabel"] = "내 취향 반영" if active else None
    return payload
