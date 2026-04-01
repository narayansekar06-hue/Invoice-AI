from pathlib import Path
from io import BytesIO
import subprocess
from types import SimpleNamespace

import pytest
from pypdf import PdfWriter

from app.services.extraction.base import persist_pdf_upload
from app.services.extraction.models import DocumentType
from app.services.extraction.ocr.base import OcrProviderError
from app.services.extraction.ocr.tesseract import TesseractOcrProvider


def build_blank_pdf_bytes() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=300, height=300)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def test_tesseract_ocr_provider_combines_rasterized_pages(monkeypatch):
    stored_document = persist_pdf_upload(
        document_type=DocumentType.INVOICE,
        original_filename="scanned-invoice.pdf",
        content_type="application/pdf",
        file_bytes=build_blank_pdf_bytes(),
    )
    provider = TesseractOcrProvider(
        tesseract_cmd="test-tesseract",
        pdftoppm_cmd="test-pdftoppm",
    )

    monkeypatch.setattr(provider, "_ensure_binary_available", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        provider,
        "_rasterize_pdf_to_images",
        lambda pdf_path, output_prefix: [Path("/tmp/page-1.png"), Path("/tmp/page-2.png")],
    )
    monkeypatch.setattr(
        provider,
        "_run_tesseract_on_image",
        lambda image_path: "Invoice Number: INV-1001" if "page-1" in str(image_path) else "Total: 59.40",
    )

    extracted_text = provider.extract_text(stored_document)

    assert extracted_text == "Invoice Number: INV-1001\n\nTotal: 59.40"


def test_tesseract_ocr_provider_raises_clear_error_when_binary_is_missing(monkeypatch):
    stored_document = persist_pdf_upload(
        document_type=DocumentType.PURCHASE_ORDER,
        original_filename="scanned-po.pdf",
        content_type="application/pdf",
        file_bytes=build_blank_pdf_bytes(),
    )
    provider = TesseractOcrProvider(
        tesseract_cmd="missing-tesseract",
        pdftoppm_cmd="test-pdftoppm",
    )

    monkeypatch.setattr(
        "app.services.extraction.ocr.tesseract.shutil.which",
        lambda command: None if command == "missing-tesseract" else "/usr/bin/fake",
    )

    with pytest.raises(OcrProviderError) as raised:
        provider.extract_text(stored_document)

    assert "brew install tesseract" in str(raised.value)


def test_tesseract_ocr_provider_resolves_common_homebrew_binary_paths(monkeypatch, tmp_path):
    provider = TesseractOcrProvider(
        tesseract_cmd="tesseract",
        pdftoppm_cmd="pdftoppm",
    )
    fake_bin_dir = tmp_path / "bin"
    fake_bin_dir.mkdir()
    fake_tesseract = fake_bin_dir / "tesseract"
    fake_tesseract.write_text("")

    monkeypatch.setattr("app.services.extraction.ocr.tesseract.shutil.which", lambda command: None)
    monkeypatch.setattr(
        "app.services.extraction.ocr.tesseract.COMMON_BINARY_DIRECTORIES",
        (fake_bin_dir,),
    )

    assert provider._ensure_binary_available("tesseract", "missing") == str(fake_tesseract)


def test_tesseract_ocr_provider_uses_grayscale_rasterization_and_psm(monkeypatch, tmp_path):
    provider = TesseractOcrProvider(
        tesseract_cmd="test-tesseract",
        pdftoppm_cmd="test-pdftoppm",
        timeout_seconds=12,
    )
    commands = []

    def fake_run(command, check, capture_output, text, timeout):
        commands.append((command, timeout))
        if command[0] == "test-pdftoppm":
            (tmp_path / "page-1.png").write_bytes(b"fake-image")
            return SimpleNamespace(stdout="", stderr="")

        return SimpleNamespace(stdout="Invoice Number: INV-1001", stderr="")

    monkeypatch.setattr("app.services.extraction.ocr.tesseract.subprocess.run", fake_run)

    image_paths = provider._rasterize_pdf_to_images(tmp_path / "input.pdf", tmp_path / "page")
    extracted_text = provider._run_tesseract_on_image(image_paths[0])

    assert image_paths == [tmp_path / "page-1.png"]
    assert extracted_text == "Invoice Number: INV-1001"
    assert commands[0][0][:4] == ["test-pdftoppm", "-png", "-r", "300"]
    assert "-gray" in commands[0][0]
    assert commands[0][1] == 12
    assert commands[1][0][:5] == ["test-tesseract", str(tmp_path / "page-1.png"), "stdout", "-l", "eng"]
    assert commands[1][0][-2:] == ["--psm", "6"]
    assert commands[1][1] == 12


def test_tesseract_ocr_provider_raises_clear_error_on_timeout(monkeypatch, tmp_path):
    provider = TesseractOcrProvider(
        tesseract_cmd="test-tesseract",
        pdftoppm_cmd="test-pdftoppm",
        timeout_seconds=7,
    )

    def fake_run(command, check, capture_output, text, timeout):
        raise subprocess.TimeoutExpired(command, timeout=timeout)

    monkeypatch.setattr("app.services.extraction.ocr.tesseract.subprocess.run", fake_run)

    with pytest.raises(OcrProviderError) as raised:
        provider._run_tesseract_on_image(tmp_path / "page-1.png")

    assert "timed out" in str(raised.value).lower()
    assert "7 seconds" in str(raised.value)
