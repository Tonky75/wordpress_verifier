import os
import uuid
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font, PatternFill
from openpyxl.workbook.child import INVALID_TITLE_REGEX
from openpyxl.utils import get_column_letter

from models.i18n import tr


DIFFERENCE_COLUMNS = (
    "relative_path",
    "type",
    "differences",
    "remote_path",
    "local_path",
    "remote_size",
    "local_size",
    "remote_created",
    "local_created",
    "remote_modified",
    "local_modified",
    "remote_sha256",
    "local_sha256",
    "remote_crc32",
    "local_crc32",
)


REPORT_NAME = "report_confronto"


def default_report_path(database_path):
    """Return a timestamped report path next to the database."""
    timestamp = datetime.now().strftime("%Y-%m-%d-%H%M%S")
    return Path(database_path).expanduser().with_name(
        f"{timestamp}-{REPORT_NAME}.xlsx"
    )


def _safe_excel_value(value):
    if isinstance(value, str):
        value = ILLEGAL_CHARACTERS_RE.sub("\ufffd", value)
        if value.startswith(("=", "+", "-", "@")):
            return "'" + value
    return value


def _sheet_title(key):
    """Return a translated title within the limits set by Excel."""
    title = INVALID_TITLE_REGEX.sub(" ", _safe_excel_value(tr(key)))
    return title.strip("' ")[:31] or key.rsplit("_", 1)[-1]


def _append_header(worksheet, values):
    fill = PatternFill(fill_type="solid", fgColor="1F4E78")
    font = Font(bold=True, color="FFFFFF")
    cells = []
    for value in values:
        cell = WriteOnlyCell(worksheet, value=_safe_excel_value(value))
        cell.fill = fill
        cell.font = font
        cells.append(cell)
    worksheet.append(cells)


def _discard_write_only_workbook(workbook):
    for worksheet in workbook.worksheets:
        writer = worksheet._writer
        if writer is not None:
            worksheet.close()
            writer.cleanup()
    workbook.close()


def write_excel_report(
    comparison,
    output_path,
    check_cancelled=None,
    progress_callback=None,
):
    output_path = Path(output_path).expanduser()
    if output_path.suffix.lower() != ".xlsx":
        raise ValueError(tr("report.wrong_extension"))
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = output_path.with_name(
        f".{output_path.stem}.{uuid.uuid4().hex}.tmp.xlsx"
    )

    workbook = Workbook(write_only=True)
    ready_to_save = False
    try:
        summary = workbook.create_sheet(_sheet_title("report.sheet_summary"))
        _append_header(summary, (tr("report.item"), tr("report.value")))
        for label, value in (
            (tr("report.scan"), comparison["scan_id"]),
            (
                tr("report.generated"),
                datetime.now().astimezone().isoformat(timespec="seconds"),
            ),
            (tr("report.remote_files"), comparison["remote_count"]),
            (tr("report.local_files"), comparison["local_count"]),
            (tr("report.identical"), comparison["identical"]),
            (tr("report.only_remote"), len(comparison["only_remote"])),
            (tr("report.only_local"), len(comparison["only_local"])),
            (tr("report.different"), len(comparison["different"])),
            (tr("report.unverified"), len(comparison.get("unverified", ()))),
            (tr("report.rows"), len(comparison["differences"])),
            (
                tr("report.status"),
                comparison.get("status_label") or tr("scan_status.unknown"),
            ),
            (
                tr("report.started"),
                comparison.get("started_at") or tr("report.not_available"),
            ),
            *((tr("report.warning"), text) for text in comparison.get("warnings", ())),
        ):
            summary.append((_safe_excel_value(label), _safe_excel_value(value)))
        summary.column_dimensions["A"].width = 34
        summary.column_dimensions["B"].width = 48

        details = workbook.create_sheet(_sheet_title("report.sheet_differences"))
        _append_header(
            details, [tr(f"report.{column}") for column in DIFFERENCE_COLUMNS]
        )
        widths = (48, 20, 42, 48, 48, 22, 22, 26, 26, 26, 26, 68, 68, 18, 18)
        for index, width in enumerate(widths, start=1):
            details.column_dimensions[get_column_letter(index)].width = width
        details.freeze_panes = "A2"

        differences = comparison["differences"]
        total = len(differences)
        progress_step = max(1, total // 100)
        for index, difference in enumerate(differences, start=1):
            if check_cancelled is not None:
                check_cancelled()
            remote = difference["remote"] or {}
            local = difference["local"] or {}
            details.append(tuple(
                _safe_excel_value(value)
                for value in (
                    difference["path"],
                    difference["kind"],
                    "; ".join(difference["fields"]),
                    remote.get("full_path"),
                    local.get("full_path"),
                    remote.get("size"),
                    local.get("size"),
                    remote.get("creation_date"),
                    local.get("creation_date"),
                    remote.get("modified_date"),
                    local.get("modified_date"),
                    remote.get("sha256"),
                    local.get("sha256"),
                    remote.get("crc32"),
                    local.get("crc32"),
                )
            ))
            if progress_callback is not None and (
                index % progress_step == 0 or index == total
            ):
                progress_callback(index, total)

        details.auto_filter.ref = (
            f"A1:{get_column_letter(len(DIFFERENCE_COLUMNS))}{total + 1}"
        )
        if check_cancelled is not None:
            check_cancelled()
        ready_to_save = True
        workbook.save(temp_path)
        if check_cancelled is not None:
            check_cancelled()
        os.replace(temp_path, output_path)
    finally:
        if not ready_to_save:
            _discard_write_only_workbook(workbook)
        temp_path.unlink(missing_ok=True)

    return str(output_path.resolve())


def generate_comparison_report(
    database,
    output_path,
    scan_id=None,
    check_cancelled=None,
    progress_callback=None,
):
    def report_progress(phase, done, total):
        if progress_callback is not None:
            progress_callback(phase, done, total)

    comparison = database.compare_detailed(
        scan_id,
        check_cancelled=check_cancelled,
        progress_callback=lambda done, total: report_progress(
            "comparison", done, total
        ),
    )
    report_path = write_excel_report(
        comparison,
        output_path,
        check_cancelled=check_cancelled,
        progress_callback=lambda done, total: report_progress(
            "export", done, total
        ),
    )
    return comparison, report_path
