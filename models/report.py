import os
import uuid
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter


DIFFERENCE_HEADERS = (
    "Percorso relativo",
    "Tipo",
    "Differenze",
    "Percorso remoto",
    "Percorso locale",
    "Dimensione remota (byte)",
    "Dimensione locale (byte)",
    "Data creazione remota",
    "Data creazione locale",
    "Data modifica remota",
    "Data modifica locale",
    "SHA-256 remoto",
    "SHA-256 locale",
    "CRC32 remoto",
    "CRC32 locale",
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


def _append_header(worksheet, values):
    fill = PatternFill(fill_type="solid", fgColor="1F4E78")
    font = Font(bold=True, color="FFFFFF")
    cells = []
    for value in values:
        cell = WriteOnlyCell(worksheet, value=value)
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
        raise ValueError("Il rapporto deve avere estensione .xlsx.")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = output_path.with_name(
        f".{output_path.stem}.{uuid.uuid4().hex}.tmp.xlsx"
    )

    workbook = Workbook(write_only=True)
    ready_to_save = False
    try:
        summary = workbook.create_sheet("Riepilogo")
        _append_header(summary, ("Voce", "Valore"))
        for label, value in (
            ("Scansione", comparison["scan_id"]),
            (
                "Generato il",
                datetime.now().astimezone().isoformat(timespec="seconds"),
            ),
            ("File remoti", comparison["remote_count"]),
            ("File locali", comparison["local_count"]),
            ("File identici (dimensione, SHA-256, CRC32)", comparison["identical"]),
            ("Solo remoti", len(comparison["only_remote"])),
            ("Solo locali", len(comparison["only_local"])),
            ("File differenti (dimensione, SHA-256, CRC32)", len(comparison["different"])),
            ("Non verificati", len(comparison.get("unverified", ()))),
            ("Righe nel foglio Differenze", len(comparison["differences"])),
            ("Stato scansione", comparison.get("status_label") or "Sconosciuto"),
            ("Inizio scansione", comparison.get("started_at") or "Non disponibile"),
            *(("Avviso", text) for text in comparison.get("warnings", ())),
        ):
            summary.append((_safe_excel_value(label), _safe_excel_value(value)))
        summary.column_dimensions["A"].width = 34
        summary.column_dimensions["B"].width = 48

        details = workbook.create_sheet("Differenze")
        _append_header(details, DIFFERENCE_HEADERS)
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
            f"A1:{get_column_letter(len(DIFFERENCE_HEADERS))}{total + 1}"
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
