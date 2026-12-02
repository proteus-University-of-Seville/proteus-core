# ==========================================================================
# File: export_pdf.py
# Description: PyQT6 print to pdf dialog component.
# Date: 14/07/2023
# Version: 0.1
# Author: José María Delgado Sánchez
# ==========================================================================

# --------------------------------------------------------------------------
# Standard library imports
# --------------------------------------------------------------------------

import json
import re
import time
from pathlib import Path

# --------------------------------------------------------------------------
# Third-party library imports
# --------------------------------------------------------------------------


from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineScript
from PyQt6.QtGui import QPageLayout, QPageSize
from PyQt6.QtCore import QMarginsF, QTimer, QUrl
from PyQt6.QtWidgets import (
    QWidget,
    QLineEdit,
    QPushButton,
    QHBoxLayout,
    QVBoxLayout,
    QLabel,
    QFileDialog,
)


# --------------------------------------------------------------------------
# Project specific imports
# --------------------------------------------------------------------------

from proteus.model import PROTEUS_ACRONYM, PROTEUS_NAME
from proteus.application.resources.icons import Icons, ProteusIconType
from proteus.application.resources.translator import translate as _
from proteus.application.state.manager import StateManager
from proteus.controller.command_stack import Controller
from proteus.application.export_strategy import ExportStrategy

from basic.export.file_names import document_file_name


# --------------------------------------------------------------------------
# Constants
# --------------------------------------------------------------------------
FILE_EXTENSION_PDF: str = "pdf"

# A4 page with margins in millimetres (left, top, right, bottom). The header
# and the footer are drawn in the top and bottom margins.
PAGE_MARGINS_MM: QMarginsF = QMarginsF(20, 25, 20, 20)

# --------------------------------------------------------------------------
# Header, footer and page numbers, with the CSS paged media of Chromium 131
# or later (Qt WebEngine 6.10 or later; older versions ignore the rules):
# - @page margin boxes: project name (top left), document acronym and
#   version (top right) and "<page> / <pages>" (bottom centre).
# - Named pages: the cover (#document_cover) has no header or footer and
#   the table of contents (nav#toc) has no page number.
# - Chromium ignores counter-reset and counter-increment of the page
#   counter, so the numbers start at the first content page with a counter
#   style whose first value is that page (system: fixed <n>), measured
#   before printing (see ExportPDF._measure_front_pages). Pages beyond
#   PAGE_COUNTER_SYMBOLS fall back to decimal numbers (not shifted).
# The style is inserted at the beginning of <head>, so that a view can
# redefine it in its own style sheets, and the scripts run in the
# application world, so that they do not interfere with the scripts of the
# view.
# --------------------------------------------------------------------------
PAGE_STYLE_ID: str = "proteus-page-style"
PAGE_COUNTER_SYMBOLS: int = 2000
MARGIN_BOX_STYLE: str = "font-family: sans-serif; font-size: 9pt; color: #555;"


def count_pdf_pages(data: bytes) -> int:
    """
    Number of pages of a PDF printed by Chromium, given as bytes (0 if it
    cannot be read): the /Count of its root page tree, which Chromium writes
    uncompressed. QPdfDocument cannot be used here: loading a document while
    Qt WebEngine is printing blocks the application (both use PDFium).
    """
    counts = [
        int(count)
        for count in re.findall(rb"/Type\s*/Pages\b[^>]*?/Count\s+(\d+)", data or b"")
    ]
    if counts:
        return max(counts)
    return len(re.findall(rb"/Type\s*/Page\b(?!s)", data or b""))


def css_string(text: str) -> str:
    """
    CSS string literal with the given text.
    """
    text = " ".join(str(text or "").split())
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def page_style(project_name: str, document_label: str, front_pages: int) -> str:
    """
    CSS of the pages of the PDF: header, footer and page numbers counted
    from the page after the given number of front pages (cover and table
    of contents).
    """
    symbols: str = " ".join(f'"{n}"' for n in range(1, PAGE_COUNTER_SYMBOLS + 1))
    page_number: str = 'counter(page, proteus-page) " / " counter(pages, proteus-page)'
    return (
        f"@counter-style proteus-page {{ system: fixed {front_pages + 1}; symbols: {symbols}; }}\n"
        "#document_cover { page: proteus-cover; }\n"
        "nav#toc { page: proteus-toc; }\n"
        # The named pages already start the table of contents and the content
        # on a new page: the page break elements of the view after the cover
        # and the table of contents would be left alone on a blank page
        ":has(#document_cover) + .page-break, nav#toc + .page-break { display: none; }\n"
        "@page {\n"
        f"  @top-left {{ content: {css_string(project_name)}; {MARGIN_BOX_STYLE} }}\n"
        f"  @top-right {{ content: {css_string(document_label)}; {MARGIN_BOX_STYLE} }}\n"
        f"  @bottom-center {{ content: {page_number}; {MARGIN_BOX_STYLE} }}\n"
        "}\n"
        "@page proteus-cover {\n"
        "  @top-left { content: none; } @top-right { content: none; } @bottom-center { content: none; }\n"
        "}\n"
        "@page proteus-toc { @bottom-center { content: none; } }\n"
        # Chromium shrinks the whole document when printing if some element is
        # wider than the page (e.g. an image in a Markdown text or a long URL)
        "body { overflow-wrap: anywhere; }\n"
        # but not in header cells (labels and names are not broken inside
        # words), and the class pills and object codes of the cards, which
        # are kept in one line, must not shrink with their (narrower) column
        "th, th * { overflow-wrap: normal; }\n"
        "span.class_pill, span.object_code { min-width: max-content; }\n"
        "img, svg, video, canvas { max-width: 100%; height: auto; }\n"
        "pre { white-space: pre-wrap; }\n"
    )


def front_pages_only_script(content_width_mm: float) -> str:
    """
    Script that hides everything except the cover and the table of
    contents, to measure them. Chromium shrinks the whole document when
    printing if some element is wider than the page: the width of the
    content is measured with the printable width of the page and an
    invisible block as wide as the content is added, so that the front
    pages are shrunk as in the full document. It returns [false, false] (and
    hides nothing) if there are no front pages, otherwise [true, <whether
    the content is wider than the page>].
    """
    return f"""
(function () {{
  const front = [document.getElementById('document_cover'), document.querySelector('nav#toc')]
    .filter(element => element);
  window.proteusHidden = [];
  if (front.length === 0) return [false, false];

  // The page has no viewport (it is not shown): the width of the root
  // element is fixed to the printable width, measured with a probe
  const root = document.documentElement;
  const previousWidth = root.style.width;
  root.style.width = '{content_width_mm}mm';
  const probe = document.createElement('div');
  probe.style.cssText = 'width: {content_width_mm}mm; height: 0; position: absolute; left: 0;';
  document.body.appendChild(probe);
  const available = probe.getBoundingClientRect().width;
  probe.remove();
  let needed = 0;
  for (const element of document.body.querySelectorAll('*')) {{
    needed = Math.max(needed, element.getBoundingClientRect().right);
  }}
  root.style.width = previousWidth;

  (function hide(parent) {{
    for (const child of Array.from(parent.children)) {{
      if (front.includes(child)) continue;
      if (front.some(element => child.contains(element))) {{ hide(child); continue; }}
      window.proteusHidden.push([child, child.style.getPropertyValue('display'),
                                 child.style.getPropertyPriority('display')]);
      child.style.setProperty('display', 'none', 'important');
    }}
  }})(document.body);

  const tooWide = needed > available + 2;
  if (tooWide) {{
    const spacer = document.createElement('div');
    spacer.id = 'proteus-width-spacer';
    // Empty boxes do not count as overflow: 1px high, without taking space
    spacer.style.cssText = 'width: ' + Math.ceil(needed) + 'px; height: 1px; margin: 0 0 -1px 0; padding: 0; visibility: hidden;';
    front[front.length - 1].appendChild(spacer);
  }}
  return [true, tooWide];
}})();
"""


def page_style_script(css: str) -> str:
    """
    Script that inserts (or replaces) the page style at the beginning of
    <head>.
    """
    return (
        "(function () {"
        f" let style = document.getElementById('{PAGE_STYLE_ID}');"
        " if (!style) {"
        "  style = document.createElement('style');"
        f"  style.id = '{PAGE_STYLE_ID}';"
        "  document.head.insertBefore(style, document.head.firstChild);"
        " }"
        f" style.textContent = {json.dumps(css)};"
        " return true;"
        "})();"
    )


# Shows again what the script of front_pages_only_script hid
RESTORE_PAGE_SCRIPT: str = """
(function () {
  for (const [element, value, priority] of (window.proteusHidden || [])) {
    if (value) element.style.setProperty('display', value, priority);
    else element.style.removeProperty('display');
  }
  window.proteusHidden = [];
  const spacer = document.getElementById('proteus-width-spacer');
  if (spacer) spacer.remove();
  return true;
})();
"""


# --------------------------------------------------------------------------
# Class: ExportPDF
# Description: Class for the PROTEUS application export to PDF strategy.
# Date: 22/01/2024
# Version: 0.1
# Author: José María Delgado Sánchez
# --------------------------------------------------------------------------
class ExportPDF(ExportStrategy):
    """
    Class for the PROTEUS application export to PDF strategy.

    It exports the current view to PDF format. It uses PyQt6
    QWebEnginePage.printToPdf() method to perform the export.
    """

    # Suffix of the default file name (<document acronym>_html.pdf), so that
    # it does not collide with PDF files exported in other ways
    FILE_NAME_SUFFIX: str = "html"

    # ----------------------------------------------------------------------
    # Method     : __init__
    # Description: Class constructor.
    # Date       : 22/01/2024
    # Version    : 0.1
    # Author     : José María Delgado Sánchez
    # ----------------------------------------------------------------------
    def __init__(self, controller: Controller) -> None:
        super().__init__(controller)

        self._export_widget: QWidget = None
        self._input: QLineEdit = None
        self._browse_button: QPushButton = None
        self._error_label: QLabel = None

        # Export state
        self.page: QWebEnginePage = None
        self._started: float = 0.0
        self._cancelled: bool = False
        self._heartbeat: QTimer = None
        self._heartbeat_key: str = ""
        self._measuring_started: float = 0.0
        self._page_css = None

    # ======================================================================
    # Implementation of the abstract methods
    # ======================================================================

    # ----------------------------------------------------------------------
    # Method     : export
    # Description: Exports the current view to PDF format.
    # Date       : 22/01/2024
    # Version    : 0.1
    # Author     : José María Delgado Sánchez
    # ----------------------------------------------------------------------
    def export(self) -> None:
        """
        Exports the current view to PDF format.

        It uses PyQt6 QWebEnginePage.printToPdf() method to perform the export.
        It does not instantiate QWebChannel objects.

        The user is told what is happening (see ExportStrategy.report): the
        progress bar follows the loading of the page and then it shows that
        the PDF is being generated, which takes a while and gives no
        progress, and a message is added to the text panel every few seconds.

        Emits the exportFinishedSignal with the path to the exported file and
        a boolean indicating if the export was successful.
        """
        # NOTE: Page loading and pdf printing are asynchronous, so we need to
        # wait until the page is loaded to print the pdf and the variable page
        # must be a instance attribute to avoid garbage collection.
        self._cancelled = False
        self._started = time.monotonic()
        self.page = QWebEnginePage()

        self.report(_("export_dialog.progress.pdf.generating_html"), 5)

        # The HTML is generated in the application thread, which cannot paint
        # while it works: the message is shown before
        QTimer.singleShot(0, self._load_page)

    def _load_page(self) -> None:
        """
        Generates the HTML of the current view and loads it in the page.
        """
        if self._cancelled:
            return

        # Get current application state
        current_view = StateManager().get_current_view()

        # Generate html view
        html_view_path: str = self._controller.get_html_view_path(
            xslt_name=current_view, include_comments=self.include_comments
        )

        self.report(_("export_dialog.progress.pdf.loading_page"), 10)
        self.page.loadProgress.connect(self._load_progress)
        self.page.loadFinished.connect(self._print_page)
        self.page.pdfPrintingFinished.connect(self._printing_finished)
        self.page.load(QUrl.fromLocalFile(html_view_path))

    def _load_progress(self, progress: int) -> None:
        """
        The loading of the page takes the progress from 10% to 50%.
        """
        if not self._cancelled:
            self.exportProgressSignal.emit(10 + 40 * progress // 100)

    def _print_page(self, loaded: bool) -> None:
        """
        Prints the loaded page to PDF.
        """
        if self._cancelled:
            return

        file_path: str = self._input.text()

        if not loaded:
            self.report(_("export_dialog.progress.pdf.load_failed"))
            self.exportFinishedSignal.emit(file_path, False)
            return

        # Neither the measuring nor the printing gives progress: tell the
        # user that it is working
        self._heartbeat_key = "export_dialog.progress.pdf.measuring_elapsed"
        self._heartbeat = QTimer(self)
        self._heartbeat.setInterval(3000)
        self._heartbeat.timeout.connect(self._printing_heartbeat)
        self._heartbeat.start()

        self._measure_front_pages()

    def _run_script(self, script: str, callback) -> None:
        """
        Runs a script in the application world of the page (it shares the
        DOM with the view, not its JavaScript variables).
        """
        self.page.runJavaScript(
            script, QWebEngineScript.ScriptWorldId.ApplicationWorld.value, callback
        )

    def _page_layout(self) -> QPageLayout:
        return QPageLayout(
            QPageSize(QPageSize.PageSizeId.A4),
            QPageLayout.Orientation.Portrait,
            PAGE_MARGINS_MM,
            QPageLayout.Unit.Millimeter,
        )

    def _header_texts(self) -> tuple:
        """
        Project name (left of the header) and document acronym and version
        (right of the header; the document name if it has no acronym).
        """

        def value(element, name: str) -> str:
            prop = element.get_property(name) if element is not None else None
            return str(prop.value).strip() if prop is not None and prop.value else ""

        project = self._controller.get_current_project()
        document_id = StateManager().get_current_document()
        document = self._controller.get_element(document_id) if document_id else None

        label: str = value(document, PROTEUS_ACRONYM) or value(document, PROTEUS_NAME)
        version: str = value(document, "version")
        if version:
            label = f"{label} v{version}"
        return value(project, PROTEUS_NAME), label

    def _measure_front_pages(self) -> None:
        """
        Measures the pages of the cover and the table of contents, so that
        the page numbers start at the content: with the page style (it
        changes the margins and the page breaks), everything else is hidden
        and the page is printed in memory.
        """
        if self._cancelled:
            return

        self.report(_("export_dialog.progress.pdf.measuring"), self.PROGRESS_BUSY)
        self._measuring_started = time.monotonic()
        project_name, document_label = self._header_texts()
        self._page_css = lambda front_pages: page_style(project_name, document_label, front_pages)

        def front_pages_hidden(result) -> None:
            if self._cancelled:
                return
            has_front_pages, too_wide = result if isinstance(result, list) else (False, False)
            if too_wide:
                self.report(_("export_dialog.progress.pdf.too_wide"))
            if not has_front_pages:
                self.report(_("export_dialog.progress.pdf.no_front_pages"))
                self._print_to_pdf(0)
                return
            self.page.printToPdf(front_pages_printed, self._page_layout())

        def front_pages_printed(data) -> None:
            front_pages: int = count_pdf_pages(bytes(data))
            seconds: int = round(time.monotonic() - self._measuring_started)
            self._run_script(
                RESTORE_PAGE_SCRIPT, lambda result: self._front_pages_measured(front_pages, seconds)
            )

        content_width_mm: float = (
            QPageSize(QPageSize.PageSizeId.A4).size(QPageSize.Unit.Millimeter).width()
            - PAGE_MARGINS_MM.left()
            - PAGE_MARGINS_MM.right()
        )
        self._run_script(
            page_style_script(self._page_css(0)),
            lambda result: self._run_script(
                front_pages_only_script(content_width_mm), front_pages_hidden
            ),
        )

    def _front_pages_measured(self, front_pages: int, seconds: int) -> None:
        if self._cancelled:
            return
        self.report(_("export_dialog.progress.pdf.front_pages", front_pages, seconds))
        self._print_to_pdf(front_pages)

    def _print_to_pdf(self, front_pages: int) -> None:
        """
        Prints the page to the PDF file, numbering the pages from the one
        after the front pages.
        """
        if self._cancelled:
            return

        self.report(_("export_dialog.progress.pdf.printing"), self.PROGRESS_BUSY)
        self._heartbeat_key = "export_dialog.progress.pdf.printing_elapsed"
        self._run_script(
            page_style_script(self._page_css(front_pages)),
            lambda result: self.page.printToPdf(self._input.text(), self._page_layout()),
        )

    def _printing_heartbeat(self) -> None:
        """
        Tells the user that the front pages are still being measured or the
        PDF is still being generated.
        """
        seconds: int = int(time.monotonic() - self._started)
        self.report(_(self._heartbeat_key, seconds))

    def _printing_finished(self, file_path: str, success: bool) -> None:
        """
        The PDF has been written (or not): emits the finished signal.
        """
        if self._heartbeat is not None:
            self._heartbeat.stop()

        if self._cancelled:
            # Nobody is waiting for the file
            Path(file_path).unlink(missing_ok=True)
            return

        if success:
            self.report(
                _(
                    "export_dialog.progress.done",
                    Path(file_path).stat().st_size // 1024,
                    round(time.monotonic() - self._started),
                ),
                100,
            )
        else:
            self.report(_("export_dialog.progress.pdf.failed"))

        self.exportFinishedSignal.emit(file_path, success)

    def cancel(self) -> None:
        """
        Cancels the export: the PDF that is being generated, if any, is
        removed when it is written.
        """
        self._cancelled = True
        if self._heartbeat is not None:
            self._heartbeat.stop()

    # ----------------------------------------------------------------------
    # Method     : exportFormWidget
    # Description: Creates the export form widget for the export pdf strategy.
    # Date       : 22/01/2024
    # Version    : 0.1
    # Author     : José María Delgado Sánchez
    # ----------------------------------------------------------------------
    def exportFormWidget(self) -> QWidget:
        """
        Creates the export form widget for the export pdf strategy.

        The pdf export widget is a simple line edit with a browse button.
        User may browse the file system and select the path/name of the
        exported file. The widget also provides a error message label.
        """

        self._export_widget = QWidget()

        # Widget creation --------------------------------------------------
        # Line edit
        self._input = QLineEdit()
        self._input.setDisabled(True)

        # Browse button
        browse_button_icon = Icons().icon(
            ProteusIconType.App, "browse_file_icon"
        )
        self._browse_button = QPushButton()
        self._browse_button.setIcon(browse_button_icon)

        # Information label
        info_label = QLabel()
        info_label.setText(_("export_dialog.export_pdf.filename.label"))

        # Error label
        self._error_label = QLabel()
        self._error_label.setObjectName("error_label")
        self._error_label.setWordWrap(True)
        self._error_label.setHidden(True)

        # Layout setup -----------------------------------------------------
        layout = QVBoxLayout()

        input_layout = QHBoxLayout()
        input_layout.addWidget(self._input)
        input_layout.addWidget(self._browse_button)
        input_layout.setContentsMargins(0, 0, 0, 0)

        layout.addWidget(info_label)
        layout.addLayout(input_layout)
        layout.addWidget(self._error_label)
        layout.setContentsMargins(0, 0, 0, 0)

        self._export_widget.setLayout(layout)

        # Connect signals --------------------------------------------------
        self._browse_button.clicked.connect(self._select_file_path)
        self._input.textChanged.connect(self._validate_file_path)

        return self._export_widget

    # ======================================================================
    # Private methods
    # ======================================================================

    # ----------------------------------------------------------------------
    # Method     : _select_file_path
    # Description: Opens a file dialog to select the file path/name.
    # Date       : 22/01/2024
    # Version    : 0.1
    # Author     : José María Delgado Sánchez
    # ----------------------------------------------------------------------
    def _select_file_path(self):
        """
        Opens a file dialog to select the file path/name.

        The file dialog is configured to select only pdf files and
        the default file name is the acronym (or name) of the current
        document followed by FILE_NAME_SUFFIX (e.g. SRS_html.pdf). If the
        user selects a file name without extension, the extension is added
        automatically.
        """
        # Build default file name
        default_file_name: str = (
            f"{document_file_name(self._controller)}_{self.FILE_NAME_SUFFIX}.{FILE_EXTENSION_PDF}"
        )

        # Open the file dialog and set the default file name
        file_dialog: QFileDialog = QFileDialog()
        file_dialog.setFileMode(QFileDialog.FileMode.AnyFile)
        file_dialog.setDefaultSuffix(FILE_EXTENSION_PDF)
        file_dialog.setNameFilter(f"PDF files (*.{FILE_EXTENSION_PDF})")
        file_dialog.selectFile(default_file_name)
        file_dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)

        # Get the selected file path and fix the extension if needed
        if file_dialog.exec() == QFileDialog.DialogCode.Accepted:
            path: str = file_dialog.selectedFiles()[0]
            if not path.endswith(f".{FILE_EXTENSION_PDF}"):
                path += f".{FILE_EXTENSION_PDF}"

            self._input.setText(path)

    # ----------------------------------------------------------------------
    # Method     : _validate_file_path
    # Description: Validates if the selected file path and name is valid.
    # Date       : 22/01/2024
    # Version    : 0.1
    # Author     : José María Delgado Sánchez
    # ----------------------------------------------------------------------
    def _validate_file_path(self) -> None:
        """
        Validates if the selected file path and name is valid.

        If it is valid, emit the readyToExportSignal with True as
        argument. Otherwise, emit the readyToExportSignal with False
        as argument and set the error label text.
        """
        # Get file path and convert it to Path
        path_text: str = self._input.text()
        path: Path = Path(path_text)

        # Check if file name contains invalid characters
        invalid_chars: str = '<>:"/\\|?*'
        if any(char in invalid_chars for char in path.name):
            self._error_label.setText(
                _("export_dialog.export_pdf.filename.error.invalid_chars")
            )
            self._error_label.setHidden(False)
            self.readyToExportSignal.emit(False)
            return

        # Check if file name is empty
        if path.name == "" or path.name == f".{FILE_EXTENSION_PDF}":
            self._error_label.setText(
                _("export_dialog.export_pdf.filename.error.empty")
            )
            self._error_label.setHidden(False)
            self.readyToExportSignal.emit(False)
            return

        # Check if the folder exists
        if not path.parent.exists():
            self._error_label.setText(
                _("export_dialog.export_pdf.filename.error.folder_not_found")
            )
            self._error_label.setHidden(False)
            self.readyToExportSignal.emit(False)
            return

        # If everything is ok, hide the error label and emit the signal
        self._error_label.setHidden(True)
        self.readyToExportSignal.emit(True)
