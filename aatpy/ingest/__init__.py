"""xlsx / docx 输入源解析（零第三方依赖，只用标准库 zipfile + ElementTree）。"""
from aatpy.ingest.columns import (apply_synonym_overrides, match_field, match_header_row,
                                  normalize_header, normalize_priority, split_steps)
from aatpy.ingest.docx import parse_docx
from aatpy.ingest.index import discover, ingest, load_config, probe
from aatpy.ingest.xlsx import parse_xlsx

__all__ = [
    "apply_synonym_overrides",
    "discover",
    "ingest",
    "load_config",
    "match_field",
    "match_header_row",
    "normalize_header",
    "normalize_priority",
    "parse_docx",
    "parse_xlsx",
    "probe",
    "split_steps",
]
