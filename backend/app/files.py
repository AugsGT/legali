"""Writing data files so that a failure cannot leave half a file behind."""

import json
import os
from pathlib import Path


def write_json(path, data, indent=2):
    """Writes to a temporary file first, then puts it in place of the old one."""
    path = Path(path)
    temporary = path.with_name(path.name + ".tmp")
    try:
        with open(temporary, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=indent, ensure_ascii=False)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
