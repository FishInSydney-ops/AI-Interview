# ruff: noqa: E501
"""Read-only inventory of supplied XLSX files; never imports business data."""

import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
NS = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def sheets(path):
    with ZipFile(path) as archive:
        shared = []
        if "xl/sharedStrings.xml" in archive.namelist():
            shared = [
                "".join(t.text or "" for t in row.findall(".//s:t", NS))
                for row in ET.fromstring(archive.read("xl/sharedStrings.xml")).findall(
                    "s:si", NS
                )
            ]
        for name in sorted(archive.namelist()):
            if not name.startswith("xl/worksheets/sheet") or not name.endswith(".xml"):
                continue
            rows = []
            for row in ET.fromstring(archive.read(name)).findall(
                "s:sheetData/s:row", NS
            ):
                values = {}
                for cell in row.findall("s:c", NS):
                    value = cell.find("s:v", NS)
                    text = (
                        value.text
                        if value is not None
                        else "".join(t.text or "" for t in cell.findall(".//s:t", NS))
                    )
                    if cell.get("t") == "s":
                        text = shared[int(text)]
                    values["".join(c for c in cell.get("r", "") if c.isalpha())] = (
                        text or ""
                    )
                if any(values.values()):
                    rows.append(values)
            yield name, rows


def main():
    lines = [
        "# 文档数据清单",
        "",
        "2026-11-16。按用户确认：本轮仅整理资料，分类映射和业务库导入以后确认。原文件不修改。",
        "",
        "## Excel 数据源",
        "",
        "| 文件 | 非空数据行（不含表头） | 字段 | 原始学科分类 |",
        "|---|---:|---|---|",
    ]
    for path in sorted((ROOT / "文档数据").glob("*.xlsx")):
        for _, rows in sheets(path):
            if not rows:
                continue
            header = rows[0]
            category_col = next(
                (c for c, text in header.items() if text in {"学科", "所属学科"}), None
            )
            categories = sorted({r.get(category_col, "") for r in rows[1:]} - {""})
            lines.append(
                f"| {path.name} | {len(rows) - 1} | {'、'.join(header.values())} | {'、'.join(categories) or '未提供'} |"  # noqa: E501
            )
    lines += [
        "",
        "## 其他资料",
        "",
        "| 文件 | 文件大小（字节） | 用途 |",
        "|---|---:|---|",
    ]
    for path in sorted((ROOT / "文档数据").rglob("*")):
        if path.is_file() and path.suffix.lower() in {".pdf", ".png"}:
            lines.append(
                f"| {path.relative_to(ROOT / '文档数据')} | {path.stat().st_size} | {'待解析面试资料，未验证答案' if path.suffix.lower() == '.pdf' else '题型参考图片'} |"  # noqa: E501
            )
    lines += [
        "",
        "## 后续导入前的处理",
        "",
        "- 课程表包含所属学科和播放链接，但列中没有阶段和视频总集数；先确认归属映射与缺失字段，不能将时长当作集数。BV字段仅保留在原始资料，不作为产品展示或去重键，课程按完整链接处理。",
        "- 单选、多选表按原始答案解析后仍需核验选项和答案一致性、重复题及解析缺失；仅可先进入草稿，人工核验后上架。",
        "- 简答题及主观面试问答不自动转成首发客观题，不将参考答案当作已经核验的标准答案。PDF目前仅登记文件，未提取或核验正文。",
        "- 原始学科标签与首发三个学科的映射尚未确认，不自动创建学科、阶段、课程、题目或上传MinIO。",
        "- 本清单统计非空行，不代表有效、唯一或可上架题数；未验证链接当前可访问性。",
        "",
        "复核命令：`python3 scripts/inventory_sources.py`。该脚本只读原Excel并重建本清单，不连接数据库。",
        "",
    ]
    target = ROOT / "docs/development/文档数据清单.md"
    target.write_text("\n".join(lines))
    print("已更新资料清单；未导入数据库。")


if __name__ == "__main__":
    main()
