import csv
import enum
import importlib
import io
import logging
import math
import operator
import structlog
import re
from abc import ABC, abstractmethod
from collections import Counter, defaultdict
from collections.abc import Iterable
from copy import copy
from dataclasses import dataclass, field
from datetime import date, datetime
from functools import cached_property
from pathlib import Path
from types import MappingProxyType
from typing import Any, ClassVar, Final, Mapping, Optional
from uuid import UUID

import openpyxl
import pandas as pd
import structlog
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import FileResponse, HttpRequest
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from core.models import (
    Actor,
    AppliedControl,
    Asset,
    AssetClass,
    FilteringLabel,
    Folder,
    RiskMatrix,
    Terminology,
    Threat,
    Vulnerability,
    Team,
)
from core.serializers import (
    AppliedControlWriteSerializer,
    AssetWriteSerializer,
    BaseModelSerializer,
)
from core.utils import (
    unescape_excel_formula,
)
from rest_framework.exceptions import APIException

from iam.models import Permission, RoleAssignment, User
from iam.utils import ViewableFilter
from tprm.models import Entity


logger = structlog.get_logger(__name__)


def resolve_container_name(
    request, default_prefix: str, override: Optional[str] = None
) -> str:
    """Return a user-supplied name for an imported container object (assessment,
    study, etc.) or a timestamped fallback.

    Data Wizard imports that create a single parent object (e.g. compliance /
    risk / findings assessments, EBIOS RM studies) let the client override the
    auto-generated name via the ``X-Name`` header, or the caller pass one
    directly. When both are absent or blank,
    ``{default_prefix}_{YYYYMMDD_HHMMSS}`` is used.
    """
    if override and override.strip():
        return override.strip()
    custom_name = ""
    if request is not None:
        custom_name = (request.headers.get("X-Name") or "").strip()
    if custom_name:
        return custom_name
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return f"{default_prefix}_{timestamp}"


def may_import(user: User, model_name: str, folder_id) -> bool:
    """Does *user* hold ``add_<model_name>`` where the import would write?"""
    # No target folder is legitimate: rows may carry their own `domain`, and
    # the per-record serializer check is what scopes those writes.
    if not folder_id:
        return RoleAssignment.has_permission_anywhere(user, f"add_{model_name}")

    try:
        folder = Folder.objects.filter(id=UUID(str(folder_id))).first()
    except ValueError:
        return False
    if folder is None:
        return False
    try:
        perm = Permission.objects.get(codename=f"add_{model_name}")
    except Permission.DoesNotExist:
        logger.error("No import permission defined", model_name=model_name)
        return False
    return RoleAssignment.is_access_allowed(user=user, perm=perm, folder=folder)


def resolve_accessible_target(model_class, target_id, user):
    """Resolve a client-supplied reconciliation target, scoped to the objects the
    user may change. Returns None when the id is unknown or out of reach."""
    if not target_id:
        return None
    change_ids = RoleAssignment.get_changeable_object_ids(user, model_class)
    return model_class.objects.filter(id=target_id, id__in=change_ids).first()


def get_accessible_folders_map(user: User) -> dict[str, UUID]:
    """
    Build a map of folder names to IDs that the provided user can access.
    Used by the data wizard import flow to validate targets.

    Deliberately view-scoped: consumers fall back to the request folder for any
    name absent from this map, so narrowing it to add-permitted folders would
    silently redirect a row instead of failing it. The write serializers reject
    the unauthorized folder loudly, which is the behaviour we want.
    """
    viewable_folders_ids = RoleAssignment.get_viewable_object_ids(user, Folder)
    folders_map = {
        f.name.lower(): f.id for f in Folder.objects.filter(id__in=viewable_folders_ids)
    }
    return folders_map


ZIP_MAGIC_NUMBER: Final[bytes] = bytes([0x50, 0x4B, 0x03, 0x04])

# Characters Excel forbids in sheet names, stripped by the task export
# (mirror of INVALID_CHARS in TaskTemplateViewSet.export_xlsx).
SHEET_NAME_INVALID_CHARS: Final[str] = r"[\\\/\?\*\[\]:]"


def is_excel_file(file: io.BytesIO) -> bool:
    file_data = file.read(len(ZIP_MAGIC_NUMBER))
    is_excel = file_data == ZIP_MAGIC_NUMBER
    file.seek(0)
    return is_excel


def read_csv_file(file: io.BytesIO) -> pd.DataFrame:
    """Read a CSV, detecting the delimiter among ``, ; \\t |`` (defaults to comma).

    Avoids pandas' ``sep=None`` sniffing, which treats any character as a
    candidate and misreads single-column files (e.g. picking ``n`` in ``name``).
    utf-8-sig transparently strips the BOM our CSV exports prepend for Excel,
    so the first column header is not corrupted.
    """
    sample = file.read(8192).decode("utf-8-sig", errors="replace")
    file.seek(0)
    try:
        sep = csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except csv.Error:
        sep = ","
    # Keep ref_ids as text: parsed as floats, "X.10" collapses onto "X.1".
    header = pd.read_csv(io.StringIO(sample), sep=sep, nrows=0).columns
    dtype = {c: str for c in header if str(c).strip().lower().endswith("ref_id")}
    return pd.read_csv(file, sep=sep, encoding="utf-8-sig", dtype=dtype).fillna("")


PROGRESS_COLUMNS: Final[tuple[str, ...]] = ("progress_field", "progress")

# Characters a number format shows, skips or repeats as is: in 0"%", the cell
# holds 75, not 0.75.
FORMAT_LITERAL: Final = re.compile(r'"[^"]*"|[\\_*].')
FORMAT_CONDITION: Final = re.compile(r"\[(<=|>=|<>|<|>|=)(-?\d+(?:\.\d+)?)\]")
FORMAT_OPERATORS: Final = {
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
    "=": operator.eq,
    "<>": operator.ne,
}


def _shown_as_percent(value: float, number_format: str) -> bool:
    """Whether Excel shows a number as a percentage. A format can hold sections:
    "positive;negative;zero", or with conditions such as "[<=1]0%;0"."""
    sections = FORMAT_LITERAL.sub("", number_format).split(";")[:3]
    positive = value > 0 or (value == 0 and len(sections) < 3)
    for section, applies in zip(sections, (positive, value < 0)):
        if condition := FORMAT_CONDITION.search(section):
            compare, limit = condition.groups()
            applies = FORMAT_OPERATORS[compare](value, float(limit))
        if applies:
            return "%" in section
    return "%" in sections[-1]


def percent_cells(
    file: io.BytesIO,
    sheet_name: int | str,
    column: int,
    *,
    max_row: int | None = None,
) -> dict[int, float]:
    """Numbers of a column's percent-formatted cells, by row (both 0-based), as
    percentages: Excel stores 75% as 0.75, and pandas drops the format.
    *max_row* is the number of rows to read, all of them by default."""
    file.seek(0)
    workbook = openpyxl.load_workbook(file, read_only=True, data_only=True)
    try:
        sheet = (
            workbook.worksheets[sheet_name]
            if isinstance(sheet_name, int)
            else workbook[sheet_name]
        )
        sheet.reset_dimensions()  # the declared size can be wrong
        rows = sheet.iter_rows(min_col=column + 1, max_col=column + 1, max_row=max_row)
        # Rounding only drops float noise: a formula giving 30% can hold
        # 0.30000000000000004. 75.5% stays 75.5, for the serializer to reject.
        return {
            row: round(cell.value * 100, 6)
            for row, cells in enumerate(rows)
            for cell in cells
            if cell.data_type == "n"
            and cell.value is not None
            and _shown_as_percent(cell.value, cell.number_format)
        }
    finally:
        workbook.close()
        file.seek(0)


def read_excel_sheet(
    file: io.BytesIO | pd.ExcelFile,
    sheet_name=0,
    *,
    percent_columns: tuple[str, ...] = (),
) -> pd.DataFrame:
    """Read a sheet keeping text cells as text (pandas would turn "1.10" into 1.1),
    while numeric, boolean and date cells keep their inferred dtypes.
    ref_id columns are always text, even when typed as numbers in Excel.
    Percent-formatted cells of *percent_columns* are read as percentages (75% is
    75); this needs the file itself, not a pd.ExcelFile."""
    df = pd.read_excel(file, sheet_name=sheet_name, dtype=object)
    for position, c in enumerate(df.columns):
        name = str(c).strip().lower()
        if name.endswith("ref_id"):
            df[c] = df[c].map(lambda v: v if pd.isna(v) else str(v))
        elif name in percent_columns:
            for row, percent in percent_cells(file, sheet_name, position).items():
                df.loc[row - 1, c] = percent  # the header is row 0
    return df.infer_objects()


def normalize_datetime_columns(df: pd.DataFrame) -> pd.DataFrame:
    """
    Convert datetime columns to ISO format strings.
    Uses date-only format (YYYY-MM-DD) when there is no time component,
    full ISO format otherwise. NaT values become empty strings.
    """
    for col in df.select_dtypes(include=["datetime64", "datetimetz"]).columns:
        df[col] = df[col].apply(
            lambda x: (
                x.strftime("%Y-%m-%d")
                if pd.notna(x) and x == x.normalize()
                else (x.isoformat() if pd.notna(x) else "")
            )
        )
    return df


def _parse_date(value: "datetime | date | str | int | bool | None") -> Optional[str]:
    """Normalize a value to a YYYY-MM-DD string for DRF DateField."""
    if not value or value == "":
        return None
    if isinstance(value, datetime):  # datetime first — it is a subclass of date
        return value.strftime("%Y-%m-%d")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, str) and "T" in value:
        return value.split("T")[0]
    return str(value)


def _parse_datetime(value) -> Optional[str]:
    """Normalize a value to an ISO datetime string for DRF DateTimeField."""
    if not value or value == "":
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def _parse_time_to_seconds(s: str) -> int | None:
    """Parse a time string like '4h', '2h30m', '24h10s', '01m30s' to seconds."""
    if not s:
        return None
    s = s.strip()
    try:
        return int(s)
    except ValueError:
        pass
    m = re.fullmatch(r"(?:(\d+)[dj])?(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?", s)
    if not m or not any(m.groups()):
        return None
    d, h, mn, sc = (int(x) if x else 0 for x in m.groups())
    return d * 86400 + h * 3600 + mn * 60 + sc


def _get_security_objective_scale() -> list:
    """Return the active security-objective scale from GlobalSettings."""
    from global_settings.models import GlobalSettings

    settings = GlobalSettings.objects.filter(name="general").first()
    scale_key = (
        settings.value.get("security_objective_scale", "1-4") if settings else "1-4"
    )
    return Asset.SECURITY_OBJECTIVES_SCALES[scale_key]


def _reverse_scale_value(display_val: str, scale: list) -> int | None:
    """Map a display value back to its raw 0-based index.

    The scale list maps raw index → display value.  We need the reverse:
    find the *first* index whose display value matches.
    Supports both numeric scales (1-4, 0-3, …) and string scales (FIPS-199).
    """
    # Try numeric comparison first
    try:
        numeric = int(display_val)
        for idx, sv in enumerate(scale):
            if isinstance(sv, (int, float)) and int(sv) == numeric:
                return idx
    except ValueError, TypeError:
        pass

    # Fall back to case-insensitive string comparison (e.g. FIPS-199)
    display_lower = display_val.strip().lower()
    for idx, sv in enumerate(scale):
        if str(sv).lower() == display_lower:
            return idx

    return None


def _parse_security_objectives(raw: str, scale: list | None = None) -> dict:
    """Parse 'confidentiality: 3,integrity: 2' → {key: {"value": int, "is_enabled": True}}.

    Values in the input are *display* values (scale-mapped).  They are
    reverse-mapped back to the raw 0-based index before storage so that
    an export → import round-trip is lossless.
    """
    result = {}
    if not raw:
        return result
    if scale is None:
        scale = _get_security_objective_scale()
    for part in str(raw).split(","):
        part = part.strip()
        if ":" not in part:
            continue
        key, _, val = part.partition(":")
        key = key.strip()
        v = _reverse_scale_value(val.strip(), scale)
        if v is not None and 0 <= v <= 4:
            result[key] = {"value": v, "is_enabled": True}
    return result


def _parse_recovery_objectives(raw: str) -> dict:
    """Parse 'rto: 4h,rpo: 5h,mtd: 6h' → {key: {"value": seconds}}."""
    result = {}
    if not raw:
        return result
    for part in str(raw).split(","):
        part = part.strip()
        if ":" not in part:
            continue
        key, _, val = part.partition(":")
        key = key.strip()
        secs = _parse_time_to_seconds(val.strip())
        if secs is not None and secs >= 0:
            result[key] = {"value": secs}
    return result


def _normalize_key(value: Any) -> str:
    from ..mapping import normalize  # mapping imports this module

    return normalize(value)


def _resolve_asset_class(value: Any, path_index: dict) -> Optional[AssetClass]:
    """Resolve a canonical asset class path, or an unambiguous leaf name."""
    if not isinstance(value, str):
        return None
    token = value.strip()
    if not token:
        return None

    normalized = "/".join(part.strip() for part in token.split("/") if part.strip())
    match = path_index.get(normalized.lower())
    if match is not None:
        return match

    # A path that names its parents is explicit: falling back to a leaf match
    # elsewhere in the tree would silently reclassify the asset.
    if "/" in normalized:
        return None

    candidates = [
        node
        for key, node in path_index.items()
        if key.split("/")[-1] == normalized.lower()
    ]
    return candidates[0] if len(candidates) == 1 else None


def _split_label_names(value: Any) -> set[str]:
    """Split a pipe-, comma- or newline-separated cell into label names."""
    if not isinstance(value, str):
        return set()
    return {name.strip() for name in re.split(r"[|,\n]", value) if name.strip()}


def _invalid_label_names(names: set[str]) -> list[str]:
    """Names FilteringLabel would reject, so a row can fail with a clear message."""
    field = FilteringLabel._meta.get_field("label")
    invalid = []
    for name in names:
        try:
            field.run_validators(name)
        except ValidationError:
            invalid.append(name)
    return sorted(invalid)


def _resolve_filtering_labels(value: Any) -> list[UUID]:
    """Parse pipe- or comma-separated label names and return list of FilteringLabel IDs.

    Labels that do not yet exist are created on the fly.
    """
    label_names = _split_label_names(value)
    label_ids: list[UUID] = []
    for label_name in label_names:
        label = FilteringLabel.objects.filter(label=label_name).first()
        if label is None:
            try:
                label = FilteringLabel(label=label_name)
                label.full_clean()
                label.save()
            except Exception:
                logging.error(f"Failed to save label: {value}")
                continue
        label_ids.append(label.id)
    return label_ids


def _resolve_actors(value: Any, unresolved: list[str] | None = None) -> list[UUID]:
    """Resolve separated user emails or team names to Actor IDs.

    Each entry is matched as a user email first, then as a team name; entries that
    match neither are skipped, since a typo must not silently become a new actor.
    Skipped entries are added to *unresolved* when given, to warn the importer.
    """
    if not isinstance(value, str):
        return []

    actor_ids: list[UUID] = []
    for entry in re.split(r"[|,;\n]", value):
        entry = entry.strip()
        if not entry:
            continue
        actor = (
            Actor.objects.filter(user__email__iexact=entry).first()
            or Actor.objects.filter(team__name__iexact=entry).first()
        )
        if actor is not None:
            actor_ids.append(actor.id)
        else:
            if unresolved is not None:
                unresolved.append(entry)
            # Masked: owner entries are emails, which have no place in the logs.
            logger.warning(
                "Import: could not resolve owner entry (masked: %s***); skipping.",
                entry[:4],
            )
    return actor_ids


def _resolve_vulnerabilities(
    value: str | None, folder: "Folder"
) -> tuple[list[UUID], list[str]]:
    """
    Parse pipe- or comma-separated vulnerability identifiers and return a tuple of
    (list of resolved Vulnerability IDs, list of values that failed to resolve).

    Each token is matched against existing vulnerabilities in the given folder by
    ref_id first, then by name.  If no match is found a new Vulnerability is created
    using the token as its name.
    """
    if not value or not isinstance(value, str):
        return [], []
    tokens = [t.strip() for t in re.split(r"[|,\n]", value) if t.strip()]
    vuln_ids: list[UUID] = []
    failed_tokens: list[str] = []
    for token in tokens:
        try:
            vuln = (
                Vulnerability.objects.filter(ref_id=token, folder=folder).first()
                or Vulnerability.objects.filter(
                    name__iexact=token, folder=folder
                ).first()
            )
            if vuln is None:
                create_kwargs = {"name": token, "folder": folder}
                ref_id_max = Vulnerability._meta.get_field("ref_id").max_length
                if len(token) <= ref_id_max:
                    create_kwargs["ref_id"] = token
                vuln = Vulnerability.objects.create(**create_kwargs)
            vuln_ids.append(vuln.id)
        except Exception:
            logging.exception(f"Failed to resolve vulnerability {token}")
            failed_tokens.append(token)
    return vuln_ids, failed_tokens


def _split_multi_separator(text: Any) -> list[str]:
    """Split a cell on newline, pipe, semicolon or comma; trimmed, non-empty."""
    if not text or not isinstance(text, str):
        return []
    return [item.strip() for item in re.split(r"[\n|;,]", text) if item.strip()]


@dataclass
class SideObjects:
    ids: list[UUID] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    created: list[str] = field(default_factory=list)
    # Tokens matching several objects with none a better fit; left unlinked.
    ambiguous: list[str] = field(default_factory=list)


def _resolve_named_objects(
    value: Any,
    folder: "Folder",
    request,
    model_class,
    serializer_class,
    extra_create_data: Optional[dict] = None,
    linked=None,
) -> SideObjects:
    """Resolve object names on a row to ids in *folder*, by ref_id then name.

    The *linked* objects (already on the record, wherever they live) are
    matched first, so re-importing an export does not duplicate them. Misses
    are created through the write serializer, and only when the user may add
    that model there; otherwise the token comes back in `failed`.
    """
    resolved = SideObjects()
    tokens = _split_multi_separator(value)
    if not tokens:
        return resolved

    may_create: Optional[bool] = None
    model_name = model_class._meta.model_name
    scopes = [model_class.objects.filter(folder=folder)]
    if linked is not None:
        scopes.insert(0, linked)
    for token in tokens:
        obj = next(
            (
                found
                for scope in scopes
                if (
                    found := scope.filter(ref_id=token).first()
                    or scope.filter(name__iexact=token).first()
                )
            ),
            None,
        )
        if obj is None:
            if may_create is None:
                may_create = may_import(request.user, model_name, folder.id)
            if not may_create:
                resolved.failed.append(token)
                continue
            serializer = serializer_class(
                data={
                    "name": token,
                    "folder": str(folder.id),
                    **(extra_create_data or {}),
                },
                context={"request": request},
            )
            if not serializer.is_valid():
                logger.warning(
                    "import_side_object_invalid",
                    model=model_name,
                    token=token,
                    errors=serializer.errors,
                )
                resolved.failed.append(token)
                continue
            obj = serializer.save()
            resolved.created.append(token)
        resolved.ids.append(obj.id)
    return resolved


def _resolve_assets(value: Any, folder: "Folder", request) -> SideObjects:
    return _resolve_named_objects(
        value,
        folder,
        request,
        Asset,
        AssetWriteSerializer,
        extra_create_data={"type": Asset.Type.SUPPORT},
    )


def _resolve_applied_controls(
    value: Any, folder: "Folder", request, linked=None
) -> SideObjects:
    return _resolve_named_objects(
        value,
        folder,
        request,
        AppliedControl,
        AppliedControlWriteSerializer,
        extra_create_data={"status": "to_do"},
        linked=linked,
    )


@dataclass(frozen=True)
class ThreatLookup:
    """The threats a risk import may link, keyed by ref_id and by lowered name.

    Candidates are the threats the user may view in the assessment's folder or
    one of its ancestors, the root folder holding the library ones; a sibling
    domain's threat is never a candidate. Each key maps to (distance, id)
    pairs, distance 0 being the assessment's folder itself.
    """

    by_ref_id: Mapping[str, list[tuple[int, UUID]]]
    by_name: Mapping[str, list[tuple[int, UUID]]]

    @classmethod
    def build(cls, user, folder: "Folder") -> "ThreatLookup":
        distances = {
            f.id: distance
            for distance, f in enumerate(folder.get_parent_folders(include_self=True))
        }
        by_ref_id: dict[str, list[tuple[int, UUID]]] = defaultdict(list)
        by_name: dict[str, list[tuple[int, UUID]]] = defaultdict(list)
        rows = Threat.objects.filter(
            folder_id__in=distances.keys(),
            id__in=RoleAssignment.get_viewable_object_ids(user, Threat),
        ).values_list("id", "ref_id", "name", "folder_id")
        for threat_id, ref_id, name, folder_id in rows:
            entry = (distances[folder_id], threat_id)
            if ref_id:
                by_ref_id[ref_id].append(entry)
            if name:
                by_name[name.casefold()].append(entry)
        return cls(by_ref_id=dict(by_ref_id), by_name=dict(by_name))


def _resolve_threats(value: Any, lookup: ThreatLookup) -> SideObjects:
    """Link threats by ref_id, then by name; never creates one.

    The match in the nearest folder wins, so a domain's own threat shadows an
    inherited one; a tie there is reported as ambiguous instead of linking
    one of them arbitrarily.
    """
    resolved = SideObjects()
    for token in _split_multi_separator(value):
        matches = lookup.by_ref_id.get(token) or lookup.by_name.get(token.casefold())
        if not matches:
            resolved.failed.append(token)
            continue
        nearest = min(distance for distance, _ in matches)
        candidates = {
            threat_id for distance, threat_id in matches if distance == nearest
        }
        if len(candidates) > 1:
            resolved.ambiguous.append(token)
        else:
            resolved.ids.append(candidates.pop())
    return resolved


class ViewableNames:
    """Finds, by name, the objects of a model that a user can view.

    A hidden object is never a candidate, so it reads as a missing one.
    """

    def __init__(self, user, model):
        self.user = user
        self.model = model
        self._distances: dict[str, dict[UUID, int]] = {}

    @staticmethod
    def clean(value: Any) -> str:
        return "" if value is None else str(unescape_excel_formula(value)).strip()

    @cached_property
    def _index(self) -> dict[str, list[tuple[UUID, str, UUID, str]]]:
        """(id, name, folder id, ref_id) of each object, by folded name."""
        index = defaultdict(list)
        for pk, name, folder_id, ref_id in self._rows():
            name = name.strip()
            index[name.casefold()].append((pk, name, folder_id, (ref_id or "").strip()))
        return dict(index)

    def _rows(self) -> Iterable[tuple[UUID, str, UUID, str]]:
        return self._viewable(self.model).values_list(
            "id", "name", "folder_id", "ref_id"
        )

    def _viewable(self, model):
        return model.objects.filter(
            id__in=RoleAssignment.get_viewable_object_ids(self.user, model)
        )

    @cached_property
    def ids(self) -> set[UUID]:
        return {entry[0] for entries in self._index.values() for entry in entries}

    def __contains__(self, value: Any) -> bool:
        return self.clean(value).casefold() in self._index

    def _folder_distances(self, folder_id) -> dict[UUID, int]:
        """Steps up from the folder to itself and to each of its ancestors."""
        key = str(folder_id or "")
        if key not in self._distances:
            folder = Folder.objects.filter(id=folder_id).first() if key else None
            ancestry = folder.get_parent_folders(include_self=True) if folder else []
            self._distances[key] = {f.id: i for i, f in enumerate(ancestry)}
        return self._distances[key]

    def match(
        self,
        value: Any,
        folder_id,
        linked: set = frozenset(),
        claimed: set = frozenset(),
        ref_id: str = "",
    ) -> set[UUID]:
        """The objects *value* names best: none, one, or several when it is a tie.

        Objects already *linked* win, then the nearest folder going up from
        *folder_id*, then the exact casing. *claimed* objects are left out, and those
        of another reference when *ref_id* is given.
        """
        name = self.clean(value)
        found = {
            pk: (spelling, folder)
            for pk, spelling, folder, ref in self._index.get(name.casefold(), [])
            if pk not in claimed and ref_id in ("", ref)
        }

        def best_spelled(pks: set[UUID]) -> set[UUID]:
            return {pk for pk in pks if found[pk][0] == name} or pks

        if already := linked & found.keys():
            return best_spelled(already)
        distances = self._folder_distances(folder_id)
        ranked = {
            pk: distances.get(folder, len(distances))
            for pk, (_, folder) in found.items()
        }
        nearest = min(ranked.values(), default=None)
        return best_spelled({pk for pk, d in ranked.items() if d == nearest})

    def resolve(
        self, value: Any, label: str, folder_id, linked: set = frozenset()
    ) -> tuple[Optional[UUID], Optional[str]]:
        """The one object *value* names, or the reason there is none."""
        matches = self.match(value, folder_id, linked)
        if len(matches) == 1:
            return matches.pop(), None
        return None, self.reason(matches, value, label)

    def split(self, value: Any) -> list[str]:
        """The names in a cell: one per line, or separated by commas. A line that is
        a name as a whole is not split."""
        names = []
        for line in str(value or "").splitlines():
            names += [line] if line in self else line.split(",")
        return [name for name in map(self.clean, names) if name]

    def match_all(
        self, names: list[str], folder_id, linked: set = frozenset()
    ) -> tuple[set[UUID], dict[str, set[UUID]]]:
        """The objects *names* stand for, a name listed twice standing for two, and
        the names that cannot be resolved with the objects they could each be."""
        found: set[UUID] = set()
        problems: dict[str, set[UUID]] = {}
        for name, count in Counter(names).items():
            while count > 0:
                matches = self.match(name, folder_id, linked, found)
                if not matches and name in self:
                    break
                if not 0 < len(matches) <= count:
                    problems[name] = matches
                    break
                found |= matches
                count -= len(matches)
        return found, problems

    def reason(
        self, matches: set[UUID], value: Any, label: str, ref_id: str = ""
    ) -> str:
        problem = "Several objects match" if matches else "Unknown"
        suffix = f" ({ref_id})" if ref_id else ""
        return f"{problem} {label} '{self.clean(value)}'{suffix}"


class AssigneeNames(ViewableNames):
    """Actors by user email, or by the name of a team or entity the user can view."""

    def __init__(self, user):
        super().__init__(user, Actor)

    def _rows(self) -> Iterable[tuple[UUID, str, UUID, str]]:
        for pk, email in Actor.objects.filter(user__isnull=False).values_list(
            "id", "user__email"
        ):
            yield pk, email, None, ""
        for model in (Team, Entity):
            for pk, name, folder_id in (
                self._viewable(model)
                .filter(actor__isnull=False)
                .values_list("actor__id", "name", "folder_id")
            ):
                yield pk, name, folder_id, ""

    def including(self, actors: Iterable[Actor]) -> "AssigneeNames":
        """These names and those of *actors*, already assigned: an export shows every
        team, so a file can name one the user cannot view."""
        names = copy(self)
        names._index = dict(self._index)
        for actor in actors:
            if actor.pk not in self.ids:
                name = str(actor).strip()
                entry = (actor.pk, name, actor.specific.folder_id, "")
                key = name.casefold()
                names._index[key] = [*names._index.get(key, []), entry]
        return names


def _keep_unseen_links(data: dict, instance, viewable: ViewableFilter, *fields) -> dict:
    """*data* plus the links of *instance* the user cannot view: an export leaves
    them out, so a file cannot mention them and must not unlink them."""
    if instance is None:
        return data
    return data | {
        field: list(
            dict.fromkeys(
                [
                    *data[field],
                    *(
                        obj.pk
                        for obj in getattr(instance, field).all()
                        if not viewable.allows(obj)
                    ),
                ]
            )
        )
        for field in fields
        if field in data
    }


def _terminology_labels(term: Terminology) -> set[str]:
    """Lowered names a cell may use for *term*: internal, displayed, translated."""
    labels = {term.name, str(term)}
    for value in (term.translations or {}).values():
        labels.add(value.get("name") if isinstance(value, dict) else value)
    return {
        label.strip().lower()
        for label in labels
        if isinstance(label, str) and label.strip()
    }


def _qualification_index(terms) -> dict[str, set[UUID]]:
    index: dict[str, set[UUID]] = defaultdict(set)
    for term in terms:
        for label in _terminology_labels(term):
            index[label].add(term.id)
    return dict(index)


def _resolve_qualifications(value: Any, index: Mapping[str, set[UUID]]) -> SideObjects:
    """Link visible qualifications by name or translation; never creates one."""
    resolved = SideObjects()
    for token in _split_multi_separator(value):
        key = token.lower()
        matches = (
            index.get(key)
            or index.get(key.replace(" ", "_"))
            or index.get(unescape_excel_formula(key))
        )
        if not matches:
            resolved.failed.append(token)
        elif len(matches) > 1:
            resolved.ambiguous.append(token)
        else:
            resolved.ids.extend(matches - set(resolved.ids))
    return resolved


def _resolve_owners(value: Any, unresolved: list[str] | None = None) -> list[UUID]:
    """Owners: user emails or team names separated like any actor list, each
    actor kept once."""
    return list(dict.fromkeys(_resolve_actors(value, unresolved)))


def _read_progress(record: dict) -> Optional[str]:
    """Progress of a control or policy, None when blank. The serializer checks its
    type and range, so a bad value fails the row."""
    for column in PROGRESS_COLUMNS:
        value = record.get(column)
        if not is_blank_cell(value):
            return str(value).strip().removesuffix("%")
    return None


def _owner_warning(record: dict, unresolved: list[str]) -> Optional["Error"]:
    """The row is still imported, without the owners nobody could be found for."""
    if not unresolved:
        return None
    return Error(
        record=record,
        error=f"owner: no user or team found for {', '.join(sorted(unresolved))}",
        is_warning=True,
    )


def build_matrix_mappings(risk_matrix: RiskMatrix) -> dict:
    """Label-to-value mappings for probability and impact, translations included.

    A level's value is its position in the matrix definition, which is how
    risk scenarios index levels everywhere else. Levels carry no reliable
    "id": built-in libraries and builder-published matrices omit it.
    """
    mappings: dict[str, dict[str, int]] = {"probability": {}, "impact": {}}

    try:
        matrix_definition = risk_matrix.json_definition
        for dimension in ("probability", "impact"):
            for index, entry in enumerate(matrix_definition.get(dimension, [])):
                name = entry.get("name", "")
                if name:
                    mappings[dimension][name.strip().lower()] = index
                for translation in (entry.get("translations") or {}).values():
                    translated = translation.get("name", "")
                    if translated:
                        mappings[dimension][translated.strip().lower()] = index
    except Exception:
        logger.warning("matrix_mappings_build_failed", exc_info=True)

    return mappings


# Label the exports write for an unrated level (see RiskScenario._get_risk_data).
NOT_RATED_LABEL = "--"


def is_blank_cell(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def map_risk_value(value: Any, mapping_dict: dict) -> int:
    """Map a probability/impact label to its matrix value, -1 when undefined."""
    if is_blank_cell(value):
        return -1
    clean_value = str(value).strip().lower()
    if clean_value == NOT_RATED_LABEL:
        return -1
    if clean_value in mapping_dict:
        return mapping_dict[clean_value]
    logger.warning(
        "risk_value_unmapped",
        value=str(value),
        available=list(mapping_dict.keys()),
    )
    return -1


class RecordFileType(enum.StrEnum):
    XLSX = "Excel"
    CSV = "CSV"
    XML = "XML"

    def get_error(self) -> str:
        match self:
            case RecordFileType.XLSX:
                return "ExcelParsingFailed"
            case RecordFileType.CSV:
                return "CSVParsingFailed"
            case RecordFileType.XML:
                return "XMLParsingFailed"
            case _:
                raise NotImplementedError(
                    f"Unreachable code detected (unknown {type(self).__name__} enum variant)."
                )


class ConflictMode(enum.StrEnum):
    STOP = "stop"
    SKIP = "skip"
    UPDATE = "update"


class ModelType(enum.StrEnum):
    TPRM = "TPRM"
    EBIOS_RM_STUDY_ARM = "EbiosRMStudyARM"
    EBIOS_RM_STUDY_EXCEL = "EbiosRMStudyExcel"
    EBIOS_RM_STUDY_EGERIE_XML = "EbiosRMStudyEgerieXML"
    ASSET = "Asset"
    APPLIED_CONTROL = "AppliedControl"
    PERIMETER = "Perimeter"
    USER = "User"
    COMPLIANCE_ASSESSMENT = "ComplianceAssessment"
    CYFUN_ASSESSMENT = "CyFunAssessment"
    FINDINGS_ASSESSMENT = "FindingsAssessment"
    RISK_ASSESSMENT = "RiskAssessment"
    ELEMENTARY_ACTION = "ElementaryAction"
    REFERENCE_CONTROL = "ReferenceControl"
    THREAT = "Threat"
    PROCESSING = "Processing"
    FOLDER = "Folder"
    EVIDENCE = "Evidence"
    POLICY = "Policy"
    SECURITY_EXCEPTION = "SecurityException"
    INCIDENT = "Incident"
    TASK_TEMPLATE = "TaskTemplate"
    VULNERABILITY = "Vulnerability"
    BUSINESS_IMPACT_ANALYSIS = "BusinessImpactAnalysis"
    METRIC_INSTANCE = "MetricInstance"
    METRIC_SAMPLE = "CustomMetricSample"

    @staticmethod
    def from_string(model_type: str) -> Optional["ModelType"]:
        """Returns a ModelType on success, otherwise return None."""
        try:
            return ModelType(model_type)
        except ValueError:
            return


# ModelType values are model class names; only multi-object imports need an entry here.
IMPORT_ROOT_MODEL: dict[ModelType, str] = {
    ModelType.TPRM: "entity",
    ModelType.EBIOS_RM_STUDY_ARM: "ebiosrmstudy",
    ModelType.EBIOS_RM_STUDY_EXCEL: "ebiosrmstudy",
    ModelType.EBIOS_RM_STUDY_EGERIE_XML: "ebiosrmstudy",
    ModelType.CYFUN_ASSESSMENT: "complianceassessment",
}


IMPORT_TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "import_templates"

# Models without an entry (ComplianceAssessment, CyFun, EBIOS variants) have no
# generic template: their file depends on a framework or comes from an external tool.
IMPORT_TEMPLATES: dict[ModelType, str] = {
    ModelType.ASSET: "assets_template.xlsx",
    ModelType.APPLIED_CONTROL: "applied_controls_template.xlsx",
    ModelType.PERIMETER: "perimeters_template.xlsx",
    ModelType.USER: "users_template.xlsx",
    ModelType.ELEMENTARY_ACTION: "elementary_actions_template.xlsx",
    ModelType.REFERENCE_CONTROL: "reference_controls_template.xlsx",
    ModelType.THREAT: "threats_template.xlsx",
    ModelType.FOLDER: "domains_template.xlsx",
    ModelType.SECURITY_EXCEPTION: "security_exceptions_template.xlsx",
    ModelType.INCIDENT: "incidents_template.xlsx",
    ModelType.POLICY: "policies_template.xlsx",
    ModelType.VULNERABILITY: "vulnerabilities_template.xlsx",
    ModelType.PROCESSING: "processings_template.xlsx",
    ModelType.TPRM: "third_parties_template.xlsx",
    ModelType.FINDINGS_ASSESSMENT: "findings_assessment_template.xlsx",
    ModelType.RISK_ASSESSMENT: "risk_assessment_template.xlsx",
    ModelType.BUSINESS_IMPACT_ANALYSIS: "business_impact_analysis_template.xlsx",
    ModelType.TASK_TEMPLATE: "tasks_template.xlsx",
    ModelType.EVIDENCE: "evidences_template.xlsx",
    ModelType.METRIC_INSTANCE: "metric_instances_template.xlsx",
    ModelType.METRIC_SAMPLE: "metric_samples_template.xlsx",
}


class ImportTemplateView(APIView):
    def get(self, request, model_type: str):
        parsed = ModelType.from_string(model_type)
        filename = IMPORT_TEMPLATES.get(parsed) if parsed else None
        if filename is None:
            return Response(
                {"error": "noTemplateAvailable"}, status=status.HTTP_404_NOT_FOUND
            )
        return FileResponse(
            (IMPORT_TEMPLATES_DIR / filename).open("rb"),
            as_attachment=True,
            filename=filename,
        )


@dataclass(frozen=True)
class Error:
    record: dict
    error: str
    is_warning: bool = False
    # A reference that does not resolve is not a conflict: "stop" goes on after it
    is_unresolved_reference: bool = False

    def to_dict(self) -> dict:
        return {"record": self.record, "error": self.error}


def readable_error(error: Any) -> str:
    """'field: message' text for a validation error, whatever its shape, instead
    of the repr of DRF's ErrorDetail objects."""
    if isinstance(error, APIException):
        error = error.detail
    elif isinstance(error, ValidationError):
        error = getattr(error, "message_dict", None) or error.messages
    elif isinstance(error, Exception):
        # Any other exception may carry database or code internals.
        logger.error("Unexpected import error", error=error)
        return "Unexpected error, see the server logs"
    if isinstance(error, dict):
        # "a: x; b: y", without the ".;" a period-ending message would leave.
        return "; ".join(
            (
                readable_error(v)
                if k == "non_field_errors"
                else f"{k}: {readable_error(v)}"
            ).rstrip(".")
            for k, v in error.items()
        )
    if isinstance(error, (list, tuple)):
        return " ".join(readable_error(v) for v in error)
    return str(error)


class FolderScopeError(ValueError):
    """Raised when an existing-record lookup cannot be scoped to a folder."""


def _parse_bool_cell(value: object, *, binary_only: bool = False) -> Optional[bool]:
    """Parse a boolean cell. Returns None when the value is unrecognized.

    binary_only additionally rejects numbers other than 0/1, for columns where
    a stray 2 is a data error rather than spreadsheet truthiness.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        if math.isnan(value) or math.isinf(value):
            return None
        if binary_only and value not in (0, 1):
            return None
        return value != 0
    if isinstance(value, str):
        token = value.strip().lower()
        if token in {"true", "yes", "y", "1", "1.0", "oui", "vrai", "x"}:
            return True
        if token in {"false", "no", "n", "0", "0.0", "non", "faux"}:
            return False
    return None


def _bool_cell_or_false(value: object) -> bool:
    """Lenient variant: blanks and unrecognized values read as False."""
    return _parse_bool_cell(value) is True


@dataclass
class Result:
    created: int = 0
    updated: int = 0
    skipped: int = 0
    failed: int = 0
    stopped: bool = False
    errors: list[Error] = field(default_factory=list)
    warnings: list[Error] = field(default_factory=list)
    details: dict = field(default_factory=dict)

    @property
    def successful(self) -> int:
        return self.created + self.updated

    def add_created(self):
        self.created += 1

    def add_updated(self):
        self.updated += 1

    def add_skipped(self):
        self.skipped += 1

    def add_error(self, error: Error, fail_count: int = 1):
        self.failed += fail_count
        self.errors.append(error)

    def to_dict(self) -> dict:
        return {
            "successful": self.successful,
            "created": self.created,
            "updated": self.updated,
            "skipped": self.skipped,
            "failed": self.failed,
            "stopped": self.stopped,
            "errors": [error.to_dict() for error in self.errors],
            **(
                {"warnings": [w.to_dict() for w in self.warnings]}
                if self.warnings
                else {}
            ),
            **({"details": self.details} if self.details else {}),
        }


@dataclass(frozen=True)
class BaseContext:
    request: HttpRequest
    folders_map: dict[str, UUID] = field(default_factory=dict)
    folder_id: Optional[str] = None
    perimeter_id: Optional[str] = None
    matrix_id: Optional[str] = None
    framework_id: Optional[str] = None
    on_conflict: ConflictMode = ConflictMode.STOP
    # Existing composite container to reconcile the import into, if any.
    target_id: Optional[str] = None
    # Name for a container this import creates, overriding the timestamped one.
    container_name: Optional[str] = None


class RecordConsumer[Context = None](ABC):
    SERIALIZER_CLASS: ClassVar[type[BaseModelSerializer]]
    # Maps record_data keys to possible source record keys when they differ.
    # Override in subclasses that use alternative/aliased column names.
    SOURCE_KEY_MAP: ClassVar[Mapping[str, list[str]]] = MappingProxyType({})

    def __init__(self, base_context: BaseContext):
        self.request = base_context.request
        self.folders_map = base_context.folders_map
        self.folder_id = base_context.folder_id
        self.perimeter_id = base_context.perimeter_id
        self.matrix_id = base_context.matrix_id
        self.framework_id = base_context.framework_id
        self.on_conflict = base_context.on_conflict
        self.target_id = base_context.target_id
        self.container_name = base_context.container_name
        self.side_effects: dict[str, list[str]] = {}
        # The object each row stands for, by row index; a failed row has none
        self.row_ids: dict[int, UUID] = {}
        self._last_saved_id: Optional[UUID] = None
        self._viewable_ids: dict = {}

    def __init_subclass__(cls):
        provided_class = getattr(cls, "SERIALIZER_CLASS", None)
        is_defined = provided_class is not None
        is_serializer = is_defined and issubclass(provided_class, BaseModelSerializer)

        assert is_serializer, f"Invalid serializer for class {cls.__name__}"

    @classmethod
    def get_serializer_class(cls) -> type[BaseModelSerializer]:
        """Resolve the edition's serializer, mirroring what `SerializerFactory`
        does for viewsets. `SERIALIZER_CLASS` is bound at import time, so without
        this the enterprise override never reaches the importer and nested domains
        are rejected with `subDomainsRequirePro` even on PRO.
        """
        override_module = settings.MODULE_PATHS.get("serializers")
        if not override_module:
            return cls.SERIALIZER_CLASS
        module = importlib.import_module(override_module)
        return getattr(module, cls.SERIALIZER_CLASS.__name__, cls.SERIALIZER_CLASS)

    @abstractmethod
    def create_context(self) -> tuple[Context, Optional[Error]]:
        pass

    @abstractmethod
    def prepare_create(
        self, record: dict, context: Context
    ) -> tuple[dict, Optional[Error]]:
        pass

    def _viewable_objects(self, model):
        # Kept as an unevaluated queryset: rows this file wrote are found too.
        if model not in self._viewable_ids:
            self._viewable_ids[model] = RoleAssignment.get_viewable_object_ids(
                self.request.user, model
            )
        return model.objects.filter(id__in=self._viewable_ids[model])

    def find_existing(self, record_data: dict):
        """Find an existing record matching this data based on the model's fields_to_check.

        When ref_id is listed in fields_to_check and a non-empty ref_id is supplied,
        it is tried first (exact match + folder).  On miss the lookup falls back to
        the remaining fields (typically name) so that either identifier alone is
        sufficient to detect a duplicate.
        """
        model_class = self.SERIALIZER_CLASS.Meta.model
        fields_to_check = getattr(model_class, "fields_to_check", [])
        if not fields_to_check:
            return None

        folder_filter = {}
        if hasattr(model_class, "folder"):
            folder = record_data.get("folder") or self.folder_id
            if folder is None:
                raise FolderScopeError(
                    "Cannot resolve existing record without folder context: "
                    "provide an X-Folder-Id header or a 'domain' column"
                )
            folder_filter["folder"] = folder

        if "ref_id" in fields_to_check:
            ref_id = record_data.get("ref_id")
            if ref_id:
                existing = model_class.objects.filter(
                    ref_id=ref_id, **folder_filter
                ).first()
                if existing:
                    return existing

        query = {}
        for f in fields_to_check:
            if f == "ref_id":
                continue
            value = record_data.get(f)
            if value is None or value == "":
                continue
            if isinstance(value, str):
                query[f"{f}__iexact"] = value
            else:
                query[f] = value
        if not query:
            return None
        query.update(folder_filter)
        return model_class.objects.filter(**query).first()

    def _build_update_data(self, record: dict, record_data: dict) -> dict:
        """
        Filter record_data to only include fields that the user actually
        provided with non-empty values in the source record.
        Identity fields (used for matching) are always preserved.
        """
        model_class = self.SERIALIZER_CLASS.Meta.model
        identity_fields = set(getattr(model_class, "fields_to_check", []))
        if hasattr(model_class, "folder"):
            identity_fields.add("folder")

        update_data = {}
        for key, value in record_data.items():
            if key in identity_fields:
                update_data[key] = value
                continue
            source_keys = self.SOURCE_KEY_MAP.get(key, [key])
            # For M2M owner, propagate even when blank so UPDATE mode clears stale owners.
            # Names that resolved to nobody are not a blank: keep the owners (the
            # row's warning reports the names).
            if key == "owner" and any(sk in record for sk in source_keys):
                blank = all(not str(record.get(sk) or "").strip() for sk in source_keys)
                if value or blank:
                    update_data[key] = value
                continue
            if any(record.get(sk) not in (None, "") for sk in source_keys):
                update_data[key] = value

        return update_data

    def process_records(self, records: list[dict]) -> Result:
        results = Result()

        context, error = self.create_context()
        if error is not None:
            results.add_error(error, fail_count=len(records))
            return results

        model_class = self.SERIALIZER_CLASS.Meta.model
        viewable_ids = RoleAssignment.get_viewable_object_ids(
            self.request.user, model_class
        )
        viewable_ids = set(viewable_ids)

        def is_readable(pk) -> bool:
            # The set predates the loop: rows this file wrote are checked live.
            return pk in viewable_ids or RoleAssignment.is_object_readable(
                self.request.user, model_class, pk
            )

        for index, record in enumerate(records):
            record_data, error = self.prepare_create(record, context)
            if error is not None:
                if error.is_warning:
                    results.warnings.append(error)
                else:
                    results.add_error(error)
                    if (
                        self.on_conflict == ConflictMode.STOP
                        and not error.is_unresolved_reference
                    ):
                        results.stopped = True
                        break
                    continue

            existing = None
            internal_id = record.get("internal_id")
            if internal_id:
                try:
                    existing = model_class.objects.filter(pk=internal_id).first()
                except ValidationError, ValueError:
                    # A hand-edited id would otherwise abort the whole file.
                    results.add_error(
                        Error(
                            record=record, error=f"Invalid internal_id '{internal_id}'"
                        )
                    )
                    if self.on_conflict == ConflictMode.STOP:
                        results.stopped = True
                        break
                    continue
            if existing is not None and not is_readable(existing.pk):
                existing = None
            if existing is None:
                try:
                    existing = self.find_existing(record_data)
                except FolderScopeError as e:
                    results.add_error(Error(record=record, error=str(e)))
                    if self.on_conflict == ConflictMode.STOP:
                        results.stopped = True
                        break
                    continue
                # Matched by name or ref_id: the user may not see that record.
                if existing is not None and not is_readable(existing.pk):
                    results.add_error(
                        Error(record=record, error="Record already exists")
                    )
                    if self.on_conflict == ConflictMode.STOP:
                        results.stopped = True
                        break
                    continue

            if existing:
                match self.on_conflict:
                    case ConflictMode.SKIP:
                        self.row_ids[index] = existing.pk
                        results.add_skipped()
                        continue
                    case ConflictMode.STOP:
                        results.add_error(
                            Error(record=record, error="Record already exists")
                        )
                        results.stopped = True
                        break
                    case ConflictMode.UPDATE:
                        update_data = self._build_update_data(record, record_data)
                        error = self._write_record(update_data, instance=existing)
                        # An update can end the user's access (assignee cleared).
                        viewable_ids.discard(existing.pk)
                        if error:
                            results.add_error(Error(record=record, error=error))
                        else:
                            self.row_ids[index] = existing.pk
                            results.add_updated()
                        continue

            error = self._write_record(record_data)
            if error:
                results.add_error(Error(record=record, error=error))
                if self.on_conflict == ConflictMode.STOP:
                    results.stopped = True
                    break
            else:
                self.row_ids[index] = self._last_saved_id
                results.add_created()

        for key, names in self.side_effects.items():
            if names:
                results.details[key] = len(names)

        logger.info(
            f"{self.__class__.__name__} record processing complete. "
            f"Created: {results.created}, Updated: {results.updated}, "
            f"Skipped: {results.skipped}, Failed: {results.failed}"
        )
        return results

    def resolve_deferred(self, data: dict, instance=None) -> dict:
        """Resolve values whose resolution writes to the database.

        Runs only once a row is known to be written, inside the transaction of
        that write, so a skipped or rejected row leaves nothing behind.
        *instance* is the record being updated, None on creation.
        """
        return data

    def after_write(self, instance, created: bool) -> None:
        """Follow-up writes for a saved row, inside the transaction of that write."""

    def _write_record(self, data: dict, instance=None) -> Optional[str]:
        """Create, or update *instance*, from *data*; return an error or None."""
        with transaction.atomic():
            # Validation can raise too (e.g. PermissionDenied when linking an
            # object the user cannot view): that must fail the row, not the file.
            try:
                serializer = self.get_serializer_class()(
                    instance=instance,
                    data=self.resolve_deferred(data, instance),
                    partial=instance is not None,
                    context={"request": self.request},
                )
                if not serializer.is_valid():
                    transaction.set_rollback(True)
                    return readable_error(serializer.errors)
                saved = serializer.save()
                self.after_write(saved, created=instance is None)
                self._last_saved_id = saved.pk
            except Exception as e:
                transaction.set_rollback(True)
                return readable_error(e)
        return None

    def _record_side_effects(self, key: str, resolved: SideObjects) -> None:
        self.side_effects.setdefault(key, []).extend(resolved.created)


def normalize_df_columns(df: pd.DataFrame) -> pd.DataFrame:
    normalized = [str(c).strip().lower() for c in df.columns]
    seen, duplicates = set(), set()
    for col in normalized:
        (duplicates if col in seen else seen).add(col)
    if duplicates:
        raise ValueError(f"DuplicateColumns: {sorted(duplicates)}")
    df = df.copy()
    df.columns = normalized
    return df


@dataclass(frozen=True)
class ImportOptions:
    model_type: Optional[str]
    folder_id: Optional[str] = None
    perimeter_id: Optional[str] = None
    framework_id: Optional[str] = None
    matrix_id: Optional[str] = None
    target_id: Optional[str] = None
    campaign_id: Optional[str] = None
    entity_id: Optional[str] = None
    on_conflict: str = ConflictMode.STOP
    # Name of the container a single-container import creates (an audit, a
    # risk assessment...); None falls back to the X-Name header, then a timestamp.
    container_name: Optional[str] = None

    @classmethod
    def from_headers(cls, meta) -> "ImportOptions":
        # Empty header -> None, so a blank optional selector never reaches get(id="").
        return cls(
            model_type=meta.get("HTTP_X_MODEL_TYPE"),
            folder_id=meta.get("HTTP_X_FOLDER_ID") or None,
            perimeter_id=meta.get("HTTP_X_PERIMETER_ID") or None,
            framework_id=meta.get("HTTP_X_FRAMEWORK_ID") or None,
            matrix_id=meta.get("HTTP_X_MATRIX_ID") or None,
            target_id=meta.get("HTTP_X_TARGET_ID") or None,
            on_conflict=meta.get("HTTP_X_ON_CONFLICT", ConflictMode.STOP),
        )
