"""Study defaults inferred from an exact, six-digit-trial recording filename."""

import re
from datetime import datetime
from pathlib import Path

NAME = re.compile(
    r"(?P<participant>P[0-9]{2})_0(?P<garment>[1-5])_(?:(?P<nv>NV)_)?(?P<date>[0-9]{8})_(?P<trial>[0-9]{6})"
)


def infer(filename):
    match = NAME.fullmatch(Path(filename).stem)
    if not match:
        return {}
    try:
        datetime.strptime(match["date"], "%Y%m%d")
    except ValueError:
        return {}
    return {
        "participant": match["participant"],
        "trial": match["trial"],
        "garment": "G" + match["garment"],
        "condition": "without vision" if match["nv"] else "with vision",
    }


def fill_missing(filename, study):
    result = dict(study or {})
    for key, value in infer(filename).items():
        if not result.get(key):
            result[key] = value
    return result
