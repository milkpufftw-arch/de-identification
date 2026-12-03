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
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
from shiboken6 import delete

from app import FinalPreview, Window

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
