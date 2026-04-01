from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Optional

from app.services.extraction.models import DocumentType
from app.services.extraction.parsers.base import ParsedDocumentResult, StructuredDocumentParser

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


class RuleBasedStructuredParser(StructuredDocumentParser):
    def parse(self, document_type: DocumentType, raw_text: str) -> ParsedDocumentResult:
        if document_type == DocumentType.INVOICE:
            return self._parse_invoice(raw_text)

        return self._parse_purchase_order(raw_text)

    def _parse_invoice(self, raw_text: str) -> ParsedDocumentResult:
        extracted_data = {"line_items": []}
        warnings = []
        confidence_notes = []
        lines = self._normalized_lines(raw_text)

        invoice_number = self._match_labeled_text(
            raw_text,
            [
                r"invoice\s+(?:number|num|no\.?)\s*[:#-]?\s*([A-Z0-9][A-Z0-9._/-]*)",
                r"\binv(?:oice)?\s+(?:number|num|no\.?)\s*[:#-]?\s*([A-Z0-9][A-Z0-9._/-]*)",
                r"\binv(?:oice)?\s*#\s*([A-Z0-9][A-Z0-9._/-]*)",
            ],
        )
        if invoice_number:
            extracted_data["invoice_number"] = invoice_number
            confidence_notes.append("High confidence: invoice number matched a labeled field.")
        else:
            warnings.append("Missing invoice_number from extracted text.")

        supplier_name, used_supplier_fallback = self._extract_supplier_name(lines, raw_text)
        if supplier_name:
            extracted_data["supplier_name"] = supplier_name
            if used_supplier_fallback:
                confidence_notes.append(
                    "Low confidence: supplier_name was inferred from the document header."
                )
            else:
                confidence_notes.append("High confidence: supplier_name matched a labeled field.")
        else:
            warnings.append("Missing supplier_name from extracted text.")

        invoice_date = self._match_labeled_date(
            raw_text,
            [
                r"invoice\s+date\s*[:#-]?\s*([A-Z0-9,/\- ]+)",
                r"date\s*[:#-]?\s*([A-Z0-9,/\- ]+)",
            ],
        )
        if invoice_date:
            extracted_data["invoice_date"] = invoice_date
            confidence_notes.append("High confidence: invoice_date matched a labeled field.")
        else:
            warnings.append("Missing invoice_date from extracted text.")

        self._store_currency(raw_text, extracted_data, warnings, confidence_notes)

        subtotal = self._match_labeled_amount(raw_text, [r"subtotal\s*[:#-]?\s*([$€£]?\s*[\d,]+(?:\.\d{2})?)"])
        tax = self._match_labeled_amount(raw_text, [r"tax\s*[:#-]?\s*([$€£]?\s*[\d,]+(?:\.\d{2})?)"])
        total = self._match_labeled_amount(
            raw_text,
            [
                r"(?m)^\s*total\s*[:#-]?\s*([$€£]?\s*[\d,]+(?:\.\d{2})?)\s*$",
                r"amount\s+due\s*[:#-]?\s*([$€£]?\s*[\d,]+(?:\.\d{2})?)",
            ],
        )
        recovered_tax = self._recover_tax_from_totals(subtotal, tax, total)
        if recovered_tax is not None:
            tax = recovered_tax

        self._store_amount("subtotal", subtotal, extracted_data, warnings, confidence_notes)
        if recovered_tax is not None:
            extracted_data["tax"] = recovered_tax
            warnings.append("Recovered tax from total - subtotal. Review this derived value.")
            confidence_notes.append("Medium confidence: tax was recovered from total - subtotal.")
        else:
            self._store_amount("tax", tax, extracted_data, warnings, confidence_notes)
        self._store_amount("total", total, extracted_data, warnings, confidence_notes)

        (
            line_items,
            line_item_notes,
            line_item_warnings,
            verification_blocked_reasons,
        ) = self._extract_line_items(lines)
        extracted_data["line_items"] = line_items
        warnings.extend(line_item_warnings)
        if line_items:
            confidence_notes.extend(line_item_notes)
        if verification_blocked_reasons:
            extracted_data["verification_blocked_reasons"] = verification_blocked_reasons

        status = "complete" if not warnings else "partial"
        return ParsedDocumentResult(
            status=status,
            extracted_data=extracted_data,
            warnings=warnings,
            confidence_notes=confidence_notes,
        )

    def _parse_purchase_order(self, raw_text: str) -> ParsedDocumentResult:
        extracted_data = {"line_items": []}
        warnings = []
        confidence_notes = []
        lines = self._normalized_lines(raw_text)

        po_number = self._match_labeled_text(
            raw_text,
            [
                r"(?:purchase\s+order|po)\s+(?:number|no\.?)\s*[:#-]?\s*([A-Z0-9-]+)",
                r"(?:purchase\s+order|po)\s*#\s*([A-Z0-9-]+)",
            ],
        )
        if po_number:
            extracted_data["po_number"] = po_number
            confidence_notes.append("High confidence: po_number matched a labeled field.")
        else:
            warnings.append("Missing po_number from extracted text.")

        supplier_name, used_supplier_fallback = self._extract_supplier_name(lines, raw_text)
        if supplier_name:
            extracted_data["supplier_name"] = supplier_name
            if used_supplier_fallback:
                confidence_notes.append(
                    "Low confidence: supplier_name was inferred from the document header."
                )
            else:
                confidence_notes.append("High confidence: supplier_name matched a labeled field.")
        else:
            warnings.append("Missing supplier_name from extracted text.")

        order_date = self._match_labeled_date(
            raw_text,
            [
                r"order\s+date\s*[:#-]?\s*([A-Z0-9,/\- ]+)",
                r"po\s+date\s*[:#-]?\s*([A-Z0-9,/\- ]+)",
                r"date\s*[:#-]?\s*([A-Z0-9,/\- ]+)",
            ],
        )
        if order_date:
            extracted_data["order_date"] = order_date
            confidence_notes.append("High confidence: order_date matched a labeled field.")
        else:
            warnings.append("Missing order_date from extracted text.")

        self._store_currency(raw_text, extracted_data, warnings, confidence_notes)

        subtotal = self._match_labeled_amount(raw_text, [r"subtotal\s*[:#-]?\s*([$€£]?\s*[\d,]+(?:\.\d{2})?)"])
        tax = self._match_labeled_amount(raw_text, [r"tax\s*[:#-]?\s*([$€£]?\s*[\d,]+(?:\.\d{2})?)"])
        total = self._match_labeled_amount(
            raw_text,
            [r"(?m)^\s*total\s*[:#-]?\s*([$€£]?\s*[\d,]+(?:\.\d{2})?)\s*$"],
        )
        recovered_tax = self._recover_tax_from_totals(subtotal, tax, total)
        if recovered_tax is not None:
            tax = recovered_tax

        self._store_amount("subtotal", subtotal, extracted_data, warnings, confidence_notes)
        if recovered_tax is not None:
            extracted_data["tax"] = recovered_tax
            warnings.append("Recovered tax from total - subtotal. Review this derived value.")
            confidence_notes.append("Medium confidence: tax was recovered from total - subtotal.")
        else:
            self._store_amount("tax", tax, extracted_data, warnings, confidence_notes)
        self._store_amount("total", total, extracted_data, warnings, confidence_notes)

        (
            line_items,
            line_item_notes,
            line_item_warnings,
            verification_blocked_reasons,
        ) = self._extract_line_items(lines)
        extracted_data["line_items"] = line_items
        warnings.extend(line_item_warnings)
        if line_items:
            confidence_notes.extend(line_item_notes)
        if verification_blocked_reasons:
            extracted_data["verification_blocked_reasons"] = verification_blocked_reasons

        status = "complete" if not warnings else "partial"
        return ParsedDocumentResult(
            status=status,
            extracted_data=extracted_data,
            warnings=warnings,
            confidence_notes=confidence_notes,
        )

    def _extract_supplier_name(self, lines: list[str], raw_text: str) -> tuple[Optional[str], bool]:
        labeled_supplier = self._match_labeled_text(
            raw_text,
            [
                r"supplier(?:\s+name)?\s*[:#-]?\s*([A-Za-z][^\n]+)",
                r"vendor(?:\s+name)?\s*[:#-]?\s*([A-Za-z][^\n]+)",
            ],
        )
        if labeled_supplier:
            return labeled_supplier, False

        ignored_words = (
            "invoice",
            "purchase order",
            "subtotal",
            "tax",
            "total",
            "date",
            "qty",
            "quantity",
            "description",
            "unit price",
            "line total",
            "item",
            "sku",
            "po number",
            "invoice number",
        )

        for line in lines[:8]:
            lowered = line.lower()
            if any(word in lowered for word in ignored_words):
                continue
            if sum(character.isdigit() for character in line) > 3:
                continue
            if len(line.split()) < 2:
                continue
            return line, True

        return None, False

    def _extract_line_items(
        self,
        lines: list[str],
    ) -> tuple[list[dict[str, object]], list[str], list[str], list[str]]:
        header_index = None
        header_mode: Optional[str] = None

        for index, line in enumerate(lines):
            detected_header_mode = self._detect_line_item_header_mode(line)
            if detected_header_mode is not None:
                header_index = index
                header_mode = detected_header_mode
                break

        if header_index is None or header_mode is None:
            return (
                [],
                [],
                ["No clearly structured line items were detected. Review line_items manually."],
                ["Line items are missing or ambiguously parsed. Review line_items before verification."],
            )

        line_items = []
        notes = self._line_item_header_notes(header_mode)
        warnings: list[str] = []
        verification_blocked_reasons: list[str] = []
        ambiguous_line_count = 0
        used_continuation_merge = False

        index = header_index + 1
        while index < len(lines):
            line = lines[index]
            lowered = line.lower()
            if not line:
                index += 1
                continue
            if self._starts_summary_section(lowered):
                break

            parsed_line_item = self._parse_line_item_line(line, header_mode)
            if parsed_line_item:
                line_items.append(parsed_line_item)
                index += 1
                continue

            if index + 1 < len(lines):
                merged_line = self._try_merge_line_item_continuation(line, lines[index + 1])
                if merged_line is not None:
                    parsed_line_item = self._parse_line_item_line(merged_line, header_mode)
                    if parsed_line_item:
                        line_items.append(parsed_line_item)
                        used_continuation_merge = True
                        index += 2
                        continue

            if self._looks_like_line_item_candidate(line):
                ambiguous_line_count += 1

            index += 1

        if used_continuation_merge:
            notes.append(
                "Medium confidence: merged a simple continuation line into a line item description."
            )

        if header_mode == "description_only" and line_items:
            description_keys = [item.get("description_match_key") for item in line_items]
            missing_description_keys = [key for key in description_keys if not key]
            if missing_description_keys:
                warnings.append(
                    "Description-based fallback matching is too weak for one or more line items. Review line_items before verification."
                )
                verification_blocked_reasons.append(
                    "Description-based fallback matching is too ambiguous for one or more line items."
                )
            elif len(description_keys) != len(set(str(key) for key in description_keys)):
                warnings.append(
                    "Description-based fallback matching found duplicate line item descriptions. Review line_items before verification."
                )
                verification_blocked_reasons.append(
                    "Description-based fallback matching is ambiguous because line item descriptions are duplicated."
                )

        if ambiguous_line_count:
            warnings.append(
                f"{ambiguous_line_count} line item row(s) could not be parsed reliably. Review line_items before verification."
            )
            verification_blocked_reasons.append(
                "One or more line items could not be parsed reliably. Review line_items before verification."
            )

        if not line_items:
            warnings.append("No clearly structured line items were detected. Review line_items manually.")
            verification_blocked_reasons.append(
                "Line items are missing or ambiguously parsed. Review line_items before verification."
            )

        return line_items, notes, warnings, verification_blocked_reasons

    def _parse_line_item_line(self, line: str, header_mode: str) -> Optional[dict[str, object]]:
        if header_mode == "description_only":
            return self._parse_description_only_line_item_line(line)

        split_columns = [column.strip() for column in re.split(r"\s{2,}|\t+", line) if column.strip()]
        if len(split_columns) >= 5:
            return self._build_line_item_from_columns(split_columns)

        regex_match = re.match(
            r"^(?P<code>\S+)\s+(?P<description>.+?)\s+(?P<quantity>\d+(?:\.\d+)?)\s+(?P<unit_price>[$€£]?[\d,]+(?:\.\d{2})?)\s+(?P<line_total>[$€£]?[\d,]+(?:\.\d{2})?)$",
            line,
        )
        if not regex_match:
            return None

        return self._build_line_item(
            regex_match.group("code"),
            regex_match.group("description"),
            regex_match.group("quantity"),
            regex_match.group("unit_price"),
            regex_match.group("line_total"),
        )

    def _parse_description_only_line_item_line(self, line: str) -> Optional[dict[str, object]]:
        split_columns = [column.strip() for column in re.split(r"\s{2,}|\t+", line) if column.strip()]
        if len(split_columns) >= 4:
            return self._build_description_only_line_item(
                " ".join(split_columns[:-3]),
                split_columns[-3],
                split_columns[-2],
                split_columns[-1],
            )

        regex_match = re.match(
            r"^(?P<description>.+?)\s+(?P<quantity>\d+(?:\.\d+)?)\s+(?P<unit_price>[$€£]?[\d,]+(?:\.\d{2})?)\s+(?P<line_total>[$€£]?[\d,]+(?:\.\d{2})?)$",
            line,
        )
        if not regex_match:
            return None

        return self._build_description_only_line_item(
            regex_match.group("description"),
            regex_match.group("quantity"),
            regex_match.group("unit_price"),
            regex_match.group("line_total"),
        )

    def _build_line_item_from_columns(self, columns: list[str]) -> Optional[dict[str, object]]:
        if len(columns) < 5:
            return None

        return self._build_line_item(
            columns[0],
            " ".join(columns[1:-3]),
            columns[-3],
            columns[-2],
            columns[-1],
        )

    def _build_line_item(
        self,
        sku: str,
        description: str,
        quantity_text: str,
        unit_price_text: str,
        total_price_text: str,
    ) -> Optional[dict[str, object]]:
        quantity = self._parse_amount(quantity_text)
        unit_price = self._parse_amount(unit_price_text)
        total_price = self._parse_amount(total_price_text)
        normalized_sku = sku.strip().strip(":")

        if (
            quantity is None
            or unit_price is None
            or total_price is None
            or not self._looks_like_sku(normalized_sku)
        ):
            return None

        return {
            "sku": normalized_sku,
            "description": description.strip() or None,
            "quantity": quantity,
            "unit_price": unit_price,
            "total_price": total_price,
        }

    def _build_description_only_line_item(
        self,
        description: str,
        quantity_text: str,
        unit_price_text: str,
        total_price_text: str,
    ) -> Optional[dict[str, object]]:
        normalized_description = description.strip()
        quantity = self._parse_amount(quantity_text)
        unit_price = self._parse_amount(unit_price_text)
        total_price = self._parse_amount(total_price_text)

        if (
            not normalized_description
            or quantity is None
            or unit_price is None
            or total_price is None
        ):
            return None

        line_item = {
            "description": normalized_description,
            "quantity": quantity,
            "unit_price": unit_price,
            "total_price": total_price,
            "matching_basis": "description",
        }
        description_match_key = self._build_description_match_key(normalized_description)
        if description_match_key is not None:
            line_item["description_match_key"] = description_match_key

        return line_item

    def _store_amount(
        self,
        field_name: str,
        value: Optional[float],
        extracted_data: dict[str, object],
        warnings: list[str],
        confidence_notes: list[str],
    ) -> None:
        if value is None:
            warnings.append(f"Missing {field_name} from extracted text.")
            return

        extracted_data[field_name] = value
        confidence_notes.append(f"High confidence: {field_name} matched a labeled amount.")

    def _recover_tax_from_totals(
        self,
        subtotal: Optional[float],
        tax: Optional[float],
        total: Optional[float],
    ) -> Optional[float]:
        if tax is not None or subtotal is None or total is None:
            return None

        recovered_tax = Decimal(str(total)) - Decimal(str(subtotal))
        if recovered_tax < 0:
            return None

        return float(recovered_tax.quantize(Decimal("0.01")))

    def _store_currency(
        self,
        raw_text: str,
        extracted_data: dict[str, object],
        warnings: list[str],
        confidence_notes: list[str],
    ) -> None:
        currency, source = self._extract_currency(raw_text)
        if currency is None:
            warnings.append("Missing currency from extracted text.")
            return

        extracted_data["currency"] = currency
        if source == "code":
            confidence_notes.append("High confidence: currency matched an explicit currency code.")
        else:
            confidence_notes.append("Medium confidence: currency was inferred from amount symbols.")

    def _match_labeled_text(self, raw_text: str, patterns: list[str]) -> Optional[str]:
        for pattern in patterns:
            match = re.search(pattern, raw_text, flags=re.IGNORECASE)
            if match:
                return match.group(1).strip().strip(":")
        return None

    def _match_labeled_date(self, raw_text: str, patterns: list[str]) -> Optional[str]:
        raw_value = self._match_labeled_text(raw_text, patterns)
        if not raw_value:
            return None
        return self._normalize_date(raw_value)

    def _match_labeled_amount(self, raw_text: str, patterns: list[str]) -> Optional[float]:
        raw_value = self._match_labeled_text(raw_text, patterns)
        if not raw_value:
            return None
        return self._parse_amount(raw_value)

    def _extract_currency(self, raw_text: str) -> tuple[Optional[str], Optional[str]]:
        code_match = re.search(r"\b(USD|EUR|GBP|CAD|AUD)\b", raw_text, flags=re.IGNORECASE)
        if code_match:
            return code_match.group(1).upper(), "code"

        if "$" in raw_text:
            return "USD", "symbol"
        if "€" in raw_text:
            return "EUR", "symbol"
        if "£" in raw_text:
            return "GBP", "symbol"
        return None, None

    def _normalize_date(self, raw_value: str) -> Optional[str]:
        cleaned_value = " ".join(raw_value.strip().split())
        for date_format in (
            "%Y-%m-%d",
            "%m/%d/%Y",
            "%m/%d/%y",
            "%d/%m/%Y",
            "%d-%m-%Y",
            "%B %d, %Y",
            "%b %d, %Y",
        ):
            try:
                return datetime.strptime(cleaned_value, date_format).date().isoformat()
            except ValueError:
                continue
        return None

    def _parse_amount(self, raw_value: str) -> Optional[float]:
        cleaned_value = raw_value.replace(",", "").replace("$", "").replace("€", "").replace("£", "").strip()
        try:
            return float(Decimal(cleaned_value))
        except (InvalidOperation, ValueError):
            return None

    def _looks_like_sku(self, raw_value: str) -> bool:
        if not raw_value or " " in raw_value:
            return False

        lowered_value = raw_value.lower()
        if lowered_value in {
            "with",
            "total",
            "subtotal",
            "tax",
            "invoice",
            "purchase",
            "order",
            "item",
            "description",
            "qty",
            "quantity",
        }:
            return False

        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]*", raw_value):
            return False

        if re.fullmatch(r"[a-z]+", raw_value):
            return False

        return (
            any(character.isdigit() for character in raw_value)
            or any(character in "-_/." for character in raw_value)
            or raw_value.isupper()
        )

    def _detect_line_item_header_mode(self, line: str) -> Optional[str]:
        lowered = line.lower()
        if ("description" not in lowered) or ("qty" not in lowered and "quantity" not in lowered):
            return None
        if "total" not in lowered:
            return None
        if "sku" in lowered or "item code" in lowered or re.search(r"\bcode\b", lowered):
            return "identifier"
        if "unit price" in lowered or "price" in lowered:
            return "description_only"
        return None

    def _line_item_header_notes(self, header_mode: str) -> list[str]:
        if header_mode == "description_only":
            return [
                "Medium confidence: line_items were parsed from a structured description-only table.",
                "Medium confidence: verification may rely on exact description-based fallback matching for line_items without SKU values.",
            ]

        return ["High confidence: line_items were parsed from a structured table header."]

    def _build_description_match_key(self, description: str) -> Optional[str]:
        tokens = re.findall(r"[a-z0-9]+", description.lower())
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

    def _starts_summary_section(self, lowered_line: str) -> bool:
        return any(summary_label in lowered_line for summary_label in ("subtotal", "tax", "total", "amount due"))

    def _looks_like_line_item_candidate(self, line: str) -> bool:
        stripped_line = line.strip()
        if not stripped_line:
            return False

        if self._starts_summary_section(stripped_line.lower()):
            return False

        return any(character.isalpha() for character in stripped_line)

    def _try_merge_line_item_continuation(self, current_line: str, next_line: str) -> Optional[str]:
        if self._starts_summary_section(next_line.lower()):
            return None

        if self._contains_line_item_amount_tail(current_line):
            return None

        if not self._contains_line_item_amount_tail(next_line):
            return None

        if len(current_line.split()) < 2:
            return None

        return f"{current_line.strip()} {next_line.strip()}"

    def _contains_line_item_amount_tail(self, line: str) -> bool:
        return re.search(
            r"\d+(?:\.\d+)?\s+[$€£]?[\d,]+(?:\.\d{2})?\s+[$€£]?[\d,]+(?:\.\d{2})?$",
            line,
        ) is not None

    def _normalized_lines(self, raw_text: str) -> list[str]:
        lines = []
        for raw_line in raw_text.splitlines():
            normalized_line = raw_line.replace("\t", "  ").rstrip()
            if normalized_line.strip():
                lines.append(normalized_line.strip())
        return lines
