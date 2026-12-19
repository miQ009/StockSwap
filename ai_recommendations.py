"""AI-assisted inventory recommendations for StockSwap.

Works with any key llm.py understands (Gemini, Claude or OpenAI) and falls back to rules.
"""

from __future__ import annotations

import json
from typing import Any

import llm

MISSING_KEY_MESSAGE = "No AI key is set up, so this is a rules-based estimate."

RECOMMENDATION_SCHEMA = {
    "type": "object",
    "properties": {
        "recommended_discount_percent": {"type": "number"},
        "recommended_selling_price": {"type": "number"},
        "quantity_to_list": {"type": "integer"},
        "quantity_to_hold": {"type": "integer"},
        "suggested_target_area": {"type": "string"},
        "urgency": {"type": "string", "enum": ["Low", "Medium", "High"]},
        "explanation": {"type": "string"},
    },
    "required": ["recommended_discount_percent", "recommended_selling_price", "quantity_to_list",
                 "quantity_to_hold", "suggested_target_area", "urgency", "explanation"],
}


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
        "source": "AI",
    }


def generate_recommendation(inventory: dict[str, Any]) -> dict[str, Any]:
    status = llm.status()
    if not status["ready"]:
        result = rule_based_recommendation(inventory)
        result["explanation"] = MISSING_KEY_MESSAGE + " " + result["explanation"]
        return result

    prompt = {
        "product_name": inventory["product_name"],
        "category": inventory["category"],
        "quantity": inventory["quantity"],
        "original_price_per_unit": inventory["original_price"],
        "days_remaining": inventory["days_remaining"],
        "seller_city": inventory["seller_city"],
        "available_target_areas": inventory.get("target_areas", []),
    }
    system = (
        "You are an inventory pricing assistant for a B2B marketplace in Pakistan; prices are in rupees. "
        "Do not invent market demand or claim an area has high demand unless supplied data supports it. "
        "Never recommend selling expired products. quantity_to_list + quantity_to_hold must not exceed quantity. "
        "If no target area is given, set suggested_target_area to \"No target area selected\". "
        "Keep the explanation to two or three sentences."
    )
    try:
        data = llm.generate_json(system, "Recommend a discount and quantities for: " + json.dumps(prompt),
                                 RECOMMENDATION_SCHEMA)
        result = validate_recommendation(data, inventory)
    except llm.AIError as exc:
        result = rule_based_recommendation(inventory)
        result["explanation"] = f"{exc} Rules-based estimate instead. " + result["explanation"]
        return result
    except (ValueError, TypeError, KeyError):
        result = rule_based_recommendation(inventory)
        result["explanation"] = "The AI reply could not be used. Rules-based estimate instead. " + result["explanation"]
        return result
    result["provider"] = status["provider"]
    return result
