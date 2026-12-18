# handler.py
import json
import math
import hashlib
import hmac
import re
import datetime
import decimal
import statistics
import urllib.parse
from typing import Any, Dict, Tuple, Optional

# --------------------------------------------------------------------------- #
#  Checksum & Validation helpers
# --------------------------------------------------------------------------- #
def mod11_cpf_cnpj(value: str) -> bool:
    """Validate Brazilian CPF/CNPJ using Mod‑11 algorithm."""
    digits = re.sub(r'\D', '', value)
    if len(digits) not in (11, 14):
        return False
    weights = list(range(len(digits) - 1, 1, -1))
    sum1 = sum(int(d) * w for d, w in zip(digits[:-1], weights))
    check1 = (11 - (sum1 % 11)) % 11
    if check1 != int(digits[-1]):
        return False
    if len(digits) == 14:
        weights = list(range(len(digits) - 2, 1, -1))
        sum2 = sum(int(d) * w for d, w in zip(digits[:-2], weights))
        check2 = (11 - (sum2 % 11)) % 11
        return check2 == int(digits[-2])
    return True

def crc16_ccitt(data: bytes, poly: int = 0x1021, init: int = 0xFFFF) -> int:
    """Compute CRC‑16‑CCITT (XModem) checksum."""
    crc = init
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = (crc << 1) ^ poly if crc & 0x8000 else crc << 1
            crc &= 0xFFFF
    return crc

def hmac_verify(message: bytes, key: bytes, digest: str) -> bool:
    """Verify HMAC‑SHA256 digest."""
    return hmac.compare_digest(
        hashlib.sha256(key + message).hexdigest(), digest
    )

# --------------------------------------------------------------------------- #
#  Domain logic helpers
# --------------------------------------------------------------------------- #
def _rating_improvement_needed(current: float, target: float) -> float:
    return max(0.0, round(target - current, 2))

def _qna_needed_for_rating(current: float, target: float, per_qna: float = 0.05) -> int:
    diff = target - current
    return math.ceil(diff / per_qna) if diff > 0 else 0

def _sales_lift_estimate(
    current: float, target: float, monthly_sales: float, per_star: float = 0.05
) -> Tuple[float, float]:
    diff = target - current
    lift_pct = diff * per_star
    new_sales = monthly_sales * (1 + lift_pct)
    return round(lift_pct, 4), round(new_sales, 2)

def _fee_breakdown(sales: float, fee_rate: float) -> Dict[str, float]:
    fee = sales * fee_rate
    return {"fee_rate": fee_rate, "fee": round(fee, 2), "net_sales": round(sales - fee, 2)}

def _tax_breakdown(sales: float, tax_rate: float) -> Dict[str, float]:
    tax = sales * tax_rate
    return {"tax_rate": tax_rate, "tax": round(tax, 2), "after_tax": round(sales - tax, 2)}

def _response_plan(
    pending_qna: int,
    avg_time: float,
    target_rate: float = 0.9,
    max_time: float = 30.0,
) -> Dict[str, Any]:
    needed = math.ceil(pending_qna * target_rate)
    return {
        "target_response_rate": target_rate,
        "required_responses": needed,
        "max_response_time_minutes": max_time,
        "current_avg_response_time_minutes": avg_time,
    }

# --------------------------------------------------------------------------- #
#  API client placeholder
# --------------------------------------------------------------------------- #
def _get_api_client(access_token: Optional[str] = None):
    if access_token:
        import httpx  # optional dependency
        return httpx.Client(headers={"Authorization": f"Bearer {access_token}"})
    return None

# --------------------------------------------------------------------------- #
#  Main action dispatcher
# --------------------------------------------------------------------------- #
def execute_action(action: str, payload: Dict[str, Any], tenant_ctx: Dict[str, Any]) -> Dict[str, Any]:
    """Dispatch actions for the Seller Rating Boost Calculator."""
    # Basic payload validation
    required = {"current_rating", "pending_qna", "avg_response_time_minutes",
                "monthly_sales", "target_rating", "response_rate"}
    if not required.issubset(payload):
        raise ValueError("Missing required payload fields")

    current = float(payload["current_rating"])
    target = float(payload["target_rating"])
    pending = int(payload["pending_qna"])
    avg_time = float(payload["avg_response_time_minutes"])
    sales = float(payload["monthly_sales"])
    resp_rate = float(payload["response_rate"])

    result: Dict[str, Any] = {"action": action, "timestamp": datetime.datetime.utcnow().isoformat()}

    if action == "calculate_rating_improvement":
        improvement = _rating_improvement_needed(current, target)
        qna_needed = _qna_needed_for_rating(current, target)
        time_needed_hours = qna_needed * avg_time / 60
        result.update({
            "rating_improvement_needed": improvement,
            "qna_needed": qna_needed,
            "estimated_time_hours": round(time_needed_hours, 2),
        })

    elif action == "estimate_sales_lift":
        lift_pct, new_sales = _sales_lift_estimate(current, target, sales)
        classic = _fee_breakdown(new_sales, 0.11)
        premium = _fee_breakdown(new_sales, 0.19)
        tax_simples = _tax_breakdown(new_sales, 0.15)
        tax_lucro = _tax_breakdown(new_sales, 0.18)
        result.update({
            "sales_lift_percentage": lift_pct,
            "estimated_new_monthly_sales": new_sales,
            "fees": {"classic": classic, "premium": premium},
            "taxes": {"simples": tax_simples, "lucro_presumido": tax_lucro},
        })

    elif action == "suggest_response_plan":
        plan = _response_plan(pending, avg_time)
        result.update({"response_plan": plan})

    else:
        # Unknown action: return payload unchanged
        result.update({"payload": payload})

    # Include API client placeholder if token present
    if tenant_ctx.get("access_token"):
        result["api_client"] = "configured"

    return result

# --------------------------------------------------------------------------- #
#  Webhook handler
# --------------------------------------------------------------------------- #
def handle_webhook(event_type: str, payload: Dict[str, Any], tenant_ctx: Dict[str, Any]) -> Dict[str, Any]:
    """Process Mercado Livre webhook events."""
    handled = False
    action_output: Optional[Dict[str, Any]] = None

    if event_type in {"orders/paid", "order.created"}:
        # Example: use order total to estimate sales lift
        order_total = float(payload.get("total", 0))
        # Build a minimal payload for estimation
        est_payload = {
            "current_rating": 4.2,
            "pending_qna": 0,
            "avg_response_time_minutes": 15,
            "monthly_sales": order_total,
            "target_rating": 4.8,
            "response_rate": 0.8,
        }
        action_output = execute_action("estimate_sales_lift", est_payload, tenant_ctx)
        handled = True

    elif event_type in {"invoice.payment_failed", "PAYMENT_OVERDUE"}:
        # For payment failures, suggest response plan to improve rating
        est_payload = {
            "current_rating": 3.9,
            "pending_qna": 5,
            "avg_response_time_minutes": 20,
            "monthly_sales": 4000,
            "target_rating": 4.5,
            "response_rate": 0.7,
        }
        action_output = execute_action("suggest_response_plan", est_payload, tenant_ctx)
        handled = True

    else:
        # Unhandled event
        handled = False

    return {
        "handled": handled,
        "event_type": event_type,
        "action_output": action_output,
        "timestamp": datetime.datetime.utcnow().isoformat(),
    }