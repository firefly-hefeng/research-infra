"""Append owned worksheets while retaining every unrelated worksheet, drawing and part."""
from io import BytesIO
from itertools import chain
import json
import math
import posixpath
import re
from xml.etree import ElementTree as ET
from xml.sax.saxutils import quoteattr
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from openpyxl.utils import get_column_letter

MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE = "http://schemas.openxmlformats.org/package/2006/relationships"
TYPES = "http://schemas.openxmlformats.org/package/2006/content-types"
SHEET_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"

SHEETS = {
    "项目卡片": ("project_id name level section stage version members owners overview methods progress "
               "results limitations next_steps as_of coverage sources scan_evidence research_context training_evidence").split(),
    "卡片实验": ("project_id experiment_id name type status question method dataset protocol result "
               "limitations date run_refs source source_kind").split(),
    "卡片指标": "project_id experiment_id name value unit scope".split(),
    "卡片结果": "project_id result_id text metric dataset protocol source_ids evidence revision trace_status".split(),
    "卡片图表": "project_id figure_id experiment_id kind title caption data".split(),
    "卡片图像": "project_id figure_id part data".split(),
}
NOTE = "团队进度自动盘点 v1。此页按项目编号生成，人工登记在原工作表或飞书主表维护。"


def worksheet(name, records):
    columns = SHEETS[name]
    root = ET.Element("worksheet", xmlns=MAIN)
    data = ET.SubElement(root, "sheetData")
    lines = chain(([name], [NOTE], columns), ([item.get(k) for k in columns] for item in records))
    for number, values in enumerate(lines, 1):
        row = ET.SubElement(data, "row", r=str(number))
        for column, value in enumerate(values, 1):
            if value is None or value == "":
                continue
            address = f"{get_column_letter(column)}{number}"
            if type(value) in (float, int):
                if not math.isfinite(value):
                    raise ValueError(f"{name} {address} 数值不是有限值")
                ET.SubElement(ET.SubElement(row, "c", r=address), "v").text = str(value)
            else:
                if not isinstance(value, str):
                    value = json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False,
                                       separators=(",", ":"))
                if len(value.encode("utf-16-le")) > 65_534:
                    raise ValueError(f"{name} {address} 超过 Excel 单元格长度上限")
                cell = ET.SubElement(row, "c", r=address, t="inlineStr")
                ET.SubElement(ET.SubElement(cell, "is"), "t", {
                    "{http://www.w3.org/XML/1998/namespace}space": "preserve"
                }).text = value
    content = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    ET.fromstring(content)  # Invalid control characters must fail before replacing a published workbook.
    return content


def _append(xml, tag, additions):
    # Keep original namespace declarations (including mc:Ignorable) and all unrelated metadata.
    pattern = re.compile(rb"</(?:[A-Za-z_][\w.-]*:)?" + tag + rb">")
    found = pattern.search(xml)
    if not found:
        raise ValueError("不支持的 XLSX 清单布局")
    return xml[:found.start()] + additions + xml[found.start():]


def update_parts(original, records):
    manifest, rels, types = "xl/workbook.xml", "xl/_rels/workbook.xml.rels", "[Content_Types].xml"
    with ZipFile(BytesIO(original)) as old:
        book_xml, rel_xml, type_xml = (old.read(name) for name in (manifest, rels, types))
        sheets = ET.fromstring(book_xml).findall(f"{{{MAIN}}}sheets/{{{MAIN}}}sheet")
        by_name = {item.attrib["name"]: item for item in sheets}
        relationships = {item.attrib["Id"]: item.attrib["Target"] for item in ET.fromstring(rel_xml)}
        largest = max(int(item.attrib["sheetId"]) for item in sheets)
        existing = set(old.namelist())
        # Sheet order can change across releases. Reserve all package parts and IDs,
        # including dangling references, rather than deriving names from that order.
        occupied_parts = existing | {
            posixpath.normpath(posixpath.join("xl", target)).lstrip("/")
            for target in relationships.values()
        } | {item.attrib.get("PartName", "").lstrip("/") for item in ET.fromstring(type_xml)}
        occupied_ids = set(relationships)
        edits = {}
        sheets_added, rels_added, types_added = [], [], []
        for name in SHEETS:
            content = worksheet(name, records[name])
            if name in by_name:
                target = relationships[by_name[name].attrib[f"{{{REL}}}id"]]
                part = posixpath.normpath(posixpath.join("xl", target)).lstrip("/")
                if not part.startswith("xl/worksheets/") or part not in existing:
                    raise ValueError("盘点工作表关联无效")
                if old.read(part) == content:
                    continue
            else:
                number = 1
                while (f"xl/worksheets/rmpCard{number}.xml" in occupied_parts
                       or f"rIdRmpCard{number}" in occupied_ids):
                    number += 1
                part = f"xl/worksheets/rmpCard{number}.xml"
                rid = f"rIdRmpCard{number}"
                # Reserve immediately: later sheets must also avoid this batch's edits.
                occupied_parts.add(part)
                occupied_ids.add(rid)
                largest += 1
                state = ' state="hidden"' if name == "卡片图像" else ""
                sheets_added.append(f'<sheet xmlns="{MAIN}" xmlns:r="{REL}" r:id="{rid}" '
                                    f'sheetId="{largest}" name={quoteattr(name)}{state}/>')
                rels_added.append(f'<Relationship xmlns="{PACKAGE}" Id="{rid}" Type="{REL}/worksheet" '
                                  f'Target="/{part}"/>')
                types_added.append(f'<Override xmlns="{TYPES}" PartName="/{part}" ContentType="{SHEET_TYPE}"/>')
            edits[part] = content
        if not edits:
            return original
        if sheets_added:
            edits[manifest] = _append(book_xml, b"sheets", "".join(sheets_added).encode())
            edits[rels] = _append(rel_xml, b"Relationships", "".join(rels_added).encode())
            edits[types] = _append(type_xml, b"Types", "".join(types_added).encode())
        out = BytesIO()
        with ZipFile(out, "w", compression=ZIP_DEFLATED) as new:
            new.comment = old.comment
            for item in old.infolist():
                content = edits.pop(item.filename) if item.filename in edits else old.read(item)
                new.writestr(item, content)
            for part, content in edits.items():
                new.writestr(ZipInfo(part), content, compress_type=ZIP_DEFLATED)
        return out.getvalue()
