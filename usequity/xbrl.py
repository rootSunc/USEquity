from __future__ import annotations

import io
import re
from xml.etree import ElementTree as ET

from .errors import LakeError


def _xml(body):
    if len(body) > 32_000_000 or b"<!ENTITY" in body.upper():
        raise LakeError("SOURCE_SCHEMA_ERROR", "Oversized XML or entity declaration")
    body = re.sub(rb"<!DOCTYPE\s+html\s*>", b"", body, flags=re.IGNORECASE)
    if b"<!DOCTYPE" in body.upper():
        raise LakeError("SOURCE_SCHEMA_ERROR", "External DTDs are unsupported")
    scopes, stack, pending = {}, [], {}
    try:
        parser = ET.iterparse(io.BytesIO(body), events=("start-ns", "start", "end"))
        for event, item in parser:
            if event == "start-ns":
                pending[item[0]] = item[1]
            elif event == "start":
                scope = {**(stack[-1] if stack else {}), **pending}
                pending.clear()
                scopes[id(item)] = scope
                stack.append(scope)
                if len(scopes) > 300_000:
                    raise LakeError("SOURCE_SCHEMA_ERROR", "XML node count exceeds limit")
                if len(stack) > 256:
                    raise LakeError("SOURCE_SCHEMA_ERROR", "XML nesting exceeds limit")
            else:
                stack.pop()
        return parser.root, scopes
    except ET.ParseError:
        raise LakeError("SOURCE_SCHEMA_ERROR", "Expected well-formed XBRL XML/XHTML") from None
