# test_handler.py
import pytest
from datetime import datetime, timezone
from handler import execute_action, handle_webhook

# --------------------------------------------------------------------------- #
# Helper to compare timestamps loosely (they should be ISO strings)
def _is_iso_timestamp(val: str) -> bool:
    try:
        datetime.fromisoformat(val)
        return True
    except Exception:
        return False

# --------------------------------------------------------------------------- #
def test_calculate_rating_improvement_basic():
    payload = {
        "current_rating": 4.2,
        "pending_qna": 12,
        "avg_response_time_minutes": 15,
        "monthly_sales": 5000,
        "target_rating": 4.8,
        "response_rate": 0.8,
    }
    out = execute_action("calculate_rating_improvement", payload, {})
    # basic structure
    assert out["action"] == "calculate_rating_improvement"
    assert _is_iso_timestamp(out["timestamp"])
    # numeric invariants
    assert out["rating_improvement_needed"] == 0.6
    assert out["qna_needed"] == 12
    assert out["estimated_time_hours"] == 3.0

# --------------------------------------------------------------------------- #
def test_secondary_actions_edge_cases():
    # ---- estimate_sales_lift ----
    payload_lift = {
        "current_rating": 2.0,
        "pending_qna": 5,
        "avg_response_time_minutes": 20,
        "monthly_sales": 10000,
        "target_rating": 5.0,
        "response_rate": 0.5,
    }
    out_lift = execute_action("estimate_sales_lift", payload_lift, {"access_token": "tok"})
    assert out_lift["action"] == "estimate_sales_lift"
    assert out_lift["sales_lift_percentage"] == 0.15  # (5-2)*0.05
    assert out_lift["estimated_new_monthly_sales"] == 11500.0
    # fee breakdowns
    classic = out_lift["fees"]["classic"]
    assert classic["fee_rate"] == 0.11
    assert classic["fee"] == round(11500 * 0.11, 2)
    assert classic["net_sales"] == round(11500 * (1 - 0.11), 2)
    premium = out_lift["fees"]["premium"]
    assert premium["fee_rate"] == 0.19
    # tax breakdowns
    simples = out_lift["taxes"]["simples"]
    assert simples["tax_rate"] == 0.15
    assert simples["tax"] == round(11500 * 0.15, 2)
    # api_client flag from tenant_ctx
    assert out_lift["api_client"] == "configured"

    # ---- suggest_response_plan (edge: zero pending) ----
    payload_plan = {
        "current_rating": 4.5,
        "pending_qna": 0,
        "avg_response_time_minutes": 10,
        "monthly_sales": 2000,
        "target_rating": 4.9,
        "response_rate": 0.9,
    }
    out_plan = execute_action("suggest_response_plan", payload_plan, {})
    plan = out_plan["response_plan"]
    assert plan["required_responses"] == 0
    assert plan["target_response_rate"] == 0.9
    assert plan["max_response_time_minutes"] == 30.0
    assert plan["current_avg_response_time_minutes"] == 10

# --------------------------------------------------------------------------- #
def test_handle_webhook_orders_paid():
    event_type = "orders/paid"
    payload = {"total": 8000}
    ctx = {}
    result = handle_webhook(event_type, payload, ctx)
    assert result["handled"] is True
    assert result["event_type"] == event_type
    action_out = result["action_output"]
    assert action_out is not None
    assert action_out["action"] == "estimate_sales_lift"
    # lift based on default diff (4.8-4.2)=0.6 => 3% lift
    expected_sales = round(8000 * 1.03, 2)
    assert action_out["estimated_new_monthly_sales"] == expected_sales

# --------------------------------------------------------------------------- #
def test_invalid_and_boundary_payloads():
    # Missing required field -> ValueError
    incomplete = {
        "current_rating": 4.0,
        "pending_qna": 5,
        # "avg_response_time_minutes" missing
        "monthly_sales": 3000,
        "target_rating": 4.5,
        "response_rate": 0.7,
    }
    with pytest.raises(ValueError):
        execute_action("calculate_rating_improvement", incomplete, {})

    # All zero values – should return zeros without error
    zero_payload = {
        "current_rating": 0,
        "pending_qna": 0,
        "avg_response_time_minutes": 0,
        "monthly_sales": 0,
        "target_rating": 0,
        "response_rate": 0,
    }
    out_zero = execute_action("calculate_rating_improvement", zero_payload, {})
    assert out_zero["rating_improvement_needed"] == 0.0
    assert out_zero["qna_needed"] == 0
    assert out_zero["estimated_time_hours"] == 0.0

    # Unknown action – payload should be echoed back
    unknown_payload = {
        "current_rating": 3.0,
        "pending_qna": 1,
        "avg_response_time_minutes": 5,
        "monthly_sales": 100,
        "target_rating": 4.0,
        "response_rate": 0.5,
    }
    out_unknown = execute_action("unknown_action", unknown_payload, {})
    assert out_unknown["payload"] == unknown_payload
    assert out_unknown["action"] == "unknown_action"