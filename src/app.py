"""Qt desktop workflow for local PDF review and redaction."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import sys
import tempfile

import pymupdf as fitz
from PySide6.QtCore import (
    QDir, QEvent, QItemSelectionModel, QRectF, QSignalBlocker, QStandardPaths, Qt, Signal,
)
from PySide6.QtGui import QColor, QFont, QFontDatabase, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import delete

from engine import Session, ReviewError, VERSION, save_reviewed
from limits import limit_process_memory, pdf_operation
from storage import directory_accepts_new_files, local_path
from vault import Vault, VaultError

PRODUCT_NAME = "社工文件本機去識別化工具"
DECISIONS = {"pending": "待審", "remove": "移除／替換", "keep": "保留"}
COLORS = {"pending": "#ac5b00", "remove": "#b42328", "keep": "#206442"}
SELECTION_COLOR = "#155bc5"
REGION_LIMIT = "本頁有旋轉或裁切，候選定位與框選無法使用。請直接查看頁面。"
FILE_DIALOG_OPTIONS = (
    QFileDialog.Option.DontUseNativeDialog
    | QFileDialog.Option.DontResolveSymlinks
    | QFileDialog.Option.DontConfirmOverwrite
)
SYNTHETIC_SAMPLE_SHA256 = "8278d928e64d0e347996fe32ef92bcda65fdfd0be5ce0c4a7388cd755665d9b2"
SYNTHETIC_SAMPLE_SIZE = 219412
ZOOM_STEPS = (50, 75, 100, 125, 150, 200, 300, 400)
MAX_RASTER_SIDE = 4096
MAX_RASTER_PIXELS = 8_000_000


class PageView(QGraphicsView):
    region = Signal(list)
    zoom_changed = Signal()

    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setBackgroundBrush(QColor("#e1e9ef"))
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.scale_factor = 1.0
        self.zoom_percent = 125
        self._page = None
        self._page_key = None
        self._findings = ()
        self._selected = None
        self._rendering = False
        self.drag_start = None
        self.drag_item = None
        self.manual = False
        self.selection_rect = None

    def display(self, page, findings=(), selected=None):
        key = (id(page.parent), page.number)
        center = self.pdf_center() if key == self._page_key else None
        self._page = page
        self._page_key = key
        self._findings = tuple(findings)
        self._selected = selected
        self.redraw(center, focus_selected=True)

    def pdf_center(self):
        point = self.mapToScene(self.viewport().rect().center())
        return point.x() / self.scale_factor, point.y() / self.scale_factor

    def display_scale(self):
        if self.zoom_percent is None:
            return max(0.05, (self.viewport().width() - 8) / self._page.rect.width)
        return (96 / 72) * self.zoom_percent / 100

    def redraw(self, center=None, *, focus_selected=False):
        if self._rendering or self._page is None or self._page.parent is None:
            return False
        self._rendering = True
        try:
            self.render_page(center, focus_selected=focus_selected)
        finally:
            self._rendering = False
        self.zoom_changed.emit()
        return True

    def render_page(self, center, *, focus_selected):
        page = self._page
        self.scene().clear()
        self.drag_start = None
        self.drag_item = None
        self.selection_rect = None
        display_scale = self.display_scale()
        width, height = page.rect.width, page.rect.height
        # Keep scene coordinates in raster pixels; PDF coordinates remain independent
        # of screen density and the view transform. Leave room for pixel rounding.
        self.scale_factor = min(
            display_scale * max(1.0, self.devicePixelRatioF()),
            (MAX_RASTER_SIDE - 1) / max(width, height),
            math.sqrt((MAX_RASTER_PIXELS - 2 * MAX_RASTER_SIDE) / (width * height)),
        )
        matrix = fitz.Matrix(self.scale_factor, self.scale_factor)
        with pdf_operation():
            pixmap = page.get_pixmap(
                matrix=matrix, colorspace=fitz.csRGB, alpha=False, annots=False
            )
        image = QImage(
            pixmap.samples,
            pixmap.width,
            pixmap.height,
            pixmap.stride,
            QImage.Format.Format_RGB888,
        ).copy()
        item = self.scene().addPixmap(QPixmap.fromImage(image))
        item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self.scene().setSceneRect(0, 0, pixmap.width, pixmap.height)
        for finding in self._findings:
            pen = QPen(QColor(COLORS[finding.decision]), 1.5)
            pen.setCosmetic(True)
            for rect in finding.rects:
                x0, y0, x1, y1 = (value * self.scale_factor for value in rect)
                box = QRectF(x0, y0, x1 - x0, y1 - y0)
                self.scene().addRect(box, pen)
                if finding is self._selected:
                    if self.selection_rect is None:
                        self.selection_rect = box
                    self.highlight(box)
        self.resetTransform()
        self.scale(display_scale / self.scale_factor, display_scale / self.scale_factor)
        if center is None:
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().minimum())
            self.verticalScrollBar().setValue(self.verticalScrollBar().minimum())
        else:
            self.centerOn(center[0] * self.scale_factor, center[1] * self.scale_factor)
        if focus_selected:
            self.focus_selection()

    def set_zoom(self, percent):
        if percent is not None and percent not in ZOOM_STEPS:
            raise ValueError("不支援的頁面倍率")
        center = self.pdf_center()
        self.zoom_percent = percent
        if not self.redraw(center):
            self.zoom_changed.emit()

    def zoom_in(self):
        current = self.current_percent()
        self.set_zoom(next((step for step in ZOOM_STEPS if step > current), ZOOM_STEPS[-1]))

    def zoom_out(self):
        current = self.current_percent()
        self.set_zoom(next((step for step in reversed(ZOOM_STEPS) if step < current), ZOOM_STEPS[0]))

    def current_percent(self):
        if self.zoom_percent is not None:
            return self.zoom_percent
        return self.display_scale() * 100 * 72 / 96 if self._page is not None else 100

    def highlight(self, box):
        for color, width, layer in (("#ffffff", 6, 1), (SELECTION_COLOR, 3, 2)):
            pen = QPen(QColor(color), width)
            pen.setCosmetic(True)
            self.scene().addRect(box, pen).setZValue(layer)

    def focus_selection(self):
        if self.selection_rect is not None:
            self.centerOn(self.selection_rect.center())

    def fit_width(self):
        self.set_zoom(None)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.zoom_percent is None:
            self.redraw(self.pdf_center())

    def event(self, event):
        result = super().event(event)
        if event.type() == QEvent.Type.DevicePixelRatioChange and hasattr(self, "_page"):
            self.redraw(self.pdf_center())
        return result

    def mousePressEvent(self, event):
        if self.manual and event.button() == Qt.MouseButton.LeftButton:
            self.drag_start = self.mapToScene(event.position().toPoint())
            self.drag_item = self.scene().addRect(
                QRectF(self.drag_start, self.drag_start), QPen(QColor("#b00020"), 2)
            )
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.drag_item is not None:
            point = self.mapToScene(event.position().toPoint())
            self.drag_item.setRect(QRectF(self.drag_start, point).normalized())
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self.drag_item is None:
            super().mouseReleaseEvent(event)
            return
        point = self.mapToScene(event.position().toPoint())
        rect = QRectF(self.drag_start, point).normalized().intersected(self.sceneRect())
        self.scene().removeItem(self.drag_item)
        self.drag_start = None
        self.drag_item = None
        if rect.width() > 3 and rect.height() > 3:
            self.region.emit([
                value / self.scale_factor
                for value in (rect.left(), rect.top(), rect.right(), rect.bottom())
            ])


class ZoomControls(QWidget):
    def __init__(self, view):
        super().__init__()
        self.view = view
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.out_btn = QPushButton("−")
        self.out_btn.setAccessibleName("縮小頁面")
        self.in_btn = QPushButton("＋")
        self.in_btn.setAccessibleName("放大頁面")
        self.combo = QComboBox()
        self.combo.setAccessibleName("頁面顯示倍率")
        self.combo.addItem("符合寬度", None)
        for step in ZOOM_STEPS:
            self.combo.addItem(f"{step}%", step)
        self.fit_btn = QPushButton("符合寬度")
        for control in (self.out_btn, self.combo, self.in_btn, self.fit_btn):
            row.addWidget(control)
        row.addStretch()
        self.out_btn.clicked.connect(view.zoom_out)
        self.in_btn.clicked.connect(view.zoom_in)
        self.fit_btn.clicked.connect(view.fit_width)
        self.combo.currentIndexChanged.connect(lambda index: view.set_zoom(self.combo.itemData(index)))
        view.zoom_changed.connect(self.refresh)
        self.refresh()

    def refresh(self):
        with QSignalBlocker(self.combo):
            self.combo.setCurrentIndex(self.combo.findData(self.view.zoom_percent))
        self.out_btn.setEnabled(self.view.current_percent() > ZOOM_STEPS[0])
        self.in_btn.setEnabled(self.view.current_percent() < ZOOM_STEPS[-1])


class FinalPreview(QDialog):
    def __init__(self, source, result, parent, *, image_mode=False):
        super().__init__(parent)
        self.setWindowTitle("確認圖片型 PDF 前後內容" if image_mode else "確認處理前後內容")
        self.resize(1220, 800)
        self.source = source
        self.output_doc = result
        self.checked = set()
        self.page = 0

        layout = QVBoxLayout(self)
        heading = QLabel(
            "請逐頁放大比對，確認要移除的內容已完整遮蔽，其他內容仍可閱讀。"
            "未遮蔽的文字、照片仍會留在圖片中。輸出文字無法選取或搜尋，程式不執行 OCR。"
            if image_mode else
            "重新檢查已通過。請核對左側原始頁面與右側輸出頁面，逐頁確認後才能另存。"
        )
        heading.setWordWrap(True)
        layout.addWidget(heading)
        split = QSplitter()
        self.left = PageView()
        self.right = PageView()
        self.left_zoom = ZoomControls(self.left)
        self.right_zoom = ZoomControls(self.right)
        output_title = "圖片型 PDF 頁面" if image_mode else "輸出頁面"
        for title, view, zoom in (
            ("原始頁面", self.left, self.left_zoom), (output_title, self.right, self.right_zoom)
        ):
            panel = QWidget()
            pane = QVBoxLayout(panel)
            pane.addWidget(QLabel(title))
            pane.addWidget(zoom)
            pane.addWidget(view)
            split.addWidget(panel)
            split.setStretchFactor(split.count() - 1, 1)
        layout.addWidget(split)

        row = QHBoxLayout()
        self.prev = QPushButton("上一頁")
        self.next = QPushButton("下一頁")
        self.label = QLabel()
        self.check = QCheckBox("本頁輸出已確認")
        self.save = QPushButton("⑤ 另存圖片型 PDF" if image_mode else "⑤ 另存新檔")
        self.save.setEnabled(False)
        for control in (self.prev, self.label, self.next, self.check, self.save):
            row.addWidget(control)
        layout.addLayout(row)
        self.prev.clicked.connect(lambda: self.go(-1))
        self.next.clicked.connect(lambda: self.go(1))
        self.check.toggled.connect(self.toggle)
        self.save.clicked.connect(self.accept)
        self.refresh()

    def go(self, offset):
        self.page = min(max(0, self.page + offset), len(self.output_doc) - 1)
        self.refresh()

    def toggle(self, checked):
        if checked:
            self.checked.add(self.page)
        else:
            self.checked.discard(self.page)
        self.save.setEnabled(len(self.checked) == len(self.output_doc))

    def accept(self):
        if len(self.checked) == len(self.output_doc):
            super().accept()

    def refresh(self):
        self.left.display(self.source[self.page])
        self.right.display(self.output_doc[self.page])
        self.label.setText(f"{self.page + 1} / {len(self.output_doc)}")
        self.prev.setEnabled(self.page > 0)
        self.next.setEnabled(self.page + 1 < len(self.output_doc))
        with QSignalBlocker(self.check):
            self.check.setChecked(self.page in self.checked)


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.session = None
        self.page = 0
        self.vault = None
        self.vault_folders = set()
        self.setWindowTitle(f"{PRODUCT_NAME} {VERSION}")
        self.resize(1230, 820)

        help_menu = self.menuBar().addMenu("說明")
        help_menu.addAction("關於與授權").triggered.connect(self.show_about)
        help_menu.addAction("關於 Qt").triggered.connect(lambda: QMessageBox.aboutQt(self))

        center = QWidget()
        self.setCentralWidget(center)
        layout = QVBoxLayout(center)
        title = QLabel(PRODUCT_NAME)
        title.setObjectName("productTitle")
        layout.addWidget(title)
        note = QLabel(
            "請先用虛構資料試用。本工具輔助遮蔽及代碼化，無法保證匿名或符合法規。"
            "提供文件給第三方前，仍須經社工及機構審核。"
        )
        note.setWordWrap(True)
        layout.addWidget(note)

        toolbar = QHBoxLayout()
        self.open_btn = QPushButton("① 匯入 PDF")
        self.vault_btn = QPushButton("開啟／建立加密代碼庫")
        self.lock_btn = QPushButton("鎖定代碼庫")
        toolbar.addWidget(self.open_btn)
        toolbar.addStretch()
        toolbar.addWidget(self.vault_btn)
        toolbar.addWidget(self.lock_btn)
        layout.addLayout(toolbar)
        self.status = QLabel("請匯入隨附的虛構範例 PDF，匯入後會自動執行規則掃描。")
        self.status.setWordWrap(True)
        self.blockers_btn = QPushButton("查看匯出限制")
        self.blockers_btn.clicked.connect(self.show_blockers)
        status_row = QHBoxLayout()
        status_row.addWidget(self.status, 1)
        status_row.addWidget(self.blockers_btn)
        layout.addLayout(status_row)

        split = QSplitter()
        split.addWidget(self.create_page_panel())
        split.addWidget(self.create_candidate_panel())
        split.setSizes([580, 640])
        layout.addWidget(split, 1)

        self.export_btn = QPushButton("④ 產生預覽與重新檢查")
        self.image_export_btn = QPushButton("④ 產生圖片型 PDF 預覽與重新檢查")
        layout.addWidget(self.export_btn)
        layout.addWidget(self.image_export_btn)
        self.open_btn.clicked.connect(self.open_file)
        self.vault_btn.clicked.connect(self.open_vault)
        self.lock_btn.clicked.connect(self.lock_vault)
        self.export_btn.clicked.connect(self.export)
        self.image_export_btn.clicked.connect(lambda: self.export(image_mode=True))
        self.refresh_controls()

        self.setStyleSheet(
            "QMainWindow { background: #f4f7fa; }"
            "QLabel#productTitle { font-size: 24px; font-weight: 700; color: #183d53; }"
            "QPushButton { padding: 6px; }"
            "QLineEdit { padding: 5px; }"
            "QCheckBox { padding: 4px; }"
        )

    def create_page_panel(self):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        nav = QHBoxLayout()
        self.prev = QPushButton("上一頁")
        self.next = QPushButton("下一頁")
        self.page_label = QLabel("0 / 0")
        for control in (self.prev, self.page_label, self.next):
            nav.addWidget(control)
        layout.addLayout(nav)

        self.view = PageView()
        self.zoom_controls = ZoomControls(self.view)
        layout.addWidget(self.zoom_controls)
        layout.addWidget(self.view, 1)
        self.manual = QCheckBox("框選區域")
        self.page_check = QCheckBox("本頁全文已複核")
        controls = QHBoxLayout()
        controls.addWidget(self.manual)
        controls.addWidget(self.page_check)
        controls.addStretch()
        layout.addLayout(controls)
        self.page_note = QLabel(REGION_LIMIT)
        self.page_note.setWordWrap(True)
        self.page_note.hide()
        layout.addWidget(self.page_note)

        self.prev.clicked.connect(lambda: self.go(-1))
        self.next.clicked.connect(lambda: self.go(1))
        self.manual.toggled.connect(self.set_manual)
        self.page_check.toggled.connect(self.review_page)
        self.view.region.connect(self.add_region)
        return panel

    def create_candidate_panel(self):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.addWidget(QLabel("② 規則掃描與候選清單"))
        self.candidate_legend = QLabel()
        self.candidate_legend.setWordWrap(True)
        layout.addWidget(self.candidate_legend)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["頁", "類型", "判讀", "原文／區域", "狀態"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        for column, width in ((0, 36), (1, 108), (2, 95), (4, 88)):
            self.table.setColumnWidth(column, width)
        layout.addWidget(self.table, 1)

        selection = QHBoxLayout()
        self.selection_status = QLabel("尚未選取候選。")
        self.selection_status.setAccessibleName("候選選取數量")
        self.selection_status.setWordWrap(True)
        self.select_all_btn = QPushButton("全選候選")
        self.clear_selection_btn = QPushButton("取消選取")
        selection.addWidget(self.selection_status, 1)
        selection.addWidget(self.select_all_btn)
        selection.addWidget(self.clear_selection_btn)
        layout.addLayout(selection)
        selection_hint = QLabel("按住 Ctrl 點選多筆；Shift 可選連續範圍。下方動作會套用全部選取項目。")
        selection_hint.setWordWrap(True)
        layout.addWidget(selection_hint)

        layout.addWidget(QLabel("③ 人工補充與審核"))
        reminder = QLabel(
            "請補查姓名、別名、學校、機構與地點。關係、特定事件及罕見資訊組合仍須人工檢查。"
            "圖片沒有文字辨識，請查看圖片內文字與人物。"
        )
        reminder.setWordWrap(True)
        layout.addWidget(reminder)

        search = QHBoxLayout()
        self.term = QLineEdit()
        self.term.setAccessibleName("搜尋詞")
        self.term.setPlaceholderText("輸入姓名、校名或其他原文")
        self.term.setMaxLength(500)
        self.add_btn = QPushButton("搜尋全文並加入候選")
        search.addWidget(self.term)
        search.addWidget(self.add_btn)
        layout.addLayout(search)
        self.search_status = QLabel()
        self.search_status.setWordWrap(True)
        self.search_status.hide()
        layout.addWidget(self.search_status)

        self.original = QPlainTextEdit()
        self.original.setAccessibleName("選取候選的原文與來源")
        self.original.setReadOnly(True)
        self.original.setMaximumHeight(82)
        self.original.setPlaceholderText("選取候選以檢視原文與來源")
        layout.addWidget(self.original)
        self.replacement = QLineEdit()
        self.replacement.setAccessibleName("替換文字")
        self.replacement.setPlaceholderText("替換文字，例如 P001。留空即移除。")
        self.replacement.setMaxLength(60)
        layout.addWidget(self.replacement)
        self.reason = QLineEdit()
        self.reason.setAccessibleName("保留理由")
        self.reason.setPlaceholderText("保留理由僅供本次審核，報告不會收錄")
        self.reason.setMaxLength(300)
        layout.addWidget(self.reason)

        actions = QHBoxLayout()
        self.accept_btn = QPushButton("接受移除／替換")
        self.keep_btn = QPushButton("保留並註記")
        self.reset_btn = QPushButton("改回待審")
        self.code_btn = QPushButton("取得人物代碼")
        for control in (self.accept_btn, self.keep_btn, self.reset_btn, self.code_btn):
            actions.addWidget(control)
        layout.addLayout(actions)

        self.table.itemSelectionChanged.connect(self.select)
        self.table.itemClicked.connect(lambda _: self.view.focus_selection())
        self.select_all_btn.clicked.connect(self.select_all_candidates)
        self.clear_selection_btn.clicked.connect(self.clear_selected_candidates)
        self.accept_btn.clicked.connect(lambda: self.decide("remove"))
        self.keep_btn.clicked.connect(lambda: self.decide("keep"))
        self.reset_btn.clicked.connect(lambda: self.decide("pending"))
        self.code_btn.clicked.connect(self.get_code)
        self.add_btn.clicked.connect(self.add_term)
        self.term.returnPressed.connect(self.add_term)
        return panel

    def show_about(self):
        QMessageBox.about(
            self,
            "關於與授權",
            f"{PRODUCT_NAME} {VERSION}\n\n"
            "本程式依 GNU Affero General Public License 第 3 版（AGPLv3）授權，"
            "在法律允許範圍內不提供擔保。"
            "授權全文、對應原始碼與建置資訊請見發行版的 "
            "LICENSE、THIRD_PARTY_NOTICES.md 與 README.md。",
        )

    def error(self, message):
        QMessageBox.warning(self, "需要處理", message)

    def show_blockers(self):
        if not self.session or not self.session.blockers:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("PDF 匯出限制")
        dialog.resize(540, 280)
        layout = QVBoxLayout(dialog)
        lines = ["一般 PDF", *self.session.blockers]
        if self.session.image_blockers:
            lines.extend(("", "圖片型 PDF", *self.session.image_blockers))
        else:
            lines.extend(("", "可選擇圖片型 PDF。輸出文字無法選取或搜尋。"))
        details = QPlainTextEdit("\n".join(lines))
        details.setAccessibleName("PDF 匯出限制")
        details.setReadOnly(True)
        layout.addWidget(details)
        close = QPushButton("關閉")
        close.clicked.connect(dialog.accept)
        layout.addWidget(close, alignment=Qt.AlignmentFlag.AlignRight)
        try:
            dialog.exec()
        finally:
            delete(dialog)

    def guarded(self, action):
        try:
            return action()
        except (ReviewError, VaultError) as error:
            self.error(str(error))
        except Exception:
            self.error("操作未完成（E-APP）。請檢查檔案權限、格式及可用空間。")

    def open_file(self):
        if self.session and QMessageBox.question(
            self, "切換文件", "切換會清除未輸出的審核結果。確定切換？"
        ) != QMessageBox.StandardButton.Yes:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "匯入本機 PDF", "", "PDF 文件 (*.pdf)", options=FILE_DIALOG_OPTIONS
        )
        if path:
            self.guarded(lambda: self.load(path))

    def load(self, path):
        with pdf_operation():
            session = Session(path)
        if self.session:
            self.session.close()
        self.session = session
        self.page = 0
        with QSignalBlocker(self.table):
            self.table.clearSelection()
            self.table.setCurrentCell(-1, -1)
        self.clear_editor()
        self.term.clear()
        self.search_status.hide()
        self.manual.setChecked(False)
        self.refresh_table()
        self.render()

    def clear_editor(self):
        self.original.clear()
        self.replacement.clear()
        self.reason.clear()

    def selected_rows(self):
        return sorted(index.row() for index in self.table.selectionModel().selectedRows())

    def selected_row(self):
        rows = self.selected_rows()
        current = self.table.currentRow()
        return current if current in rows else rows[0] if rows else -1

    def set_selected_rows(self, rows, current=None):
        rows = sorted(set(row for row in rows if 0 <= row < self.table.rowCount()))
        flags = QItemSelectionModel.SelectionFlag
        with QSignalBlocker(self.table):
            self.table.clearSelection()
            self.table.setCurrentCell(-1, -1)
            selection = self.table.selectionModel()
            for row in rows:
                selection.select(self.table.model().index(row, 0), flags.Select | flags.Rows)
            if rows:
                self.table.setCurrentCell(current if current in rows else rows[0], 0, flags.NoUpdate)

    def select_all_candidates(self):
        self.set_selected_rows(range(self.table.rowCount()), self.table.currentRow())
        self.table.setFocus()
        self.select()

    def clear_selected_candidates(self):
        self.set_selected_rows(())
        self.select()

    def page_supports_regions(self):
        if self.session is None:
            return False
        page = self.session.doc[self.page]
        return page.rotation == 0 and page.cropbox == page.mediabox

    def image_export_available(self):
        return bool(self.session and self.session.blockers and not self.session.image_blockers)

    def decision_label(self, state):
        if state == "remove" and self.image_export_available():
            return "移除"
        return DECISIONS[state]

    def refresh_controls(self):
        has_session = self.session is not None
        blocked = has_session and bool(self.session.blockers)
        can_export = has_session and not blocked
        image_available = self.image_export_available()
        rows = self.selected_rows()
        row = self.selected_row()
        selected = has_session and bool(rows)
        can_frame = self.page_supports_regions()
        if not can_frame:
            self.manual.setChecked(False)
        self.manual.setEnabled(can_frame)
        self.page_note.setVisible(has_session and not can_frame)
        for control in (self.page_check, self.term, self.add_btn):
            control.setEnabled(has_session)
        self.page_check.setText("本頁可見內容已複核" if blocked else "本頁全文已複核")
        for control in (self.reason, self.accept_btn, self.keep_btn, self.reset_btn):
            control.setEnabled(selected)
        self.replacement.setEnabled(selected and not image_available)
        removal_label = self.decision_label("remove")
        self.accept_btn.setText(f"接受{removal_label}")
        self.candidate_legend.setText(
            f"藍框：目前選取　橘色：待審　紅色：{removal_label}　綠色：保留。日期與敏感詞僅供複核。"
        )
        self.select_all_btn.setEnabled(has_session and bool(self.session.findings))
        self.clear_selection_btn.setEnabled(selected)
        if selected:
            pages = {self.session.findings[index].page for index in rows}
            self.selection_status.setText(f"已選取 {len(rows)} 筆，跨 {len(pages)} 頁。")
        else:
            self.selection_status.setText("尚未選取候選。")
        multiple = len(rows) > 1
        self.replacement.setPlaceholderText(
            "圖片型 PDF 僅支援移除範圍。"
            if image_available else
            "共用替換文字，套用所有選取項目；留空即移除。"
            if multiple else "替換文字，例如 P001。留空即移除。"
        )
        self.reason.setPlaceholderText(
            "共用保留理由，套用所有選取項目；報告不會收錄。"
            if multiple else "保留理由僅供本次審核，報告不會收錄"
        )
        self.accept_btn.setToolTip(
            "遮蔽全部選取項目對應的範圍。"
            if image_available else "替換文字會共用於全部選取項目；留空會移除選取範圍。"
        )
        self.keep_btn.setToolTip("全部選取項目會使用同一個保留理由。")
        self.lock_btn.setEnabled(self.vault is not None)
        self.code_btn.setEnabled(
            can_export and len(rows) == 1 and self.vault is not None
            and self.session.findings[row].kind not in {"圖片待審", "手動框選"}
        )
        self.prev.setEnabled(has_session and self.page > 0)
        self.next.setEnabled(has_session and self.page + 1 < len(self.session.doc))
        self.blockers_btn.setVisible(blocked)
        self.export_btn.setVisible(not image_available)
        self.export_btn.setEnabled(False)
        self.image_export_btn.setVisible(image_available)
        self.image_export_btn.setEnabled(False)
        if not has_session:
            return
        session = self.session
        n_pages = len(session.doc)
        pending = sum(finding.decision == "pending" for finding in session.findings)
        reviewed = len(session.page_reviewed)
        all_reviewed = pending == 0 and reviewed == n_pages
        self.export_btn.setEnabled(can_export and all_reviewed)
        self.image_export_btn.setEnabled(image_available and all_reviewed)
        review_label = "可見內容已複核" if blocked else "全文已複核"
        summary = (
            f"共 {n_pages} 頁、{len(session.findings)} 項候選，尚有 {pending} 項待審。"
            f"{review_label} {reviewed} / {n_pages} 頁。"
        )
        if image_available:
            summary = (
                "無法匯出一般 PDF，可另存圖片型 PDF。請逐頁查看可見內容並框選要移除的區域。"
                "輸出文字無法選取或搜尋，也不提供 OCR 或代碼替換。\n"
                f"{session.blockers[0]}\n{summary}"
            )
        elif blocked:
            summary = (
                "此 PDF 可複核／不能匯出。複核決定僅保留於本次開啟。\n"
                f"{session.image_blockers[0]}\n{summary}"
            )
        self.status.setText(summary)

    def refresh_table(self):
        rows = self.selected_rows()
        current = self.selected_row()
        with QSignalBlocker(self.table):
            self.table.setRowCount(len(self.session.findings))
            image_numbers = {}
            for row, finding in enumerate(self.session.findings):
                description = finding.text
                if finding.kind == "圖片待審":
                    number = image_numbers.get(finding.page, 0) + 1
                    image_numbers[finding.page] = number
                    description = f"第 {finding.page + 1} 頁｜圖片 {number}"
                fields = (
                    str(finding.page + 1),
                    finding.kind,
                    finding.confidence,
                    description,
                    self.decision_label(finding.decision),
                )
                for column, field in enumerate(fields):
                    item = QTableWidgetItem(field)
                    if column == 4:
                        item.setForeground(QColor(COLORS[finding.decision]))
                    self.table.setItem(row, column, item)
        self.set_selected_rows(rows, current)
        self.refresh_controls()

    def render(self):
        if not self.session:
            return
        page = self.session.doc[self.page]
        if self.page_supports_regions():
            row = self.selected_row()
            selected = self.session.findings[row] if row >= 0 else None
            findings = (finding for finding in self.session.findings if finding.page == self.page)
            self.view.display(page, findings, selected)
        else:
            self.view.display(page)
        self.page_label.setText(f"{self.page + 1} / {len(self.session.doc)}")
        with QSignalBlocker(self.page_check):
            self.page_check.setChecked(self.page in self.session.page_reviewed)
        self.refresh_controls()

    def set_manual(self, enabled):
        enabled = enabled and self.page_supports_regions()
        self.view.manual = enabled
        self.view.viewport().setCursor(
            Qt.CursorShape.CrossCursor if enabled else Qt.CursorShape.ArrowCursor
        )

    def go(self, offset):
        if self.session:
            self.page = min(max(0, self.page + offset), len(self.session.doc) - 1)
            with QSignalBlocker(self.table):
                self.table.clearSelection()
                self.table.setCurrentCell(-1, -1)
            self.clear_editor()
            self.guarded(self.render)

    def review_page(self, checked):
        if not self.session:
            return
        if checked:
            self.session.page_reviewed.add(self.page)
        else:
            self.session.page_reviewed.discard(self.page)
        self.refresh_controls()

    def select(self):
        rows = self.selected_rows()
        row = self.selected_row()
        if not self.session or row < 0:
            self.clear_editor()
            self.guarded(self.render)
            return
        finding = self.session.findings[row]
        self.page = finding.page
        details = [self.table.item(row, 3).text(), f"來源：{finding.source}"]
        if len(rows) > 1:
            details.insert(0, f"已選取 {len(rows)} 筆；目前檢視第 {finding.page + 1} 頁的這筆候選。")
        if finding.kind == "圖片待審":
            details.append("圖片未使用 OCR，請直接檢查文字、人物與其他識別線索。")
        if not self.page_supports_regions():
            details.append(REGION_LIMIT)
        elif finding.kind == "圖片待審":
            action = self.decision_label("remove")
            details.append(f"{action}會處理整個圖片框內的內容。如需處理局部，請在該處框選。")
        self.original.setPlainText("\n".join(details))
        replacements = {self.session.findings[index].replacement for index in rows}
        reasons = {self.session.findings[index].reason for index in rows}
        self.replacement.setText(next(iter(replacements)) if len(replacements) == 1 else "")
        self.reason.setText(next(iter(reasons)) if len(reasons) == 1 else "")
        self.guarded(self.render)

    def decide(self, state):
        rows = self.selected_rows()
        if not self.session or not rows:
            return

        def action():
            try:
                replacement = "" if self.image_export_available() else self.replacement.text()
                count = self.session.decide_many(
                    rows, state, replacement, self.reason.text()
                )
            except ReviewError as error:
                if len(rows) > 1:
                    raise ReviewError(f"所選 {len(rows)} 筆均未變更。\n{error}") from error
                raise
            self.refresh_table()
            self.select()
            self.search_status.setText(
                f"已將 {count} 筆設為「{self.decision_label(state)}」。請重新確認相關頁面。"
            )
            self.search_status.show()

        self.guarded(action)

    def add_term(self):
        if not self.session:
            return

        def action():
            previous_count = len(self.session.findings)
            added = self.session.add_term(self.term.text())
            if added:
                for finding in self.session.findings[previous_count:]:
                    self.session.page_reviewed.discard(finding.page)
                self.refresh_table()
                self.table.setCurrentCell(previous_count, 0)
                self.term.clear()
            self.search_status.setText(
                f"已加入 {added} 個位置，可多筆選取後套用決定。"
                if added else "沒有找到新位置。可確認搜尋詞，或前往可框選的頁面標記。"
            )
            self.search_status.show()

        self.guarded(action)

    def add_region(self, rect):
        if not self.page_supports_regions():
            return

        def action():
            with pdf_operation():
                self.session.add_region(self.page, rect)
            self.session.page_reviewed.discard(self.page)
            self.refresh_table()
            self.table.setCurrentCell(len(self.session.findings) - 1, 0)

        self.guarded(action)

    def open_vault(self):
        buttons = QMessageBox.StandardButton
        choice = QMessageBox.question(
            self,
            "加密人物代碼庫",
            "開啟既有代碼庫？選「否」可建立新庫。"
            "請使用本機、未同步且與輸出文件分開的資料夾。",
            buttons.Yes | buttons.No | buttons.Cancel,
        )
        if choice == buttons.Cancel:
            return
        creating = choice == buttons.No
        if creating:
            path, _ = QFileDialog.getSaveFileName(
                self, "建立代碼庫", "人物代碼庫.vault", "加密代碼庫 (*.vault)",
                options=FILE_DIALOG_OPTIONS,
            )
            if path and not path.lower().endswith(".vault"):
                path += ".vault"
        else:
            path, _ = QFileDialog.getOpenFileName(
                self, "開啟代碼庫", "", "加密代碼庫 (*.vault)", options=FILE_DIALOG_OPTIONS
            )
        if not path:
            return

        password, confirmed = QInputDialog.getText(
            self, "代碼庫密碼", "至少 12 字元。密碼遺失無法復原。", QLineEdit.EchoMode.Password
        )
        if not confirmed:
            return
        if creating:
            repeated, confirmed = QInputDialog.getText(
                self, "確認密碼", "再輸入一次密碼", QLineEdit.EchoMode.Password
            )
            if not confirmed:
                return
            if repeated != password:
                self.error("密碼不一致。")
                return
        try:
            opener = Vault.create if creating else Vault.open_existing
            vault = opener(path, password)
        except VaultError as error:
            self.error(str(error))
            return
        except (OSError, ValueError):
            self.error("無法解鎖或建立代碼庫（E-VAULT）。請確認密碼、檔案及寫入權限。")
            return
        except Exception:
            self.error("無法解鎖或建立代碼庫（E-VAULT）。")
            return
        self.vault = vault
        self.vault_folders.add(vault.path.parent)
        self.vault_btn.setText("加密代碼庫已解鎖")
        self.refresh_controls()

    def lock_vault(self):
        self.vault = None
        self.vault_btn.setText("開啟／建立加密代碼庫")
        self.refresh_controls()

    def get_code(self):
        if len(self.selected_rows()) != 1:
            return
        row = self.selected_row()
        if not self.vault or not self.session or self.session.blockers or row < 0:
            return
        finding = self.session.findings[row]
        if finding.kind in {"圖片待審", "手動框選"}:
            self.error("請先搜尋或新增姓名的文字候選。")
            return
        if QMessageBox.question(
            self,
            "確認人物姓名",
            "此候選是人物姓名嗎？代碼庫以文字為索引，同名者請由人工區分。"
            "別名可人工填入已核對的同一代碼。",
        ) == QMessageBox.StandardButton.Yes:
            self.guarded(lambda: self.replacement.setText(self.vault.code(finding.text)))

    def _export_suggestion(self, *, image_mode=False):
        filename = "去識別化文件_圖片型_001.pdf" if image_mode else "去識別化文件_001.pdf"
        locations = QStandardPaths.StandardLocation
        for location in (locations.DocumentsLocation, locations.DesktopLocation, locations.HomeLocation):
            candidate = Path(QStandardPaths.writableLocation(location))
            if not candidate.is_absolute():
                continue
            try:
                folder = local_path(candidate)
                if folder in self.vault_folders or not folder.is_dir():
                    continue
                if directory_accepts_new_files(folder):
                    return str(folder / filename)
            except (OSError, ValueError):
                continue

        # Keep manual folder selection available when no user folder is suitable.
        root = Path(QDir.rootPath())
        if root.is_absolute():
            try:
                root = local_path(root)
                if root.is_dir():
                    return str(root / filename)
            except (OSError, ValueError):
                pass
        raise ReviewError("找不到可瀏覽的本機磁碟。請確認本機磁碟可用後再試一次。")

    def export(self, *, image_mode=False):
        if not self.session:
            return

        def action():
            if image_mode and not self.image_export_available():
                raise ReviewError("此文件未提供圖片型 PDF 匯出。")
            with pdf_operation():
                data, report = self.session.build(image_mode=image_mode)
                result = fitz.open(stream=data, filetype="pdf")
            with result:
                preview = FinalPreview(self.session.doc, result, self, image_mode=image_mode)
                try:
                    accepted = preview.exec() == QDialog.DialogCode.Accepted
                finally:
                    delete(preview)
            if not accepted:
                return
            path, _ = QFileDialog.getSaveFileName(
                self, "另存圖片型 PDF" if image_mode else "另存本機新檔",
                self._export_suggestion(image_mode=image_mode), "PDF 文件 (*.pdf)",
                options=FILE_DIALOG_OPTIONS,
            )
            if not path:
                return
            if not path.lower().endswith(".pdf"):
                path += ".pdf"
            try:
                path = local_path(path)
            except ValueError:
                raise ReviewError("請選擇本機可用的輸出位置。") from None
            if path.parent in self.vault_folders:
                raise ReviewError("請選擇與加密代碼庫不同的輸出資料夾。")
            with pdf_operation():
                self.session.ready(image_mode=image_mode)
            report["final_pages_reviewed"] = True
            save_reviewed(data, report, path, self.session.path)
            output_name = "圖片型 PDF" if image_mode else "新 PDF"
            QMessageBox.information(
                self, "已另存",
                f"已另存{output_name}與不含原文的 JSON 檢核報告。"
                "提供給第三方前，仍須由社工及機構審核。",
            )

        self.guarded(action)

    def closeEvent(self, event):
        if self.session is not None:
            self.session.close()
            self.session = None
        self.vault = None
        event.accept()


def _self_test_image_export(output):
    with tempfile.TemporaryDirectory(dir=output) as folder:
        path = Path(folder) / "synthetic-image.pdf"
        area = fitz.Rect(20, 70, 120, 120)
        size = fitz.IRect(0, 0, 8, 8)
        image = fitz.Pixmap(fitz.csRGB, size, False)
        image.clear_with(0)
        mask = fitz.Pixmap(fitz.csGRAY, size, False)
        mask.clear_with(128)
        with fitz.open() as source:
            page = source.new_page(width=240, height=160)
            page.insert_text((20, 24), "Synthetic portable image test")
            page.insert_text((20, 46), "Synthetic invisible text", render_mode=3)
            page.insert_image(area, stream=image.tobytes("png"), mask=mask.tobytes("png"))
            source.save(path)

        with pdf_operation():
            session = Session(path)
            try:
                if not session.blockers or session.image_blockers or len(session.findings) != 1:
                    raise RuntimeError
                session.decide(0, "remove")
                session.page_reviewed.add(0)
                data, _ = session.build(image_mode=True)
                with fitz.open(stream=data, filetype="pdf") as result:
                    page = result[0]
                    if page.get_text() or len(page.get_images()) != 1:
                        raise RuntimeError
                    if page.get_pixmap().pixel(70, 95) != (255, 255, 255):
                        raise RuntimeError
            finally:
                session.close()


def self_test(app, window, sample_path, output_path):
    """Exercise the real window with the release's synthetic sample."""
    output = local_path(output_path)
    output.mkdir(parents=True, exist_ok=True)
    report = {
        "status": "failed", "version": VERSION,
        "scope": "synthetic PDF import, batch desktop review controls, and image export",
    }
    if any(output.iterdir()):
        return 1
    try:
        sample = local_path(sample_path)
        with sample.open("rb") as file:
            sample_bytes = file.read(SYNTHETIC_SAMPLE_SIZE + 1)
        if hashlib.sha256(sample_bytes).hexdigest() != SYNTHETIC_SAMPLE_SHA256:
            raise RuntimeError
        window.load(sample)
        app.processEvents()
        pages = len(window.session.doc)
        findings = len(window.session.findings)
        if (
            window.session.original_hash != SYNTHETIC_SAMPLE_SHA256
            or window.session.blockers
            or pages < 2
            or findings == 0
            or window.table.rowCount() != findings
        ):
            raise RuntimeError
        window.select_all_btn.click()
        if len(window.selected_rows()) != findings:
            raise RuntimeError
        window.reason.setText("合成自測：批次保留確認")
        window.keep_btn.click()
        if any(finding.decision != "keep" for finding in window.session.findings):
            raise RuntimeError
        window.reset_btn.click()
        if any(finding.decision != "pending" for finding in window.session.findings):
            raise RuntimeError
        window.clear_selection_btn.click()
        if window.selected_rows():
            raise RuntimeError
        window.next.click()
        window.page_check.click()
        if window.page != 1 or 1 not in window.session.page_reviewed or window.export_btn.isEnabled():
            raise RuntimeError
        if not window.grab().save(str(output / "packaged_ui.png")):
            raise RuntimeError
        _self_test_image_export(output)
        report.update(
            status="passed", pages=pages, findings=findings,
            batch_review_controls=True, image_export=True,
        )
    except Exception:
        report["error_code"] = "E-SELF-TEST"
    (output / "result.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return 0 if report["status"] == "passed" else 1


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--self-test", nargs=2, metavar=("SYNTHETIC_PDF", "OUTPUT_DIR"))
    args = parser.parse_args(argv)
    app = QApplication([sys.argv[0]])
    app.setApplicationName(PRODUCT_NAME)
    app.setOrganizationName("LocalOnly")
    try:
        limit_process_memory()
    except (OSError, RuntimeError, ValueError):
        if not args.self_test:
            QMessageBox.critical(None, "無法啟動", "無法設定文件處理的記憶體上限（E-START）。")
        app.shutdown()
        return 1
    if "Microsoft JhengHei UI" in QFontDatabase.families():
        app.setFont(QFont("Microsoft JhengHei UI", 10))
    window = Window()
    window.show()
    try:
        if args.self_test:
            return self_test(app, window, *args.self_test)
        return app.exec()
    finally:
        try:
            window.close()
            delete(window)
        finally:
            app.shutdown()


if __name__ == "__main__":
    sys.exit(main())
