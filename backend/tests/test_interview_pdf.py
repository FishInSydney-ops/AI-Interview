import os
from pathlib import Path

import pymupdf
import pytest

from app.common.errors import AppError
from app.modules.interviews.importer import parse_pdf
from app.modules.interviews.pdf_reader import Line, split_questions


def document(*pages, encrypted=False):
    with pymupdf.open() as pdf:
        for lines in pages:
            page = pdf.new_page()
            for i, line in enumerate(lines):
                page.insert_text((50, 60 + 25 * i), line, fontname="china-s", fontsize=12)
        if encrypted:
            return pdf.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="test")
        return pdf.tobytes()


def test_pdf_dialogue_and_numbered_steps():
    data = document(
        ["1. 如何处理？", "候选人：", "1. 步骤一", "2. 步骤二"],
        ["继续回答", "2. 还有吗？", "候选人：没有了"],
    )
    rows = parse_pdf(data)
    assert len(rows) == 2 and rows[0]["page"] == 1 and rows[1]["page"] == 2
    assert rows[0]["prompt"] == "如何处理？"
    assert rows[0]["reference_answer"].endswith("继续回答")
    assert "步骤二" in rows[0]["reference_answer"]
    assert rows[1]["reference_answer"] == "没有了"


def test_nested_headings_and_transcript():
    rows = split_questions(
        [
            Line(1, 25.5, "多线程篇"),
            Line(1, 16.5, "1. 基础"),
            Line(1, 15, "1.1 如何启动线程？"),
            Line(1, 13.5, "1.1.1 示例"),
            Line(2, 12, "示例内容"),
            Line(3, 16.5, "2. 面试现场"),
            Line(3, 15, "2.1 基础"),
            Line(3, 12, "面试官：还有哪些方式？"),
            Line(3, 12, "候选人：参考示例"),
        ]
    )
    assert [r["prompt"] for r in rows] == ["如何启动线程？", "还有哪些方式？"]
    assert rows[0]["reference_answer"] == "1.1.1 示例\n示例内容"


def test_headings_and_appendix():
    rows = split_questions(
        [
            Line(1, 19.5, "一、基础"),
            Line(1, 16.5, "字符串区别"),
            Line(1, 12, "回答"),
            Line(2, 19.5, "二、面试题"),
            *[Line(2, 12, f"{i}. 问题{i}") for i in range(1, 15)],
        ]
    )
    assert len(rows) == 15
    assert rows[0]["reference_answer"] == "回答"
    assert rows[-1]["reference_answer"] == ""


@pytest.mark.parametrize(
    "data", [b"invalid", b"%PDF-bad", document([]), document([], encrypted=True)]
)
def test_invalid_document(data):
    with pytest.raises(AppError) as exc:
        parse_pdf(data)
    assert exc.value.code == "INVALID_PDF"


@pytest.mark.skipif(not os.getenv("INTERVIEW_PDF_DIR"), reason="可选的本地样例目录")
def test_supplied_pdfs():
    samples = Path(os.environ["INTERVIEW_PDF_DIR"])
    counts = {
        "MySQL篇": 23,
        "Redis篇": 30,
        "SSM框架": 19,
        "微服务篇": 18,
        "消息中间件篇": 14,
        "Python+AI面试题": 137,
        "技术场景篇": 8,
        "AI面试题": 126,
    }
    files = list(samples.glob("*.pdf"))
    assert len(files) == 13
    for path in files:
        rows = parse_pdf(path.read_bytes())
        assert rows and all(
            0 < len(r["prompt"]) <= 2000 and len(r["reference_answer"]) <= 15000 and r["page"] >= 1
            for r in rows
        )
        if path.stem in counts:
            assert len(rows) == counts[path.stem], path.name
        if path.stem == "Java面试":
            assert len(rows) > 500 and "StringBuilder" in rows[0]["prompt"]
            assert rows[-1]["page"] == 155
        if path.stem == "设计模式篇":
            assert all(r["review"] for r in rows)
