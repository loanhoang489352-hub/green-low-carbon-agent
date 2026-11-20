#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = {"w": W_NS}

CITEKEY_RE = re.compile(r"\[@[^\]]+\]")
CITEKEY_TOKEN_RE = re.compile(r"@[-A-Za-z0-9_:.]+")
ZOTERO_MARKERS = ("ADDIN ZOTERO_ITEM", "CSL_CITATION")


def qn(local: str) -> str:
    return f"{{{W_NS}}}{local}"


def extract_placeholder_citekeys(text: str) -> set[str]:
    citekeys: set[str] = set()
    for group in CITEKEY_RE.findall(text):
        citekeys.update(CITEKEY_TOKEN_RE.findall(group))
    return citekeys


def read_document_xml(path: Path) -> str:
    with zipfile.ZipFile(path) as zf:
        return zf.read("word/document.xml").decode("utf-8", errors="replace")


def iter_paragraph_fields(root: ET.Element):
    for paragraph in root.findall(".//w:p", NS):
        fields = []
        outside_text = []
        current = None
        depth = 0

        for elem in paragraph.iter():
            if elem.tag == qn("fldChar"):
                fld_type = elem.attrib.get(qn("fldCharType"))
                if fld_type == "begin":
                    depth += 1
                    if depth == 1:
                        current = {"instr": [], "display": []}
                elif fld_type == "end":
                    if depth == 1 and current is not None:
                        fields.append(current)
                        current = None
                    depth = max(0, depth - 1)
                continue

            if elem.tag == qn("instrText"):
                if depth > 0 and current is not None and elem.text:
                    current["instr"].append(elem.text)
                continue

            if elem.tag == qn("t") and elem.text:
                if depth > 0 and current is not None:
                    current["display"].append(elem.text)
                else:
                    outside_text.append(elem.text)

        if current is not None:
            fields.append(current)

        yield {
            "fields": fields,
            "outside_text": "".join(outside_text),
            "paragraph_text": "".join(outside_text)
            + "".join("".join(f["display"]) for f in fields),
        }


def collect_audit(path: Path) -> dict:
    xml = read_document_xml(path)
    root = ET.fromstring(xml.encode("utf-8"))

    zotero_fields = []
    outside_citekeys = set()
    outside_citekey_groups = set()
    all_field_citekeys = set()
    empty_displays = 0

    for para in iter_paragraph_fields(root):
        outside_groups = CITEKEY_RE.findall(para["outside_text"])
        outside_citekey_groups.update(outside_groups)
        outside_citekeys.update(extract_placeholder_citekeys(para["outside_text"]))
        for field in para["fields"]:
            instr = "".join(field["instr"])
            display = "".join(field["display"])
            if any(marker in instr for marker in ZOTERO_MARKERS):
                zotero_fields.append({"instr": instr, "display": display})
                all_field_citekeys.update(extract_placeholder_citekeys(instr))
                all_field_citekeys.update(extract_placeholder_citekeys(display))
                if not display.strip():
                    empty_displays += 1

    return {
        "path": str(path),
        "zotero_fields": len(zotero_fields),
        "fldChar_count": xml.count("w:fldChar"),
        "instrText_count": xml.count("w:instrText"),
        "has_field_structure": "w:fldChar" in xml and "w:instrText" in xml,
        "has_zotero_markers": any(marker in xml for marker in ZOTERO_MARKERS),
        "field_citekey_count": len(all_field_citekeys),
        "field_citekeys": sorted(all_field_citekeys),
        "outside_citekey_count": len(outside_citekeys),
        "outside_citekeys": sorted(outside_citekeys),
        "outside_citekey_groups": sorted(outside_citekey_groups),
        "empty_zotero_field_displays": empty_displays,
    }


def fail(message: str, audit: dict) -> int:
    print(json.dumps(audit, ensure_ascii=False, indent=2))
    print(f"ERROR: {message}", file=sys.stderr)
    return 2


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Audit Zotero-refresh-ready Word citation fields in DOCX files."
    )
    parser.add_argument("--docx", required=True, type=Path)
    parser.add_argument(
        "--mode",
        choices=["strict", "warn", "off"],
        default="strict",
        help="strict fails when Zotero fields are absent or citekeys appear outside fields.",
    )
    parser.add_argument("--min-fields", type=int, default=1)
    parser.add_argument("--expected-fields", type=int)
    parser.add_argument("--expected-citekeys", type=int)
    parser.add_argument(
        "--allow-empty-displays",
        action="store_true",
        help="Allow Zotero fields whose visible display result is empty.",
    )
    args = parser.parse_args()

    audit = collect_audit(args.docx)

    if args.mode == "off":
        print(json.dumps(audit, ensure_ascii=False, indent=2))
        return 0

    if not audit["has_zotero_markers"]:
        if args.mode == "warn":
            print(json.dumps(audit, ensure_ascii=False, indent=2))
            print("WARNING: no Zotero markers found; formal delivery is blocked.", file=sys.stderr)
            return 0
        return fail("no Zotero markers found", audit)

    if not audit["has_field_structure"]:
        return fail("Zotero metadata exists but Word field-code structure is missing", audit)

    if audit["zotero_fields"] < args.min_fields:
        return fail(f"zotero field count below minimum {args.min_fields}", audit)

    if args.expected_fields is not None and audit["zotero_fields"] != args.expected_fields:
        return fail(f"zotero field count differs from expected {args.expected_fields}", audit)

    if args.expected_citekeys is not None and audit["field_citekey_count"] != args.expected_citekeys:
        return fail(f"field citekey count differs from expected {args.expected_citekeys}", audit)

    if audit["outside_citekey_count"]:
        return fail("visible citekey placeholders exist outside Zotero fields", audit)

    if audit["empty_zotero_field_displays"] and not args.allow_empty_displays:
        return fail("one or more Zotero fields have empty visible display results", audit)

    print(json.dumps(audit, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
