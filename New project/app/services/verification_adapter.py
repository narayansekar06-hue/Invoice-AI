from __future__ import annotations

from collections.abc import Mapping
import re
from typing import Any, Optional

from pydantic import ValidationError

from app.models import VerificationRequest

GENERIC_DESCRIPTION_TOKENS = {
    "charge",
    "charges",
    "fee",
    "fees",
    "goods",
    "item",
    "items",
    "labor",
    "material",
    "materials",
    "misc",
    "miscellaneous",
    "product",
    "products",
    "service",
    "services",
}


class VerificationNormalizationError(ValueError):
    pass


def normalize_verification_request(
    invoice_data: Mapping[str, Any],
    purchase_order_data: Optional[Mapping[str, Any]],
    existing_invoice_numbers: Optional[list[str]] = None,
) -> VerificationRequest:
    normalized_invoice = _normalize_invoice_fields(invoice_data)
    normalized_purchase_order = (
        None if purchase_order_data is None else _normalize_purchase_order_fields(purchase_order_data)
    )

    invoice_line_items = _normalize_line_items_for_matching(invoice_data.get("line_items"), "invoice")
    purchase_order_line_items = (
        None
        if purchase_order_data is None
        else _normalize_line_items_for_matching(
            purchase_order_data.get("line_items"),
            "purchase_order",
        )
    )

    if purchase_order_line_items is None:
        normalized_invoice["line_items"] = _finalize_explicit_line_items(
            invoice_line_items,
            "Invoice",
        )
    else:
        (
            normalized_invoice["line_items"],
            normalized_purchase_order["line_items"],
        ) = _resolve_line_item_identifiers(
            invoice_line_items,
            purchase_order_line_items,
        )

    _ensure_document_is_verification_ready("Invoice", invoice_data, normalized_invoice["line_items"])
    if normalized_purchase_order is not None and purchase_order_data is not None:
        _ensure_document_is_verification_ready(
            "Purchase order",
            purchase_order_data,
            normalized_purchase_order["line_items"],
        )

    try:
        return VerificationRequest(
            invoice=normalized_invoice,
            purchase_order=normalized_purchase_order,
            existing_invoice_numbers=list(existing_invoice_numbers or []),
        )
    except ValidationError as exc:
        raise VerificationNormalizationError(_format_validation_error(exc)) from exc


def _normalize_invoice_fields(invoice_data: Mapping[str, Any]) -> dict[str, Any]:
    normalized_invoice = {
        "invoice_number": _normalized_text(invoice_data.get("invoice_number")),
        "supplier_name": _normalized_text(invoice_data.get("supplier_name")),
        "invoice_date": invoice_data.get("invoice_date"),
        "subtotal": invoice_data.get("subtotal"),
        "tax": invoice_data.get("tax"),
        "total": invoice_data.get("total"),
    }
    missing_fields = [
        field_name
        for field_name in ("invoice_number", "supplier_name", "invoice_date", "subtotal", "tax", "total")
        if _is_missing(normalized_invoice[field_name])
    ]

    if missing_fields:
        raise VerificationNormalizationError(
            "Invoice is not ready for verification. Missing required fields: "
            + ", ".join(missing_fields)
            + "."
        )

    return normalized_invoice


def _normalize_purchase_order_fields(purchase_order_data: Mapping[str, Any]) -> dict[str, Any]:
    normalized_purchase_order = {
        "po_number": _normalized_text(purchase_order_data.get("po_number")),
        "supplier_name": _normalized_text(purchase_order_data.get("supplier_name")),
    }
    missing_fields = [
        field_name
        for field_name in ("po_number", "supplier_name")
        if _is_missing(normalized_purchase_order[field_name])
    ]

    if missing_fields:
        raise VerificationNormalizationError(
            "Purchase order is not ready for verification. Missing required fields: "
            + ", ".join(missing_fields)
            + "."
        )

    return normalized_purchase_order


def _normalize_line_items_for_matching(
    raw_line_items: Any,
    document_label: str,
) -> list[dict[str, Any]]:
    document_title = document_label.replace("_", " ").capitalize()

    if raw_line_items is None:
        raise VerificationNormalizationError(
            f"{document_title} is not ready for verification. Missing verifier-ready line_items."
        )

    if not isinstance(raw_line_items, list):
        raise VerificationNormalizationError(
            f"{document_label}.line_items must be a list before verification can run."
        )

    if not raw_line_items:
        raise VerificationNormalizationError(
            f"{document_title} is not ready for verification. Missing verifier-ready line_items."
        )

    normalized_line_items: list[dict[str, Any]] = []
    item_errors: list[str] = []

    for index, raw_line_item in enumerate(raw_line_items):
        if not isinstance(raw_line_item, Mapping):
            item_errors.append(f"{document_label}.line_items[{index}] must be an object.")
            continue

        normalized_line_item = {
            "explicit_identifier": _normalized_text(_pick_first(raw_line_item, "sku", "item_code")),
            "description": _normalized_text(raw_line_item.get("description")),
            "description_match_key": _pick_first(raw_line_item, "description_match_key"),
            "quantity": raw_line_item.get("quantity"),
            "unit_price": raw_line_item.get("unit_price"),
            "total_price": _pick_first(raw_line_item, "total_price", "line_total"),
        }
        if _is_missing(normalized_line_item["description_match_key"]):
            normalized_line_item["description_match_key"] = _build_description_match_key(
                normalized_line_item["description"]
            )
        missing_fields = [
            field_name
            for field_name, value in (
                ("quantity", normalized_line_item["quantity"]),
                ("unit_price", normalized_line_item["unit_price"]),
                ("total_price/line_total", normalized_line_item["total_price"]),
            )
            if _is_missing(value)
        ]
        if _is_missing(normalized_line_item["explicit_identifier"]) and _is_missing(
            normalized_line_item["description"]
        ):
            missing_fields.append("sku/item_code or description")

        if missing_fields:
            item_errors.append(
                f"{document_label}.line_items[{index}] is missing required fields: "
                + ", ".join(missing_fields)
                + "."
            )
            continue

        normalized_line_items.append(normalized_line_item)

    if item_errors:
        raise VerificationNormalizationError(
            f"{document_label.replace('_', ' ').capitalize()} is not ready for verification. "
            + " ".join(item_errors)
        )

    return normalized_line_items


def _resolve_line_item_identifiers(
    invoice_line_items: list[dict[str, Any]],
    purchase_order_line_items: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if _all_line_items_have_explicit_identifiers(invoice_line_items) and _all_line_items_have_explicit_identifiers(
        purchase_order_line_items
    ):
        return (
            _finalize_explicit_line_items(invoice_line_items, "Invoice"),
            _finalize_explicit_line_items(purchase_order_line_items, "Purchase order"),
        )

    return _finalize_description_fallback_line_items(
        invoice_line_items,
        purchase_order_line_items,
    )


def _all_line_items_have_explicit_identifiers(line_items: list[dict[str, Any]]) -> bool:
    return all(not _is_missing(item.get("explicit_identifier")) for item in line_items)


def _finalize_explicit_line_items(
    line_items: list[dict[str, Any]],
    document_title: str,
) -> list[dict[str, Any]]:
    finalized_line_items: list[dict[str, Any]] = []
    missing_identifier_indexes: list[str] = []

    for index, line_item in enumerate(line_items):
        identifier = _normalized_text(line_item.get("explicit_identifier"))
        if _is_missing(identifier):
            missing_identifier_indexes.append(str(index))
            continue

        finalized_line_items.append(
            {
                "sku": identifier,
                "description": _normalized_text(line_item.get("description")),
                "quantity": line_item.get("quantity"),
                "unit_price": line_item.get("unit_price"),
                "total_price": line_item.get("total_price"),
            }
        )

    if missing_identifier_indexes:
        raise VerificationNormalizationError(
            f"{document_title} is not ready for verification. "
            + "Description-based fallback matching requires a purchase order with uniquely matching descriptions. "
            + f"Missing explicit identifiers for line_items at indexes: {', '.join(missing_identifier_indexes)}."
        )

    return finalized_line_items


def _finalize_description_fallback_line_items(
    invoice_line_items: list[dict[str, Any]],
    purchase_order_line_items: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if len(invoice_line_items) != len(purchase_order_line_items):
        raise VerificationNormalizationError(
            "Verification is blocked because description-based fallback matching only supports clearly structured documents with the same number of line_items."
        )

    invoice_description_map = _build_unique_description_map(invoice_line_items, "Invoice")
    purchase_order_description_map = _build_unique_description_map(
        purchase_order_line_items,
        "Purchase order",
    )

    if set(invoice_description_map) != set(purchase_order_description_map):
        raise VerificationNormalizationError(
            "Verification is blocked because description-based fallback matching could not align invoice and purchase order line_items uniquely."
        )

    return (
        _finalize_line_items_with_description_keys(invoice_line_items),
        _finalize_line_items_with_description_keys(purchase_order_line_items),
    )


def _build_unique_description_map(
    line_items: list[dict[str, Any]],
    document_title: str,
) -> dict[str, dict[str, Any]]:
    description_map: dict[str, dict[str, Any]] = {}

    for index, line_item in enumerate(line_items):
        description_key = _normalized_text(line_item.get("description_match_key"))
        if _is_missing(description_key):
            raise VerificationNormalizationError(
                f"{document_title} is not ready for verification. Description-based fallback matching is too ambiguous for line_items[{index}]."
            )
        if description_key in description_map:
            raise VerificationNormalizationError(
                f"{document_title} is not ready for verification. Description-based fallback matching requires unique line item descriptions."
            )
        description_map[description_key] = line_item

    return description_map


def _finalize_line_items_with_description_keys(
    line_items: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    finalized_line_items: list[dict[str, Any]] = []
    for line_item in line_items:
        description_key = _normalized_text(line_item.get("description_match_key"))
        finalized_line_items.append(
            {
                "sku": f"DESC::{description_key}",
                "description": _normalized_text(line_item.get("description")),
                "quantity": line_item.get("quantity"),
                "unit_price": line_item.get("unit_price"),
                "total_price": line_item.get("total_price"),
            }
        )

    return finalized_line_items


def _ensure_document_is_verification_ready(
    document_title: str,
    document_data: Mapping[str, Any],
    normalized_line_items: list[dict[str, Any]],
) -> None:
    blocked_reasons = _normalized_blocked_reasons(document_data.get("verification_blocked_reasons"))

    if not normalized_line_items:
        blocked_reasons.insert(0, "Missing verifier-ready line_items.")

    if blocked_reasons:
        raise VerificationNormalizationError(
            f"{document_title} is not ready for verification. " + " ".join(blocked_reasons)
        )


def _normalized_blocked_reasons(raw_value: Any) -> list[str]:
    if raw_value is None:
        return []

    if isinstance(raw_value, str):
        stripped_value = raw_value.strip()
        return [stripped_value] if stripped_value else []

    if isinstance(raw_value, list):
        normalized_reasons = []
        for item in raw_value:
            stripped_value = str(item).strip()
            if stripped_value:
                normalized_reasons.append(stripped_value)
        return normalized_reasons

    stripped_value = str(raw_value).strip()
    return [stripped_value] if stripped_value else []


def _pick_first(values: Mapping[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in values and not _is_missing(values.get(key)):
            return values.get(key)
    return None


def _normalized_text(value: Any) -> Any:
    if isinstance(value, str):
        stripped_value = value.strip()
        return stripped_value or None
    return value


def _build_description_match_key(description: Any) -> Optional[str]:
    normalized_description = _normalized_text(description)
    if _is_missing(normalized_description):
        return None

    tokens = re.findall(r"[a-z0-9]+", str(normalized_description).lower())
    if len(tokens) < 2:
        return None
    if sum(len(token) for token in tokens) < 10:
        return None

    meaningful_tokens = [
        token for token in tokens if len(token) > 2 and token not in GENERIC_DESCRIPTION_TOKENS
    ]
    if len(meaningful_tokens) < 2:
        return None

    return "-".join(tokens)


def _is_missing(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip() == ""
    return False


def _format_validation_error(error: ValidationError) -> str:
    formatted_errors = []
    for detail in error.errors():
        location = ".".join(str(part) for part in detail.get("loc", ()))
        message = detail.get("msg", "Invalid value.")
        formatted_errors.append(f"{location}: {message}")

    return "Verification is blocked because the normalized payload is invalid. " + " ".join(
        formatted_errors
    )
