"""한글 문서의 다운로드 바이트를 별도 프로세스에서 PDF로 변환한다."""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def preview_key(source_key: str) -> str:
    """원본과 같은 보관 정책이 적용되는 PDF 객체 키."""
    return f"{source_key}.preview.pdf"


def render_pdf(data: bytes, kind: str) -> bytes:
    """지원 형식만 고정된 이름으로 변환하고 임시 파일을 정리한다."""
    if kind not in {"hwp", "hwpx"}:
        raise ValueError("Unsupported preview format")
    executable = shutil.which("rhwp") or str(Path(sys.executable).parent / "rhwp")
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory, f"document.{kind}")
        output = Path(directory, "preview.pdf")
        source.write_bytes(data)
        subprocess.run(
            [executable, "export-pdf", str(source), "-o", str(output)],
            cwd=directory,
            env={k: os.environ[k] for k in ("PATH", "LANG", "SYSTEMROOT") if k in os.environ}
            | {"HOME": directory},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=45,
        )
        if output.stat().st_size > 64 * 1024 * 1024:
            raise ValueError("Preview exceeds size limit")
        pdf = output.read_bytes()
        if not pdf.startswith(b"%PDF-"):
            raise ValueError("Invalid preview")
        return pdf
