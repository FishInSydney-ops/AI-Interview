import io
import re
import xml.etree.ElementTree as ET
from zipfile import BadZipFile, ZipFile

from app.common.errors import AppError

NS = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def read_rows(content, required_headers):
    try:
        with ZipFile(io.BytesIO(content)) as archive:
            members = archive.infolist()
            if len(members) > 2000 or sum(item.file_size for item in members) > 50 * 1024 * 1024:
                raise ValueError("Excel解压体积过大")

            def xml(name):
                raw = archive.read(name)
                normalized = raw.replace(b"\x00", b"")
                if b"<!DOCTYPE" in normalized or b"<!ENTITY" in normalized:
                    raise ValueError("不支持XML实体")
                return ET.fromstring(raw)

            shared = (
                [
                    "".join(node.text or "" for node in item.findall(".//s:t", NS))
                    for item in xml("xl/sharedStrings.xml").findall("s:si", NS)
                ]
                if "xl/sharedStrings.xml" in archive.namelist()
                else []
            )
            rows = []
            for row in xml("xl/worksheets/sheet1.xml").findall("s:sheetData/s:row", NS):
                cells = {}
                for cell in row.findall("s:c", NS):
                    if cell.find("s:f", NS) is not None:
                        raise ValueError("请将公式转为值后导入")
                    node = cell.find("s:v", NS)
                    value = (
                        node.text
                        if node is not None
                        else "".join(item.text or "" for item in cell.findall(".//s:t", NS))
                    )
                    if cell.get("t") == "s":
                        value = shared[int(value)]
                    cells[re.sub("[0-9]", "", cell.get("r", ""))] = (value or "").strip()
                if any(cells.values()):
                    rows.append((int(row.get("r", "0")), cells))
                if len(rows) > 501:
                    raise ValueError("每次最多导入500行，请拆分文件")
            if not rows:
                raise ValueError("Excel为空")
            headers = {value: column for column, value in rows[0][1].items() if value}
            if len(headers) != sum(bool(value) for value in rows[0][1].values()):
                raise ValueError("Excel中有重复列名")
            if required_headers - headers.keys():
                raise ValueError("缺少列：" + "、".join(sorted(required_headers - headers.keys())))
            return [
                (number, {header: cells.get(column, "") for header, column in headers.items()})
                for number, cells in rows[1:]
            ]
    except (
        BadZipFile,
        KeyError,
        IndexError,
        ValueError,
        TypeError,
        RuntimeError,
        ET.ParseError,
    ) as exc:
        raise AppError(
            400, "INVALID_EXCEL", str(exc) if isinstance(exc, ValueError) else "Excel文件结构无效"
        ) from None
