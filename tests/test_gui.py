"""Exercise the desktop review controls with locally generated, fictional PDFs."""

from contextlib import chdir
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf as fitz
from PySide6.QtCore import QDir, QEvent, QItemSelectionModel, QPointF, QStandardPaths, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication, QDialog, QFileDialog, QGraphicsPixmapItem, QGraphicsRectItem,
    QMessageBox, QPlainTextEdit, QVBoxLayout, QWidget,
)
from shiboken6 import delete

from app import FinalPreview, PageView, Window, ZoomControls
from engine import ReviewError

PHONE = "0900-000-001"
FICTIONAL_NAME = "演練虛名"


class DesktopReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["gui-tests"])

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.source = self.folder / "synthetic.pdf"
        with fitz.open() as document:
            first = document.new_page()
            first.insert_text((80, 80), f"Training text. Synthetic contact: {PHONE}.")
            for y in (110, 160):
                first.insert_text((80, y), FICTIONAL_NAME, fontname="china-t")
            second = document.new_page()
            second.insert_text((80, 80), "This is a fictional document used to test visual review.")
            second.insert_text((80, 110), FICTIONAL_NAME, fontname="china-t")
            document.save(self.source)

        self.window = Window()
        self.window.error = Mock(name="safe_error")
        self.window.show()
        self.window.load(self.source)
        self.app.processEvents()

    def tearDown(self):
        self.window.close()
        delete(self.window)
        self.app.processEvents()

    def add_fictional_name_candidates(self):
        self.window.term.setText(FICTIONAL_NAME)
        self.window.add_btn.click()
        self.app.processEvents()
        rows = [
            row for row, finding in enumerate(self.window.session.findings)
            if finding.text == FICTIONAL_NAME
        ]
        self.assertEqual([self.window.session.findings[row].page for row in rows], [0, 0, 1])
        return rows

    def select_candidate_rows(self, rows):
        selection = self.window.table.selectionModel()
        selection.clearSelection()
        for row in rows:
            index = self.window.table.model().index(row, 0)
            selection.select(
                index,
                QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows,
            )
        if rows:
            selection.setCurrentIndex(
                self.window.table.model().index(rows[-1], 0),
                QItemSelectionModel.SelectionFlag.NoUpdate,
            )
        self.app.processEvents()

    def click_candidate_row(self, row, modifiers=Qt.KeyboardModifier.NoModifier):
        table = self.window.table
        item = table.item(row, 3)
        table.scrollToItem(item)
        self.app.processEvents()
        QTest.mouseClick(
            table.viewport(), Qt.MouseButton.LeftButton, modifiers,
            pos=table.visualItemRect(item).center(),
        )
        self.app.processEvents()

    def decisions_snapshot(self):
        return [
            (finding.decision, finding.replacement, finding.reason)
            for finding in self.window.session.findings
        ]

    def test_ctrl_and_shift_row_selection_and_select_all_clear_controls(self):
        rows = self.add_fictional_name_candidates()
        self.window.session.page_reviewed.update({0, 1})
        self.click_candidate_row(rows[0])
        self.click_candidate_row(rows[-1], Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(self.window.selected_rows(), [rows[0], rows[-1]])
        self.assertEqual(self.window.selected_row(), rows[-1])
        self.assertEqual(self.window.page, 1)
        self.assertIn("2 筆", self.window.selection_status.text())

        # Ctrl-clicking the current row off must not leave that unselected row active.
        self.click_candidate_row(rows[-1], Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(self.window.selected_rows(), [rows[0]])
        self.assertEqual(self.window.selected_row(), rows[0])
        self.assertEqual(self.window.page, 0)

        self.click_candidate_row(rows[0])
        self.click_candidate_row(rows[-1], Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual(self.window.selected_rows(), rows)
        self.assertIn("3 筆", self.window.selection_status.text())
        self.assertEqual(self.window.session.page_reviewed, {0, 1})

        self.window.select_all_btn.click()
        all_rows = list(range(len(self.window.session.findings)))
        self.assertEqual(self.window.selected_rows(), all_rows)
        self.window.clear_selection_btn.click()
        self.assertEqual(self.window.selected_rows(), [])
        self.assertEqual(self.window.selected_row(), -1)
        for control in (
            self.window.replacement, self.window.reason, self.window.accept_btn,
            self.window.keep_btn, self.window.reset_btn, self.window.code_btn,
        ):
            self.assertFalse(control.isEnabled())
        self.assertEqual(self.window.session.page_reviewed, {0, 1})

        self.window.table.setFocus()
        QTest.keyClick(self.window.table, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(self.window.selected_rows(), all_rows)
        self.window.load(self.source)
        self.assertEqual(self.window.selected_rows(), [])
        self.assertFalse(self.window.accept_btn.isEnabled())

    def test_batch_keep_requires_reason_and_reset_preserves_the_selected_set(self):
        rows = self.add_fictional_name_candidates()
        selected = [rows[0], rows[-1]]
        self.select_candidate_rows(selected)
        self.window.session.page_reviewed.update({0, 1})
        before = self.decisions_snapshot()

        self.window.keep_btn.click()
        self.window.error.assert_called_once()
        self.assertEqual(self.decisions_snapshot(), before)
        self.assertEqual(self.window.session.page_reviewed, {0, 1})
        self.assertEqual(self.window.selected_rows(), selected)

        self.window.error.reset_mock()
        reason = "合成範例共同保留理由"
        self.window.reason.setText(reason)
        self.window.keep_btn.click()
        self.window.error.assert_not_called()
        for row, finding in enumerate(self.window.session.findings):
            if row in selected:
                self.assertEqual((finding.decision, finding.reason), ("keep", reason))
            else:
                self.assertEqual(
                    (finding.decision, finding.replacement, finding.reason), before[row]
                )
        self.assertEqual(self.window.selected_rows(), selected)
        self.assertEqual(self.window.session.page_reviewed, set())
        self.assertFalse(self.window.export_btn.isEnabled())

        self.window.session.page_reviewed.update({0, 1})
        self.window.reset_btn.click()
        for row in selected:
            finding = self.window.session.findings[row]
            self.assertEqual((finding.decision, finding.replacement, finding.reason), ("pending", "", ""))
        self.assertEqual(self.window.selected_rows(), selected)
        self.assertEqual(self.window.session.page_reviewed, set())

    def test_batch_replacement_affects_only_selected_occurrences_in_the_saved_pdf(self):
        source_hash = hashlib.sha256(self.source.read_bytes()).hexdigest()
        rows = self.add_fictional_name_candidates()
        selected = [rows[0], rows[-1]]
        self.select_candidate_rows(selected)
        self.window.replacement.setText("P001")
        self.window.accept_btn.click()
        self.window.error.assert_not_called()
        self.assertEqual(self.window.selected_rows(), selected)
        for row, finding in enumerate(self.window.session.findings):
            if row in selected:
                self.assertEqual((finding.decision, finding.replacement), ("remove", "P001"))
            else:
                self.assertEqual(finding.decision, "pending")

        unselected = [row for row in range(len(self.window.session.findings)) if row not in selected]
        self.select_candidate_rows(unselected)
        self.window.reason.setText("合成驗收保留其餘內容")
        self.window.keep_btn.click()
        for page in range(2):
            if self.window.page != page:
                self.window.go(page - self.window.page)
            self.window.page_check.click()
        self.assertTrue(self.window.export_btn.isEnabled())

        def finish_preview(preview):
            self.assertFalse(preview.save.isEnabled())
            preview.check.click()
            preview.next.click()
            preview.check.click()
            self.assertTrue(preview.save.isEnabled())
            preview.save.click()
            return preview.result()

        destination = self.folder / "batch-reviewed.pdf"
        with (
            patch.object(FinalPreview, "exec", new=finish_preview),
            patch.object(QFileDialog, "getSaveFileName", return_value=(str(destination), "")),
            patch.object(QMessageBox, "information"),
        ):
            self.window.export_btn.click()
        self.window.error.assert_not_called()
        self.assertEqual(hashlib.sha256(self.source.read_bytes()).hexdigest(), source_hash)
        with fitz.open(destination) as result:
            self.assertEqual(result[0].get_text().count(FICTIONAL_NAME), 1)
            self.assertIn("P001", result[0].get_text())
            self.assertNotIn(FICTIONAL_NAME, result[1].get_text())
            self.assertIn("P001", result[1].get_text())
        report = json.loads(destination.with_suffix(".report.json").read_text(encoding="utf-8"))
        self.assertEqual(report["counts"], {"keep": len(unselected), "remove": len(selected)})
        self.assertTrue(report["final_pages_reviewed"])

    def test_multi_selection_uses_only_common_saved_values_and_disables_person_code(self):
        rows = self.add_fictional_name_candidates()
        self.window.session.decide(rows[0], "remove", replacement="P001")
        self.window.session.decide(rows[1], "remove", replacement="P002")
        self.window.refresh_table()
        self.window.select()
        self.click_candidate_row(rows[0])
        self.assertEqual(self.window.replacement.text(), "P001")
        self.click_candidate_row(rows[1], Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(self.window.replacement.text(), "")

        self.window.session.decide(rows[0], "keep", reason="合成理由甲")
        self.window.session.decide(rows[1], "keep", reason="合成理由乙")
        self.window.refresh_table()
        self.select_candidate_rows(rows[:2])
        self.assertEqual(self.window.reason.text(), "")
        self.window.session.decide(rows[1], "keep", reason="合成理由甲")
        self.window.refresh_table()
        self.window.select()
        self.assertEqual(self.window.reason.text(), "合成理由甲")

        self.window.vault = Mock()
        self.window.refresh_controls()
        self.assertFalse(self.window.code_btn.isEnabled())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes) as confirm:
            self.window.get_code()
        confirm.assert_not_called()
        self.window.vault.code.assert_not_called()
        self.select_candidate_rows([rows[0]])
        self.assertTrue(self.window.code_btn.isEnabled())

    def test_batch_remove_overlap_failure_keeps_all_decisions_and_page_confirmations(self):
        for term in ("Training text", "Training text. Synthetic contact"):
            self.window.term.setText(term)
            self.window.add_btn.click()
        selected = [0, len(self.window.session.findings) - 2, len(self.window.session.findings) - 1]
        self.select_candidate_rows(selected)
        self.window.session.page_reviewed.update({0, 1})
        before = self.decisions_snapshot()
        self.window.accept_btn.click()
        self.window.error.assert_called_once()
        self.assertIn("重疊", self.window.error.call_args.args[0])
        self.assertEqual(self.decisions_snapshot(), before)
        self.assertEqual(self.window.session.page_reviewed, {0, 1})
        self.assertEqual(self.window.selected_rows(), selected)

    def test_batch_review_of_masked_pdf_enables_only_image_export(self):
        source = self.folder / "synthetic-batch-masked.pdf"
        image_size = fitz.IRect(0, 0, 8, 8)
        image = fitz.Pixmap(fitz.csRGB, image_size, False)
        image.clear_with(80)
        mask = fitz.Pixmap(fitz.csGRAY, image_size, False)
        mask.clear_with(128)
        with fitz.open() as document:
            for _ in range(2):
                page = document.new_page()
                page.insert_text((60, 60), "Synthetic batch masked image review.")
                page.insert_image(
                    fitz.Rect(120, 150, 220, 230),
                    stream=image.tobytes("png"), mask=mask.tobytes("png"),
                )
            document.save(source)
        source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
        self.window.load(source)
        self.assertTrue(self.window.session.blockers)
        self.assertFalse(self.window.session.image_blockers)
        self.assertTrue(self.window.image_export_btn.isVisible())
        self.assertFalse(self.window.image_export_btn.isEnabled())
        self.window.select_all_btn.click()
        self.assertFalse(self.window.replacement.isEnabled())
        self.assertEqual(self.window.accept_btn.text(), "接受移除")
        self.window.reason.setText("合成圖片共同保留說明")
        self.window.keep_btn.click()
        self.assertTrue(all(finding.decision == "keep" for finding in self.window.session.findings))
        self.window.page_check.click()
        self.assertFalse(self.window.image_export_btn.isEnabled())
        self.window.next.click()
        self.window.page_check.click()
        self.assertEqual(self.window.session.page_reviewed, {0, 1})
        self.assertFalse(self.window.export_btn.isEnabled())
        self.assertTrue(self.window.image_export_btn.isEnabled())
        with (
            patch.object(FinalPreview, "exec") as preview,
            patch.object(QFileDialog, "getSaveFileName") as save,
        ):
            self.window.export()
        preview.assert_not_called()
        save.assert_not_called()
        self.assertIn("透明遮罩", self.window.error.call_args.args[0])
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), source_hash)

    def test_masked_pdf_with_hidden_text_must_confirm_image_preview_before_save(self):
        source = self.folder / "synthetic-masked-hidden.pdf"
        with fitz.open() as document:
            page = document.new_page(width=260, height=260)
            image_size = fitz.IRect(0, 0, 8, 8)
            image = fitz.Pixmap(fitz.csRGB, image_size, False)
            image.clear_with(50)
            mask = fitz.Pixmap(fitz.csGRAY, image_size, False)
            mask.clear_with(128)
            page.insert_image(
                page.rect,
                stream=image.tobytes("png"), mask=mask.tobytes("png"),
                keep_proportion=False,
            )
            page.insert_text((25, 30), "Fictional training sample with a visible image.")
            page.insert_text((25, 65), "Hidden fictional text", render_mode=3)
            document.new_page(width=260, height=260).insert_text(
                (25, 30), "Second page of the fictional training sample."
            )
            document.save(source)
        source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
        self.window.load(source)
        self.assertFalse(self.window.export_btn.isEnabled())
        self.assertTrue(self.window.image_export_btn.isVisible())
        self.assertIn("無法選取或搜尋", self.window.status.text())
        self.assertIn("Hidden fictional text", self.window.session.doc[0].get_text())

        destination = self.folder / "reviewed-image.pdf"
        self.window.table.setCurrentCell(0, 0)
        self.window.reason.setText("保留圖片其餘內容")
        self.window.keep_btn.click()
        self.window.view.region.emit([90, 130, 140, 165])
        self.window.accept_btn.click()
        self.assertFalse(self.window.image_export_btn.isEnabled())
        self.window.page_check.click()
        self.assertFalse(self.window.image_export_btn.isEnabled())
        self.window.next.click()
        self.window.page_check.click()
        self.assertTrue(self.window.image_export_btn.isEnabled())

        def cancel_preview(preview):
            self.assertIn("圖片型 PDF", preview.windowTitle())
            self.assertFalse(preview.save.isEnabled())
            preview.accept()
            return preview.result()

        with (
            patch.object(FinalPreview, "exec", new=cancel_preview),
            patch.object(QFileDialog, "getSaveFileName") as save,
        ):
            self.window.image_export_btn.click()
        save.assert_not_called()
        self.assertFalse(destination.exists())

        def finish_preview(preview):
            self.assertEqual(preview.save.text(), "⑤ 另存圖片型 PDF")
            self.assertEqual(preview.output_doc[0].get_text(), "")
            preview.check.click()
            self.assertFalse(preview.save.isEnabled())
            preview.next.click()
            preview.check.click()
            self.assertTrue(preview.save.isEnabled())
            preview.save.click()
            return preview.result()

        with (
            patch.object(FinalPreview, "exec", new=finish_preview),
            patch.object(QFileDialog, "getSaveFileName", return_value=(str(destination), "")) as save,
            patch.object(QMessageBox, "information"),
        ):
            self.window.image_export_btn.click()
        self.window.error.assert_not_called()
        self.assertEqual(Path(save.call_args.args[2]).name, "去識別化文件_圖片型_001.pdf")
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), source_hash)
        with fitz.open(destination) as document:
            page = document[0]
            self.assertEqual(page.get_text(), "")
            pixmap = page.get_pixmap()
            self.assertEqual(pixmap.pixel(120, 145), (255, 255, 255))
            self.assertNotEqual(pixmap.pixel(30, 145), (255, 255, 255))
        report = json.loads(destination.with_suffix(".report.json").read_text(encoding="utf-8"))
        self.assertTrue(report["final_pages_reviewed"])
        self.assertEqual(report["export_mode"], "image")

    def test_layered_pdf_does_not_offer_image_export(self):
        source = self.folder / "synthetic-layered.pdf"
        with fitz.open(self.source) as document:
            document.add_ocg("Fictional layer")
            document.save(source)
        self.window.load(source)
        self.assertFalse(self.window.image_export_btn.isVisible())
        self.assertFalse(self.window.export_btn.isEnabled())
        self.assertIn("圖層", self.window.status.text())
        with (
            patch.object(FinalPreview, "exec") as preview,
            patch.object(QFileDialog, "getSaveFileName") as save,
        ):
            self.window.export(image_mode=True)
        preview.assert_not_called()
        save.assert_not_called()
        self.window.error.assert_called_once()

    def test_whole_document_search_and_decision_reopen_page_review(self):
        self.window.page_check.click()
        self.assertEqual(self.window.session.page_reviewed, {0})
        self.window.term.setText(FICTIONAL_NAME)
        self.window.add_btn.click()

        matches = [
            (index, finding)
            for index, finding in enumerate(self.window.session.findings)
            if finding.text == FICTIONAL_NAME
        ]
        self.assertEqual([finding.page for _, finding in matches], [0, 0, 1])
        self.assertIn("3 個位置", self.window.search_status.text())
        self.assertNotIn(0, self.window.session.page_reviewed)

        row, finding = matches[-1]
        self.window.table.setCurrentCell(row, 0)
        self.assertEqual(self.window.page_label.text(), "2 / 2")
        self.window.keep_btn.click()
        self.window.error.assert_called_once()
        self.assertEqual(finding.decision, "pending")
        self.window.reason.setText("合成範例保留說明")
        self.window.keep_btn.click()
        self.assertEqual(finding.decision, "keep")
        self.window.page_check.click()
        self.assertIn(1, self.window.session.page_reviewed)
        self.window.reset_btn.click()
        self.assertEqual(finding.decision, "pending")
        self.assertNotIn(1, self.window.session.page_reviewed)
        self.assertFalse(self.window.export_btn.isEnabled())

    def test_frame_selection_uses_current_page_and_clears_review(self):
        self.window.page_check.click()
        self.window.manual.click()
        view = self.window.view
        scale = view.scale_factor
        start = view.mapFromScene(QPointF(200 * scale, 200 * scale))
        end = view.mapFromScene(QPointF(265 * scale, 245 * scale))
        viewport = view.viewport()
        self.assertTrue(viewport.rect().contains(start) and viewport.rect().contains(end))
        QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(viewport, end)
        QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=end)
        self.assertEqual(self.window.session.findings[-1].kind, "手動框選")
        self.assertEqual(self.window.session.findings[-1].page, 0)
        self.assertNotIn(0, self.window.session.page_reviewed)
        self.window.error.assert_not_called()

    def test_zoom_controls_enlarge_text_and_can_restore_fit_width(self):
        self.assertTrue(hasattr(self.window, "zoom_controls"), "The PDF pane needs zoom controls")
        view = self.window.view
        controls = self.window.zoom_controls
        self.assertTrue(controls.isVisible())
        self.assertEqual(view.zoom_percent, 125)

        def horizontal_span():
            start = view.mapFromScene(QPointF(100 * view.scale_factor, 100 * view.scale_factor))
            end = view.mapFromScene(QPointF(200 * view.scale_factor, 100 * view.scale_factor))
            return end.x() - start.x()

        original_span = horizontal_span()
        controls.in_btn.click()
        self.app.processEvents()
        self.assertGreater(horizontal_span(), original_span)
        controls.out_btn.click()
        self.assertEqual(view.zoom_percent, 125)

        view.set_zoom(200)
        self.assertAlmostEqual(horizontal_span(), 267, delta=2)
        self.assertIn("200", controls.combo.currentText())
        controls.fit_btn.click()
        self.app.processEvents()
        self.assertIsNone(view.zoom_percent)
        width_before = view.mapFromScene(view.sceneRect().topRight()).x() - view.mapFromScene(
            view.sceneRect().topLeft()
        ).x()
        self.assertLessEqual(width_before, view.viewport().width())
        self.assertGreaterEqual(width_before, view.viewport().width() - 24)
        self.window.resize(self.window.width() + 240, self.window.height())
        self.app.processEvents()
        width_after = view.mapFromScene(view.sceneRect().topRight()).x() - view.mapFromScene(
            view.sceneRect().topLeft()
        ).x()
        self.assertGreater(width_after, width_before)

    def test_manual_zoom_survives_candidate_navigation_and_resize_without_clearing_review(self):
        view = self.window.view
        self.assertTrue(callable(getattr(view, "set_zoom", None)), "Manual zoom must be available")
        view.set_zoom(200)
        self.window.page_check.click()
        phone_row = next(
            row for row, finding in enumerate(self.window.session.findings) if finding.text == PHONE
        )
        self.window.table.setCurrentCell(phone_row, 0)
        self.window.next.click()
        self.window.resize(self.window.width() + 240, self.window.height() + 80)
        self.app.processEvents()
        self.assertEqual(view.zoom_percent, 200)
        left = view.mapFromScene(QPointF(100 * view.scale_factor, 100 * view.scale_factor))
        right = view.mapFromScene(QPointF(200 * view.scale_factor, 100 * view.scale_factor))
        self.assertAlmostEqual(right.x() - left.x(), 267, delta=2)
        self.assertEqual(self.window.session.page_reviewed, {0})
        self.assertFalse(self.window.export_btn.isEnabled())

    def test_high_dpi_adds_raster_detail_without_moving_pdf_or_candidate_outline(self):
        view = self.window.view
        self.assertTrue(callable(getattr(view, "set_zoom", None)), "DPI-aware zoom must be available")
        self.window.table.setCurrentCell(0, 0)
        view.set_zoom(100)
        widths = []
        for density in (1.0, 2.0):
            with self.subTest(device_pixel_ratio=density), patch.object(
                view, "devicePixelRatioF", return_value=density
            ):
                self.window.render()
                self.app.processEvents()
                pixmap_item = next(
                    item for item in view.scene().items() if isinstance(item, QGraphicsPixmapItem)
                )
                widths.append(pixmap_item.pixmap().width())
                start = view.mapFromScene(QPointF(100 * view.scale_factor, 100 * view.scale_factor))
                end = view.mapFromScene(QPointF(200 * view.scale_factor, 100 * view.scale_factor))
                self.assertAlmostEqual(end.x() - start.x(), 133, delta=2)
                self.assertAlmostEqual(
                    pixmap_item.boundingRect().width() / view.scale_factor,
                    self.window.session.doc[0].rect.width,
                    delta=1,
                )
                outline = next(
                    item.rect() for item in view.scene().items()
                    if isinstance(item, QGraphicsRectItem) and item.pen().color().name() == "#155bc5"
                )
                expected = self.window.session.findings[0].rects[0]
                for actual, wanted in zip(
                    (outline.left(), outline.top(), outline.right(), outline.bottom()), expected
                ):
                    self.assertAlmostEqual(actual / view.scale_factor, wanted, delta=0.01)
                self.assertTrue(view.viewport().rect().contains(view.mapFromScene(outline.center())))
        self.assertGreaterEqual(widths[1], widths[0] * 1.95)

    def test_moving_to_high_dpi_screen_refreshes_raster_without_changing_zoom_or_review(self):
        view = self.window.view

        def raster_width():
            return next(
                item.pixmap().width() for item in view.scene().items()
                if isinstance(item, QGraphicsPixmapItem)
            )

        with patch.object(view, "devicePixelRatioF", return_value=1.0):
            view.set_zoom(100)
            self.app.processEvents()
            original_width = raster_width()
        self.window.page_check.click()
        with patch.object(view, "devicePixelRatioF", return_value=2.0):
            QApplication.sendEvent(view, QEvent(QEvent.Type.DevicePixelRatioChange))
            self.app.processEvents()
            self.assertGreaterEqual(raster_width(), original_width * 1.95)
        self.assertEqual(view.zoom_percent, 100)
        left = view.mapFromScene(QPointF(100 * view.scale_factor, 100 * view.scale_factor))
        right = view.mapFromScene(QPointF(200 * view.scale_factor, 100 * view.scale_factor))
        self.assertAlmostEqual(right.x() - left.x(), 133, delta=2)
        self.assertEqual(self.window.session.page_reviewed, {0})

    def test_fit_width_resize_refreshes_buttons_and_zoom_out_actually_shrinks_page(self):
        host = QWidget()
        view = PageView()
        controls = ZoomControls(view)
        layout = QVBoxLayout(host)
        layout.addWidget(controls)
        layout.addWidget(view)
        try:
            host.resize(400, 600)
            host.show()
            with fitz.open() as document:
                page = document.new_page(width=800, height=1100)
                page.insert_text((80, 80), "Fictional wide page")
                view.display(page)
                controls.fit_btn.click()
                self.app.processEvents()
                self.assertIsNone(view.zoom_percent)
                self.assertLess(view.current_percent(), 50)
                self.assertFalse(controls.out_btn.isEnabled())

                host.resize(820, 600)
                self.app.processEvents()
                self.assertGreater(view.current_percent(), 50)
                self.assertTrue(controls.out_btn.isEnabled())
                start = view.mapFromScene(QPointF(100 * view.scale_factor, 100 * view.scale_factor))
                end = view.mapFromScene(QPointF(200 * view.scale_factor, 100 * view.scale_factor))
                original_span = end.x() - start.x()
                controls.out_btn.click()
                self.app.processEvents()
                start = view.mapFromScene(QPointF(100 * view.scale_factor, 100 * view.scale_factor))
                end = view.mapFromScene(QPointF(200 * view.scale_factor, 100 * view.scale_factor))
                self.assertLess(end.x() - start.x(), original_span)

                controls.fit_btn.click()
                host.resize(400, 600)
                self.app.processEvents()
                self.assertLess(view.current_percent(), 50)
                self.assertFalse(controls.out_btn.isEnabled())
        finally:
            host.close()
            delete(host)
            self.app.processEvents()

    def test_zoomed_scrolled_frame_keeps_pdf_coordinates_and_only_invalidates_current_page(self):
        view = self.window.view
        self.assertTrue(callable(getattr(view, "set_zoom", None)), "Zoomed framing must be available")
        self.window.page_check.click()
        self.window.next.click()
        self.window.page_check.click()
        self.window.prev.click()
        self.assertEqual(self.window.session.page_reviewed, {0, 1})
        view.set_zoom(200)
        self.window.manual.click()
        view.centerOn(325 * view.scale_factor, 515 * view.scale_factor)
        self.app.processEvents()
        self.assertGreater(view.verticalScrollBar().value(), 0)
        start = view.mapFromScene(QPointF(300 * view.scale_factor, 500 * view.scale_factor))
        end = view.mapFromScene(QPointF(350 * view.scale_factor, 530 * view.scale_factor))
        viewport = view.viewport()
        self.assertTrue(viewport.rect().contains(start) and viewport.rect().contains(end))
        QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(viewport, end)
        QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=end)
        finding = self.window.session.findings[-1]
        self.assertEqual(finding.kind, "手動框選")
        self.assertEqual(finding.page, 0)
        for actual, wanted in zip(finding.rects[0], (300, 500, 350, 530)):
            self.assertAlmostEqual(actual, wanted, delta=1)
        self.assertEqual(view.zoom_percent, 200)
        self.assertEqual(self.window.session.page_reviewed, {1})
        self.window.error.assert_not_called()

    def test_preview_zoom_does_not_change_page_confirmation_or_save_gate(self):
        with fitz.open(self.source) as result:
            preview = FinalPreview(self.window.session.doc, result, self.window)
            try:
                preview.show()
                self.app.processEvents()
                self.assertTrue(hasattr(preview, "left_zoom"), "Both preview panes need zoom controls")
                self.assertTrue(preview.left_zoom.isVisible() and preview.right_zoom.isVisible())
                preview.check.click()
                preview.left.set_zoom(200)
                preview.right.set_zoom(150)
                preview.next.click()
                self.assertEqual(preview.checked, {0})
                self.assertFalse(preview.save.isEnabled())
                self.assertEqual(preview.left.zoom_percent, 200)
                self.assertEqual(preview.right.zoom_percent, 150)
                preview.check.click()
                preview.left_zoom.fit_btn.click()
                preview.right.zoom_in()
                self.assertEqual(preview.checked, {0, 1})
                self.assertTrue(preview.save.isEnabled())
            finally:
                preview.close()
                delete(preview)
                self.app.processEvents()

    def test_large_pages_stay_within_raster_memory_bounds_at_high_zoom(self):
        view = PageView()
        try:
            self.assertTrue(callable(getattr(view, "set_zoom", None)), "Bounded zoom must be available")
            view.resize(500, 400)
            view.show()
            view.set_zoom(400)
            with fitz.open() as document:
                for width, height in ((1500, 1500), (800, 1500)):
                    with self.subTest(page_size=(width, height)):
                        page = document.new_page(width=width, height=height)
                        page.insert_text((80, 80), "Fictional oversized page")
                        view.display(page)
                        pixmap = next(
                            item.pixmap() for item in view.scene().items()
                            if isinstance(item, QGraphicsPixmapItem)
                        )
                        self.assertLessEqual(max(pixmap.width(), pixmap.height()), 4096)
                        self.assertLessEqual(pixmap.width() * pixmap.height(), 8_000_000)
                        self.assertEqual(view.zoom_percent, 400)
        finally:
            view.close()
            delete(view)
            self.app.processEvents()

    def test_masked_pdf_image_rows_focus_each_region_and_allow_local_review(self):
        source = self.folder / "synthetic-masked-images.pdf"
        image_size = fitz.IRect(0, 0, 8, 8)
        image = fitz.Pixmap(fitz.csRGB, image_size, False)
        image.clear_with(80)
        mask = fitz.Pixmap(fitz.csGRAY, image_size, False)
        mask.clear_with(128)
        image_boxes = [
            (0, fitz.Rect(120, 150, 220, 230)),
            (0, fitz.Rect(160, 1200, 260, 1280)),
            (1, fitz.Rect(210, 760, 310, 840)),
        ]
        with fitz.open() as document:
            for _ in range(2):
                page = document.new_page(width=540, height=1500)
                page.insert_text((60, 60), "Synthetic document for masked image review.")
            for page_index, box in image_boxes:
                document[page_index].insert_image(
                    box, stream=image.tobytes("png"), mask=mask.tobytes("png"),
                    keep_proportion=False,
                )
            document.save(source)
        source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
        self.window.load(source)
        self.app.processEvents()

        session = self.window.session
        table = self.window.table
        view = self.window.view
        viewport = view.viewport()
        self.assertTrue(any("透明遮罩" in blocker for blocker in session.blockers))
        self.assertIn("無法匯出一般 PDF，可另存圖片型 PDF", self.window.status.text())
        self.assertIn("透明遮罩", self.window.status.text())
        self.assertTrue(self.window.manual.isEnabled())
        self.assertTrue(self.window.term.isEnabled())
        self.assertTrue(self.window.page_check.isEnabled())
        self.assertIn("可見內容", self.window.page_check.text())
        self.assertFalse(self.window.export_btn.isEnabled())

        labels = [table.item(row, 3).text() for row in range(len(image_boxes))]
        self.assertEqual(len(set(labels)), len(image_boxes))
        self.assertIn("第 1 頁", labels[1])
        self.assertIn("第 2 頁", labels[2])

        for row in (0, 1, 0, 2):
            page_index, box = image_boxes[row]
            QTest.mouseClick(
                table.viewport(), Qt.MouseButton.LeftButton,
                pos=table.visualItemRect(table.item(row, 3)).center(),
            )
            self.app.processEvents()
            self.assertEqual(self.window.page, page_index)
            self.assertIn(labels[row], self.window.original.toPlainText())
            self.assertIn("OCR", self.window.original.toPlainText())
            for control in (self.window.accept_btn, self.window.keep_btn, self.window.reset_btn):
                self.assertTrue(control.isEnabled())
            selected_outlines = [
                item.rect() for item in view.scene().items()
                if isinstance(item, QGraphicsRectItem) and item.pen().color().name() == "#155bc5"
            ]
            self.assertEqual(len(selected_outlines), 1)
            outline = selected_outlines[0]
            scale = view.scale_factor
            self.assertAlmostEqual(outline.x() / scale, box.x0)
            self.assertAlmostEqual(outline.y() / scale, box.y0)
            self.assertAlmostEqual(outline.width() / scale, box.width)
            self.assertAlmostEqual(outline.height() / scale, box.height)
            self.assertTrue(viewport.rect().contains(view.mapFromScene(outline.center())))

        view.verticalScrollBar().setValue(0)
        self.assertFalse(viewport.rect().contains(view.mapFromScene(outline.center())))
        QTest.mouseClick(
            table.viewport(), Qt.MouseButton.LeftButton,
            pos=table.visualItemRect(table.item(2, 3)).center(),
        )
        self.assertTrue(viewport.rect().contains(view.mapFromScene(outline.center())))

        self.window.page_check.click()
        self.assertEqual(session.page_reviewed, {1})
        self.window.accept_btn.click()
        self.assertEqual(session.findings[2].decision, "remove")
        self.assertEqual(session.page_reviewed, set())
        self.window.reset_btn.click()
        self.assertEqual(session.findings[2].decision, "pending")

        self.window.term.setText("Synthetic document")
        self.window.add_btn.click()
        self.assertEqual([finding.kind for finding in session.findings[-2:]], ["手動文字"] * 2)
        self.window.vault = Mock()
        self.window.refresh_controls()
        self.assertFalse(self.window.code_btn.isEnabled())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes) as confirm:
            self.window.get_code()
        confirm.assert_not_called()
        self.window.vault.code.assert_not_called()
        self.window.manual.click()
        start = view.mapFromScene(QPointF(160 * view.scale_factor, 90 * view.scale_factor))
        end = view.mapFromScene(QPointF(210 * view.scale_factor, 110 * view.scale_factor))
        self.assertTrue(viewport.rect().contains(start) and viewport.rect().contains(end))
        QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(viewport, end)
        QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=end)
        self.assertEqual(session.findings[-1].kind, "手動框選")
        self.window.error.assert_not_called()

        for row in range(len(session.findings)):
            table.setCurrentCell(row, 0)
            self.window.reason.setText("合成範例保留說明")
            self.window.keep_btn.click()
        self.assertTrue(all(finding.decision == "keep" for finding in session.findings))
        self.window.page_check.click()
        self.window.next.click()
        self.window.page_check.click()
        self.assertEqual(session.page_reviewed, {0, 1})
        self.assertFalse(self.window.export_btn.isEnabled())
        with self.assertRaisesRegex(ReviewError, "透明遮罩"):
            session.build()
        with (
            patch.object(FinalPreview, "exec") as preview,
            patch.object(QFileDialog, "getSaveFileName") as save,
        ):
            self.window.export()
        preview.assert_not_called()
        save.assert_not_called()
        self.assertIn("透明遮罩", self.window.error.call_args.args[0])
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), source_hash)

    def test_rotated_or_cropped_pages_disable_positioning_for_only_that_page(self):
        transforms = (
            ("rotation", lambda page: page.set_rotation(90)),
            ("crop", lambda page: page.set_cropbox(fitz.Rect(25, 25, 580, 800))),
        )
        for name, transform in transforms:
            with self.subTest(name=name):
                source = self.folder / f"synthetic-{name}.pdf"
                with fitz.open(self.source) as document:
                    transform(document[0])
                    document.new_page()
                    document.save(source)
                self.window.load(source)
                self.app.processEvents()
                self.assertTrue(self.window.blockers_btn.isVisible())
                self.assertFalse(self.window.image_export_btn.isVisible())
                self.assertTrue(self.window.session.image_blockers)

                def inspect_blockers(dialog):
                    details = dialog.findChild(QPlainTextEdit)
                    lines = details.toPlainText().splitlines()
                    self.assertEqual(lines[0], "一般 PDF")
                    self.assertIn("圖片型 PDF", lines)
                    for blocker in self.window.session.blockers + self.window.session.image_blockers:
                        self.assertIn(blocker, lines)

                with patch.object(QDialog, "exec", new=inspect_blockers):
                    self.window.blockers_btn.click()
                self.window.table.setCurrentCell(0, 0)
                self.assertIn("旋轉或裁切", self.window.original.toPlainText())
                self.assertFalse(self.window.manual.isEnabled())
                self.assertTrue(self.window.term.isEnabled())
                self.assertTrue(self.window.page_check.isEnabled())
                self.assertFalse(any(
                    isinstance(item, QGraphicsRectItem) for item in self.window.view.scene().items()
                ))
                self.window.next.click()
                self.assertTrue(self.window.manual.isEnabled())
                self.window.manual.click()
                self.window.prev.click()
                self.assertFalse(self.window.manual.isEnabled())
                self.assertFalse(self.window.view.manual)
                self.assertFalse(self.window.manual.isChecked())
                previous_count = len(self.window.session.findings)
                self.window.add_region([200, 200, 240, 240])
                self.assertEqual(len(self.window.session.findings), previous_count)

    def test_export_requires_visual_confirmation_and_redacts_underlying_text(self):
        source_hash = hashlib.sha256(self.source.read_bytes()).hexdigest()
        self.assertFalse(self.window.image_export_btn.isVisible())
        phone_rows = [
            row for row, finding in enumerate(self.window.session.findings)
            if finding.text == PHONE
        ]
        self.assertEqual(len(phone_rows), 1)
        self.assertIn(self.window.table.item(phone_rows[0], 2).text(), ("符合格式", "待確認"))
        self.window.table.setCurrentCell(phone_rows[0], 0)
        self.window.replacement.setText("P001")
        self.window.accept_btn.click()
        self.assertFalse(self.window.export_btn.isEnabled())
        self.window.page_check.click()
        self.window.next.click()
        self.window.page_check.click()
        self.assertTrue(self.window.export_btn.isEnabled())

        with patch.object(FinalPreview, "exec", autospec=True, return_value=0):
            with patch.object(QFileDialog, "getSaveFileName") as save:
                self.window.export_btn.click()
        save.assert_not_called()

        def finish_preview(preview):
            self.assertFalse(preview.save.isEnabled())
            preview.accept()
            self.assertNotEqual(preview.result(), 1)
            preview.check.click()
            self.assertFalse(preview.save.isEnabled())
            preview.next.click()
            preview.check.click()
            self.assertTrue(preview.save.isEnabled())
            preview.save.click()
            return preview.result()

        destination = self.folder / "reviewed.pdf"
        with (
            patch.object(FinalPreview, "exec", new=finish_preview),
            patch.object(QFileDialog, "getSaveFileName", return_value=(str(destination), "")),
            patch.object(QMessageBox, "information"),
        ):
            self.window.export_btn.click()
        self.window.error.assert_not_called()
        self.assertEqual(hashlib.sha256(self.source.read_bytes()).hexdigest(), source_hash)

        with fitz.open(destination) as document:
            text = document[0].get_text()
            self.assertNotIn(PHONE, text)
            self.assertIn("P001", text)
        report_path = destination.with_suffix(".report.json")
        report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertTrue(report["final_pages_reviewed"])
        self.assertNotIn(PHONE, report_path.read_text(encoding="utf-8"))

    def test_export_suggests_a_local_destination_independent_of_launch_directory(self):
        self.window.table.setCurrentCell(0, 0)
        self.window.accept_btn.click()
        self.window.page_check.click()
        self.window.next.click()
        self.window.page_check.click()
        self.assertTrue(self.window.export_btn.isEnabled())

        documents = self.folder / "Documents"
        desktop = self.folder / "Desktop"
        home = self.folder / "Home"
        launch = self.folder / "Program Files" / "WindowsApps"
        for folder in (documents, desktop, home, launch):
            folder.mkdir(parents=True)
        locations = QStandardPaths.StandardLocation
        standard_folders = {
            locations.DocumentsLocation: str(documents),
            locations.DesktopLocation: str(desktop),
            locations.HomeLocation: str(home),
        }

        cases = (
            ("available Documents", set(), documents),
            ("Documents holds the vault", {documents}, desktop),
            ("Documents and Desktop are unavailable", {documents, desktop}, home),
            ("all user folders are unavailable", {documents, desktop, home}, Path(QDir.rootPath())),
        )

        def assert_dialog_folder(expected_folder):
            with patch.object(QFileDialog, "getSaveFileName", return_value=("", "")) as save:
                self.window.export_btn.click()
            save.assert_called_once()
            self.assertEqual(Path(save.call_args.args[2]), expected_folder / "去識別化文件_001.pdf")

        with (
            chdir(launch),
            patch.object(FinalPreview, "exec", return_value=1),
            patch.object(QStandardPaths, "writableLocation", side_effect=standard_folders.__getitem__),
        ):
            for label, vault_folders, expected_folder in cases:
                with self.subTest(label=label):
                    self.window.vault_folders = vault_folders
                    assert_dialog_folder(expected_folder)

            if os.name == "nt":
                with self.subTest("Documents denies the Add File permission"):
                    icacls = Path(os.environ["SystemRoot"]) / "System32" / "icacls.exe"
                    acl_command = [str(icacls), str(documents)]
                    everyone = "*S-1-1-0"
                    subprocess.run(
                        [*acl_command, "/deny", f"{everyone}:(WD)"], check=True, capture_output=True
                    )
                    self.addCleanup(
                        subprocess.run, [*acl_command, "/remove:d", everyone], check=True, capture_output=True
                    )
                    with self.assertRaises(PermissionError), (documents / "probe").open("xb"):
                        pass
                    self.window.vault_folders = set()
                    assert_dialog_folder(desktop)
        self.window.error.assert_not_called()


if __name__ == "__main__":
    unittest.main()
