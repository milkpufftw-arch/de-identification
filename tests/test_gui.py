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
from PySide6.QtCore import QDir, QPointF, QStandardPaths, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication, QDialog, QFileDialog, QGraphicsRectItem, QMessageBox, QPlainTextEdit,
)
from shiboken6 import delete

from app import FinalPreview, Window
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
        self.assertIn("可複核／不能匯出", self.window.status.text())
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

                def inspect_blockers(dialog):
                    details = dialog.findChild(QPlainTextEdit)
                    self.assertEqual(details.toPlainText().splitlines(), self.window.session.blockers)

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
