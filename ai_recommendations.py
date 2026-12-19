"""AI-assisted inventory recommendations for StockSwap."""

from __future__ import annotations

import json
import re
from typing import Any


MISSING_KEY_MESSAGE = "Anthropic API key is not configured."


def rule_based_recommendation(inventory: dict[str, Any]) -> dict[str, Any]:
    quantity = max(int(inventory["quantity"]), 0)
    original_price = max(float(inventory["original_price"]), 0.0)
    days_remaining = int(inventory["days_remaining"])
    target_areas = [area for area in inventory.get("target_areas", []) if area]

    if days_remaining <= 0:
        discount = 100.0
        urgency = "High"
        quantity_to_list = 0
        quantity_to_hold = quantity
        target_area = target_areas[0] if target_areas else "No target area selected"
        explanation = (
            "The product is expired or has no remaining shelf life. "
            "It should not be sold as active inventory; hold it for disposal or compliance review."
        )
        return {
            "recommended_discount_percent": discount,
            "recommended_selling_price": 0.0,
            "quantity_to_list": quantity_to_list,
            "quantity_to_hold": quantity_to_hold,
            "suggested_target_area": target_area,
            "urgency": urgency,
            "explanation": explanation,
            "source": "Rule-based fallback",
        }

    if days_remaining <= 7:
        discount = 35.0
        urgency = "High"
    elif days_remaining <= 30:
        discount = 20.0
        urgency = "Medium"
    elif days_remaining <= 60:
        discount = 10.0
        urgency = "Medium"
    else:
        discount = 5.0
        urgency = "Low"

    quantity_to_hold = quantity // 10 if quantity >= 100 else 0
    quantity_to_list = quantity - quantity_to_hold
    suggested_price = round(original_price * (1 - discount / 100), 2)

    if target_areas:
        target_area = ", ".join(target_areas)
        area_explanation = "Selected target areas: " + ", ".join(target_areas) + "."
    else:
        target_area = "No target area selected"
        area_explanation = (
            "No target area was selected, so a specific selling area cannot be recommended "
            "without sufficient area information."
        )

    explanation = (
        f"{urgency} urgency based on {days_remaining} days remaining. "
        f"The rule-based suggestion applies a {discount:.0f}% discount and holds "
        f"{quantity_to_hold} unit(s). {area_explanation} This is a rules-based estimate, "
        "not a claim of local market demand."
    )
    return {
        "recommended_discount_percent": discount,
        "recommended_selling_price": suggested_price,
        "quantity_to_list": quantity_to_list,
        "quantity_to_hold": quantity_to_hold,
        "suggested_target_area": target_area,
        "urgency": urgency,
        "explanation": explanation,
        "source": "Rule-based fallback",
    }


def get_secret(secret_key: str, fallback: dict[str, Any] | None = None) -> str | None:
    try:
        import streamlit as st

        value = st.secrets.get(secret_key)
        if value:
            return str(value)
        if fallback:
            section = st.secrets.get(fallback.get("section", ""), {})
            if isinstance(section, dict) and section.get(fallback.get("key", "")):
                return str(section[fallback["key"]])
    except Exception:
        return None
    return None


def _extract_json(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    parsed = json.loads(cleaned)
    if not isinstance(parsed, dict):
        raise ValueError("AI response was not a JSON object.")
    return parsed


def validate_recommendation(data: dict[str, Any], inventory: dict[str, Any]) -> dict[str, Any]:
    required = {
        "recommended_discount_percent",
        "recommended_selling_price",
        "quantity_to_list",
        "quantity_to_hold",
        "suggested_target_area",
        "urgency",
        "explanation",
    }
    if not required.issubset(data):
        raise ValueError("AI response is missing required fields.")

    quantity = max(int(inventory["quantity"]), 0)
    discount = float(data["recommended_discount_percent"])
    price = float(data["recommended_selling_price"])
    quantity_to_list = int(data["quantity_to_list"])
    quantity_to_hold = int(data["quantity_to_hold"])

    if not 0 <= discount <= 100:
        raise ValueError("Discount must be between 0 and 100.")
    if price < 0:
        raise ValueError("Selling price cannot be negative.")
    if quantity_to_list < 0 or quantity_to_hold < 0:
        raise ValueError("Quantities cannot be negative.")
    if quantity_to_list + quantity_to_hold > quantity:
        raise ValueError("Listed and held quantities cannot exceed available quantity.")
    if int(inventory["days_remaining"]) <= 0 and (quantity_to_list != 0 or price != 0):
        raise ValueError("Expired inventory cannot be recommended for sale.")
    if data["urgency"] not in {"Low", "Medium", "High"}:
        raise ValueError("Urgency must be Low, Medium, or High.")

    explanation = str(data["explanation"]).strip()
    target_area = str(data["suggested_target_area"]).strip()
    if not explanation or not target_area:
        raise ValueError("AI response contains incomplete explanation or target area.")

    return {
        "recommended_discount_percent": round(discount, 2),
        "recommended_selling_price": round(price, 2),
        "quantity_to_list": quantity_to_list,
        "quantity_to_hold": quantity_to_hold,
        "suggested_target_area": target_area,
        "urgency": data["urgency"],
        "explanation": explanation,
        "source": "Anthropic Claude",
    }


def generate_recommendation(inventory: dict[str, Any]) -> dict[str, Any]:
    api_key = get_secret("ANTHROPIC_API_KEY", {"section": "anthropic", "key": "api_key"})
    if not api_key:
        result = rule_based_recommendation(inventory)
        result["explanation"] = MISSING_KEY_MESSAGE + " " + result["explanation"]
        return result

    try:
        import anthropic
    except ImportError:
        result = rule_based_recommendation(inventory)
        result["explanation"] = "Anthropic SDK is unavailable. " + result["explanation"]
        return result

    target_areas = inventory.get("target_areas", [])
    prompt = {
        "product_name": inventory["product_name"],
        "category": inventory["category"],
        "quantity": inventory["quantity"],
        "original_price_per_unit": inventory["original_price"],
        "days_remaining": inventory["days_remaining"],
        "seller_city": inventory["seller_city"],
        "available_target_areas": target_areas,
    }
    system = (
        "You are an inventory recommendation assistant for a B2B marketplace. "
        "Do not invent market demand or claim an area has high demand unless supplied data supports it. "
        "Never recommend selling expired products. Return only valid JSON matching the requested schema."
    )
    user = (
        "Create an inventory recommendation for this data: "
        + json.dumps(prompt)
        + "\nReturn JSON with exactly these keys: "
        "recommended_discount_percent (number), recommended_selling_price (number), "
        "quantity_to_list (integer), quantity_to_hold (integer), suggested_target_area (string), "
        "urgency (Low, Medium, or High), explanation (string). "
        "If no target area is sufficient, set suggested_target_area to "
        "\"No target area selected\" and explain the limitation."
    )

    model = get_secret("ANTHROPIC_MODEL") or "claude-sonnet-4-20250514"
    try:
        client = anthropic.Anthropic(api_key=api_key)
        message = client.messages.create(
            model=model,
            max_tokens=700,
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        text = "".join(block.text for block in message.content if getattr(block, "type", None) == "text")
        return validate_recommendation(_extract_json(text), inventory)
    except Exception as exc:
        result = rule_based_recommendation(inventory)
        result["explanation"] = (
            "AI service unavailable (" + exc.__class__.__name__ + "). " + result["explanation"]
        )
        return result
