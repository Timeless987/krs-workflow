"""Conservative parsers: JSON shape, source identity and period are separate gates."""
import datetime as dt
import json
import re
from .models import Mention, ParsedSource, Period, PeriodStatus

PARSER_VERSION = "1.1.1"
AUDIT_KEY = "wzmiankaOZlozeniuOpiniiBieglegoRewidentaSprawozdaniaZBadania"
ANNUAL_KEY = "wzmiankaOZlozeniuRocznegoSprawozdaniaFinansowego"
BLOCKS = {"jednostkowe": "wzmiankiOZlozonychDokumentach", "skonsolidowane": "sprawozdaniaGrupyKapitalowej"}
MONTHS = {"STYCZNIA": 1, "LUTEGO": 2, "MARCA": 3, "KWIETNIA": 4, "MAJA": 5,
          "CZERWCA": 6, "LIPCA": 7, "SIERPNIA": 8, "WRZEŚNIA": 9,
          "PAŹDZIERNIKA": 10, "LISTOPADA": 11, "GRUDNIA": 12}


def parse_period(raw: str) -> Period:
    text = re.sub(r"\s+", " ", raw.strip().upper())
    if not text:
        return Period(raw=raw, status=PeriodStatus.EMPTY)
    # A date is accepted only as a complete range; extra approval/deposit years invalidate it.
    cleaned = text
    for month, number in MONTHS.items():
        cleaned = re.sub(rf"\b{month}\b", f".{number:02d}.", cleaned)
    cleaned = re.sub(r"\s*\.\s*", ".", cleaned)
    cleaned = re.sub(r"(?<=\d)\s*R(?:OKU|OK|\.)?\b\.?", "", cleaned)
    cleaned = re.sub(r"\b(?:OD|DO|ZA|OKRES|OKRESU|ROK|ROKU)\b", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    tokens = list(re.finditer(r"(?<!\d)(?:\d{4}[-./]\d{1,2}[-./]\d{1,2}|\d{1,2}[-./]\d{1,2}[-./]\d{4})(?!\d)", cleaned))
    if len(tokens) == 2:
        rest = cleaned
        for match in reversed(tokens):
            rest = rest[:match.start()] + rest[match.end():]
        if re.fullmatch(r"[\s\-–—.,/]*", rest):
            dates = []
            try:
                for match in tokens:
                    parts = re.split(r"[-./]", match.group())
                    y, m, d = parts if len(parts[0]) == 4 else parts[::-1]
                    dates.append(dt.date(int(y), int(m), int(d)))
                if dates[0] <= dates[1]:
                    return Period(raw=raw, start=dates[0].isoformat(), end=dates[1].isoformat(),
                                  year=dates[1].year, status=PeriodStatus.EXACT)
            except ValueError:
                pass
    if re.fullmatch(r"(?:ZA\s+)?(?:(?:ROK|ROKU)\s+)?(?:19|20)\d{2}(?:\s*(?:R\.?|ROK|ROKU))?", text):
        return Period(raw=raw, year=int(re.search(r"(?:19|20)\d{2}", text)[0]), status=PeriodStatus.YEAR_ONLY)
    return Period(raw=raw, status=PeriodStatus.AMBIGUOUS)


def _positions(entries, kind):
    if not isinstance(entries, list):
        return False
    for item in entries:
        if not isinstance(item, dict):
            return False
        positions = item.get("pozycja") if kind == "full" else [item]
        if not isinstance(positions, list) or not positions:
            return False
        if any(not isinstance(p, dict) or not isinstance(p.get("zaOkresOdDo"), str) for p in positions):
            return False
    return True


def parse_source(raw: bytes, requested_krs: str, kind: str, registry: str = "P") -> ParsedSource:
    result = ParsedSource(requested_krs=requested_krs, kind=kind)
    try:
        root = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        result.issues = ["INVALID_JSON"]
        return result
    try:
        od = root["odpis"]
        header = od["naglowekA" if kind == "current" else "naglowekP"]
        data = od["dane"]
        if not isinstance(od, dict) or not isinstance(header, dict) or not isinstance(data, dict):
            raise TypeError
        returned = header["numerKRS"]
        if not isinstance(returned, str) or not re.fullmatch(r"[0-9]{10}", returned):
            raise ValueError
        result.returned_krs = returned
        if returned != requested_krs:
            result.issues = ["KRS_CONFLICT"]
            return result
        if header.get("rejestr") != {"P": "RejP", "S": "RejS"}.get(registry) or od.get("rodzaj") != ("Aktualny" if kind == "current" else "Pełny"):
            raise ValueError
    except (KeyError, TypeError, ValueError):
        result.issues = ["UNSUPPORTED_IDENTITY_SCHEMA"]
        return result
    if registry != "P":
        result.issues = ["UNSUPPORTED_REGISTRY"]
        return result
    result.schema_id = "P_CURRENT_V1" if kind == "current" else "P_FULL_V1"
    result.company = {"stan_zrodla": header.get("stanZDnia"), "rodzaj_odpisu": kind}
    # Full-extract identity details have a different historical shape; don't guess the latest name.
    if kind == "current":
        subject = data.get("dzial1", {}).get("danePodmiotu", {}) if isinstance(data.get("dzial1"), dict) else {}
        if isinstance(subject, dict):
            for key in ["nazwa"]:
                if isinstance(subject.get(key), str): result.company[key] = subject[key]
            ids = subject.get("identyfikatory", {})
            if isinstance(ids, dict):
                for key in ["nip", "regon"]:
                    if isinstance(ids.get(key), str): result.company[key] = ids[key]
    section = data.get("dzial3")
    if not isinstance(section, dict):
        result.issues = ["UNSUPPORTED_SCHEMA:dzial3"]
        return result
    unit = section.get(BLOCKS["jednostkowe"])
    unit_known = isinstance(unit, dict) and (
        AUDIT_KEY in unit and _positions(unit[AUDIT_KEY], kind)
        or ANNUAL_KEY in unit and _positions(unit[ANNUAL_KEY], kind))
    for scope, block_name in BLOCKS.items():
        prefix = f"/odpis/dane/dzial3/{block_name}"
        if block_name not in section and scope == "skonsolidowane" and unit_known:
            continue
        block = section.get(block_name)
        if not isinstance(block, dict):
            result.issues.append(f"UNSUPPORTED_SCHEMA:{block_name}")
            continue
        if AUDIT_KEY not in block:
            if scope == "jednostkowe" and ANNUAL_KEY in block and _positions(block[ANNUAL_KEY], kind):
                continue
            result.issues.append(f"UNSUPPORTED_SCHEMA:{block_name}/{AUDIT_KEY}")
            continue
        items = block[AUDIT_KEY]
        if not isinstance(items, list):
            result.issues.append(f"UNSUPPORTED_SCHEMA:{block_name}/{AUDIT_KEY}")
            continue
        for i, item in enumerate(items):
            path = f"{prefix}/{AUDIT_KEY}/{i}"
            positions = item.get("pozycja") if kind == "full" and isinstance(item, dict) else [item] if kind == "current" else None
            if not isinstance(positions, list) or not positions:
                result.issues.append(f"INVALID_MENTION:{path}")
                continue
            for j, position in enumerate(positions):
                item_path = f"{path}/pozycja/{j}" if kind == "full" else path
                if not isinstance(position, dict) or not isinstance(position.get("zaOkresOdDo"), str):
                    result.issues.append(f"INVALID_MENTION:{item_path}")
                    continue
                period = parse_period(position["zaOkresOdDo"])
                if period.status in (PeriodStatus.EMPTY, PeriodStatus.AMBIGUOUS):
                    result.issues.append(f"PERIOD_{period.status}:{item_path}")
                entry_state = "aktualny" if kind == "current" else "nieustalony"
                if kind == "full" and "nrWpisuWykr" in position:
                    deleted = position["nrWpisuWykr"]
                    entries = header.get("wpis")
                    known_entries = {str(e.get("numerWpisu")) for e in entries if isinstance(e, dict)} if isinstance(entries, list) else set()
                    if isinstance(deleted, str) and deleted.isascii() and deleted.isdigit() and int(deleted) > 0 and deleted in known_entries:
                        entry_state = "historyczny"
                    else:
                        result.issues.append(f"UNSUPPORTED_ENTRY_STATE:{item_path}")
                metadata = {k: v for k, v in position.items() if k != "zaOkresOdDo"}
                result.mentions.append(Mention(scope=scope, period=period, path=item_path,
                                               entry_state=entry_state, metadata=metadata))
    result.complete = not any(x.startswith(("UNSUPPORTED", "INVALID_MENTION")) for x in result.issues)
    return result


def period_key(mention):
    period = mention["period"]
    if period["status"] == "EXACT": return (mention["scope"], "dates", period["start"], period["end"])
    if period["status"] == "YEAR_ONLY": return (mention["scope"], "year", period["year"])
    # Assessment adds source + position identity for unknown periods.
    return (mention["scope"], "raw", period["raw"])
