"""Extract text-only question candidates in a separate, time-limited process."""

import json
import re
import sys
from dataclasses import dataclass

import pymupdf

NUMBER = re.compile(r"^(\d{1,4})[.、．)）](?!\d)\s*(.+)")
SECTION = re.compile(r"^[一二三四五六七八九十百]+[、.．：:]")
SUB = re.compile(r"^\d+\.\d+(?:\.\d+)*\s+(.+)")
ANSWER = re.compile(r"^(?:[◦•]\s*)?(?:候选人|参考答案|答案|答)\s*[:：]\s*")
INTERVIEWER = re.compile(r"^(?:面试官|问)\s*[:：]\s*(.+)")
PROMPT = re.compile(r"[?？]|^面试题|^(?:谈谈|说一|简述|什么|如何|为什么)")


class InvalidDocument(ValueError):
    pass


@dataclass
class Line:
    page: int
    size: float
    text: str
    end: bool = True


def read_lines(document):
    lines = []
    chars = 0
    wrapped = False
    for page in document:
        for block in page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)["blocks"]:
            for line in block["lines"]:
                spans = line["spans"]
                raw = "".join(s["text"] for s in spans)
                text = raw.replace("\u200b", "").replace("\ufeff", "").strip()
                if not text:
                    continue
                chars += len(text)
                if chars > 2_000_000 or len(lines) >= 80_000:
                    raise InvalidDocument("PDF 文字过多，请拆分后上传")
                # Ignore larger decorative bullets and emoji when measuring text.
                size = round(max(spans, key=lambda s: len(s["text"].strip("\u200b ")))["size"], 1)
                wrapped |= "\u200b" in raw
                if (
                    wrapped
                    and lines
                    and not lines[-1].end
                    and lines[-1].size == size
                    and size >= 12
                    and lines[-1].text not in {"•", "📚•"}
                    and not text.startswith(("•", "◦", "▪"))
                    and not NUMBER.match(text)
                    and not ANSWER.match(text)
                    and not INTERVIEWER.match(text)
                    and not SUB.match(text)
                ):
                    lines[-1].text += text
                    lines[-1].end = "\u200b" in raw
                else:
                    lines.append(Line(page.number + 1, size, text, "\u200b" in raw))
    return lines


def long_lists(lines):
    """Dense, consecutively numbered prompts without answers in the appendix."""
    indices = set()
    run = []
    for index, line in enumerate(lines):
        match = NUMBER.match(line.text)
        if match and int(match[1]) == len(run) + 1:
            run.append(index)
        else:
            if len(run) >= 10:
                indices.update(run)
            run = [index] if match and match[1] == "1" else []
    if len(run) >= 10:
        indices.update(run)
    return indices


def split_questions(lines):
    sections = any(SECTION.match(line.text) and line.size >= 18 for line in lines)
    numbered = any(re.match(r"^1[.、]\s+", line.text) and 14 <= line.size < 18 for line in lines)
    nested = any(SUB.match(line.text) and line.size >= 14 for line in lines)
    lecture = nested and not any(
        (match := SUB.match(line.text)) and PROMPT.search(match[1]) for line in lines
    )
    appendix = long_lists(lines) if sections and not numbered else set()
    plain = not (sections or numbered or nested or any(ANSWER.match(line.text) for line in lines))
    questions = []
    current = None
    answer = []
    dialogue = False
    followups = False
    exercises = False

    def finish():
        if current:
            current["reference_answer"] = ANSWER.sub("", "\n".join(answer)).strip()
            if current["reference_answer"] in {"自己找", "直接找"}:
                current["review"] = True
            questions.append(current)
        answer.clear()

    for i, line in enumerate(lines):
        text, size = line.text, line.size
        following = lines[i + 1].text if i + 1 < len(lines) else ""
        number = NUMBER.match(text)
        sub = SUB.match(text)
        speaker = INTERVIEWER.match(text)
        prompt = None
        review = False
        boundary = size >= 22 or (size >= 18 and SECTION.match(text))
        if boundary:
            followups = "连环问" in text
            exercises = "笔试" in text
        if followups and not boundary:
            # These are individual follow-up prompts, not answers to the section title.
            if text == "•" or (size >= 16 and not text.startswith(("◦", "▪"))):
                finish()
                current = None
            elif i and lines[i - 1].text == "•":
                current = dict(page=line.page, prompt=text, review=True)
            elif current:
                answer.append(text)
            continue
        if speaker and speaker[1] not in {"是的", "好的"}:
            prompt = speaker[1]
            dialogue = True
        elif number and (
            ANSWER.match(following) or i in appendix or (plain and PROMPT.search(number[2]))
        ):
            prompt = number[2]
        elif number and 14 <= size < 18:
            dialogue = bool(re.search("面试现场|面试还原", text))
            if nested and size >= 16:
                boundary = True
                if lecture and number[2] not in {"前言", "导学", "目录", "概述"}:
                    prompt, review = number[2], True
            else:
                prompt = number[2]
        elif sub and nested and not lecture:
            if size >= 14 or sub[1].startswith("面试题"):
                boundary = True
                if not dialogue:
                    prompt = re.sub(r"^面试题[-：:]\s*", "", sub[1])
                    review = not PROMPT.search(sub[1])
        elif not numbered and sections and 16 <= size < 18 and not text.startswith(("•", "◦", "▪")):
            if text not in {"其他参考", "📚•"}:
                review = exercises or len(text) <= 4
                prompt = re.sub(r"^问题\d+[：:.]\s*", "", text)
        elif ANSWER.match(following) and (
            following.startswith("◦答案") or (not numbered and text.endswith(("?", "？")))
        ):
            prompt = text
        if boundary or prompt:
            finish()
            current = None
            if prompt:
                current = dict(page=line.page, prompt=prompt.strip(), review=review)
            continue
        if current:
            if text in {"•", "📚•"}:
                if not (i + 2 < len(lines) and ANSWER.match(lines[i + 2].text)):
                    answer.append("•")
            elif answer and answer[-1] == "•":
                answer[-1] += " " + text
            else:
                answer.append(text)
    finish()
    return questions


def extract(content):
    with pymupdf.open(stream=content, filetype="pdf") as document:
        if document.needs_pass or document.is_encrypted:
            raise InvalidDocument("请先解除 PDF 密码保护")
        if len(document) > 400:
            raise InvalidDocument("单份 PDF 最多 400 页，请拆分后上传")
        lines = read_lines(document)
        if not lines:
            raise InvalidDocument("未提取到文字，请先将扫描件转换为可复制文字的 PDF")
        rows = split_questions(lines)
        if not rows:
            raise InvalidDocument("没有识别到题目，请检查题号、标题层级或问答标记")
        if len(rows) > 2000:
            raise InvalidDocument("候选题超过 2000 道，请拆分 PDF")
        return rows


if __name__ == "__main__":
    try:
        result = {"rows": extract(sys.stdin.buffer.read())}
    except InvalidDocument as error:
        result = {"error": str(error)}
    print(json.dumps(result, ensure_ascii=False))
