from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Optional

from app.services.extraction.base import StoredDocument
from app.services.extraction.ocr.base import OcrProviderError, OcrTextProvider

COMMON_BINARY_DIRECTORIES = (
    Path("/opt/homebrew/bin"),
    Path("/usr/local/bin"),
)


class TesseractOcrProvider(OcrTextProvider):
    def __init__(
        self,
        tesseract_cmd: str = "tesseract",
        pdftoppm_cmd: str = "pdftoppm",
        lang: str = "eng",
        dpi: int = 300,
        psm: int = 6,
        grayscale: bool = True,
        timeout_seconds: int = 20,
    ) -> None:
        self.tesseract_cmd = tesseract_cmd
        self.pdftoppm_cmd = pdftoppm_cmd
        self.lang = lang
        self.dpi = dpi
        self.psm = psm
        self.grayscale = grayscale
        self.timeout_seconds = max(1, timeout_seconds)

    def extract_text(self, stored_document: StoredDocument) -> Optional[str]:
        resolved_tesseract_cmd = self._ensure_binary_available(
            self.tesseract_cmd,
            "Tesseract OCR is enabled, but the `tesseract` binary was not found. Install it with `brew install tesseract`.",
        )
        resolved_pdftoppm_cmd = self._ensure_binary_available(
            self.pdftoppm_cmd,
            "Tesseract OCR requires the `pdftoppm` binary for PDF rasterization. Install it with `brew install poppler`.",
        )
        if resolved_tesseract_cmd:
            self.tesseract_cmd = resolved_tesseract_cmd
        if resolved_pdftoppm_cmd:
            self.pdftoppm_cmd = resolved_pdftoppm_cmd

        with tempfile.TemporaryDirectory(prefix="invoice-po-ocr-") as tempdir:
            output_prefix = Path(tempdir) / "page"
            image_paths = self._rasterize_pdf_to_images(
                pdf_path=Path(stored_document.source_file.stored_path),
                output_prefix=output_prefix,
            )

            if not image_paths:
                return None

            page_texts = []
            for image_path in image_paths:
                page_text = self._run_tesseract_on_image(image_path).strip()
                if page_text:
                    page_texts.append(page_text)

        return "\n\n".join(page_texts) or None

    def _ensure_binary_available(self, command: str, error_message: str) -> str:
        resolved_command = shutil.which(command)
        if resolved_command is not None:
            return resolved_command

        command_name = Path(command).name
        for directory in COMMON_BINARY_DIRECTORIES:
            candidate = directory / command_name
            if candidate.exists() and candidate.is_file():
                return str(candidate)

        raise OcrProviderError(error_message)

    def _rasterize_pdf_to_images(self, pdf_path: Path, output_prefix: Path) -> list[Path]:
        command = [
            self.pdftoppm_cmd,
            "-png",
            "-r",
            str(self.dpi),
        ]
        if self.grayscale:
            command.append("-gray")
        command.extend([str(pdf_path), str(output_prefix)])

        try:
            subprocess.run(
                command,
                check=True,
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
            )
        except subprocess.TimeoutExpired as exc:
            raise OcrProviderError(
                "OCR timed out while rasterizing the PDF before text extraction could run. "
                f"Timeout: {self.timeout_seconds} seconds."
            ) from exc
        except subprocess.CalledProcessError as exc:
            stderr = (exc.stderr or "").strip()
            raise OcrProviderError(
                "PDF rasterization failed before OCR could run."
                + (f" {stderr}" if stderr else "")
            ) from exc

        return sorted(output_prefix.parent.glob(f"{output_prefix.name}-*.png"))

    def _run_tesseract_on_image(self, image_path: Path) -> str:
        command = [
            self.tesseract_cmd,
            str(image_path),
            "stdout",
            "-l",
            self.lang,
        ]
        if self.psm > 0:
            command.extend(["--psm", str(self.psm)])

        try:
            completed_process = subprocess.run(
                command,
                check=True,
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
            )
        except subprocess.TimeoutExpired as exc:
            raise OcrProviderError(
                "OCR timed out while processing a scanned PDF page. "
                f"Timeout: {self.timeout_seconds} seconds."
            ) from exc
        except subprocess.CalledProcessError as exc:
            stderr = (exc.stderr or "").strip()
            raise OcrProviderError(
                "Tesseract OCR failed while processing a scanned PDF page."
                + (f" {stderr}" if stderr else "")
            ) from exc

        return completed_process.stdout
