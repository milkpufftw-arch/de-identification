"""PDF review regression cases using only synthetic data."""

import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf as fitz
from pypdf import PdfReader
from pypdf.generic import NullObject

from engine import ReviewError, Session, save_reviewed


def pad_before_startxref(data, size):
    # PDF whitespace here increases the file size without moving any xref offsets.
    prefix, marker, trailer = data.rpartition(b"\nstartxref\n")
    assert marker and size >= len(data)
    return b"".join((prefix, bytes(size - len(data)), marker, trailer))


class EngineTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.source = self.root / "synthetic.pdf"
        with fitz.open() as doc:
            page = doc.new_page()
            page.insert_text((50, 80), "Alias Example  case@example.invalid  0900-000-000")
            page.insert_text((50, 120), "Services: 2 visits, 60 minutes.")
            page.add_text_annot((300, 300), "PRIVATE_ANNOTATION")
            page.insert_link(
                {"kind": fitz.LINK_URI, "from": fitz.Rect(50, 105, 92, 120), "uri": "https://example.invalid/"}
            )
            doc.set_metadata({"author": "PRIVATE_AUTHOR"})
            doc.set_xml_metadata("<private>PRIVATE_XML</private>")
            doc.embfile_add("private.txt", b"PRIVATE_ATTACHMENT")
            doc.save(self.source)

    def session(self, path=None):
        session = Session(path or self.source)
        self.addCleanup(session.close)
        return session

    def decision(self, session, text, state="remove", replacement="", reason=""):
        index = next(i for i, item in enumerate(session.findings) if item.text == text)
        session.decide(index, state, replacement, reason)

    def reviewed(self):
        session = self.session()
        session.add_term("Alias Example")
        for index in range(len(session.findings)):
            session.decide(index, "remove")
        session.page_reviewed.update(range(len(session.doc)))
        return session

    def batch_session(self, *, wrap_second=False):
        source = self.root / "synthetic-batch.pdf"
        names = ("Fictional Alpha", "Fictional Beta", "Fictional Gamma")
        with fitz.open() as document:
            for index, name in enumerate(names):
                page = document.new_page()
                if wrap_second and index == 1:
                    page.insert_text((55, 65), "Fictional")
                    page.insert_text((55, 90), "Beta")
                else:
                    page.insert_text((55, 65), name)
                page.insert_text((55, 120), "Synthetic service narrative remains.")
            document.save(source)
        session = self.session(source)
        for name in names:
            self.assertEqual(session.add_term(name), 1)
        self.assertEqual(len(session.findings), 3)
        self.assertEqual([item.page for item in session.findings], [0, 1, 2])
        return session

    @staticmethod
    def review_snapshot(session):
        return (
            [(item.decision, item.replacement, item.reason) for item in session.findings],
            set(session.page_reviewed),
        )

    def variant(self, name, change, **save_options):
        result = self.root / (name + ".pdf")
        with fitz.open(self.source) as doc:
            change(doc)
            doc.save(result, **save_options)
        return result

    def test_rules_and_format_checks(self):
        result = self.root / "rules.pdf"
        with fitz.open() as doc:
            page = doc.new_page()
            page.insert_text((55, 65), "case@example.invalid  0900-000-000  2024/02/29  2025/02/29")
            page.insert_text((55, 100), "A100000001  A100000002  A800000005  AB00000000")
            page.insert_text((55, 135), "虛構縣示例區測試路999號。個案編號：DEMO-42", fontname="china-t")
            page.insert_text((55, 170), "民國100年2月30日。家庭暴力需要人工審核。", fontname="china-t")
            doc.save(result)
        session = self.session(result)
        self.assertFalse(session.blockers)
        findings = {item.text: (item.kind, item.confidence) for item in session.findings}
        self.assertEqual(findings["case@example.invalid"], ("電子郵件", "符合格式"))
        self.assertEqual(findings["0900-000-000"], ("電話", "符合格式"))
        self.assertEqual(findings["2024/02/29"], ("日期提示", "符合格式"))
        self.assertEqual(findings["2025/02/29"], ("日期提示", "待確認"))
        self.assertEqual(findings["民國100年2月30日"], ("日期提示", "待確認"))
        self.assertEqual(findings["A100000001"], ("證號格式候選", "符合格式"))
        self.assertEqual(findings["A100000002"], ("證號格式候選", "待確認"))
        self.assertEqual(findings["A800000005"], ("證號格式候選", "符合格式"))
        self.assertEqual(findings["AB00000000"], ("證號格式候選", "待確認"))
        self.assertEqual(findings["虛構縣示例區測試路999號"], ("地址線索", "需人工審核"))
        self.assertEqual(findings["DEMO-42"], ("服務識別碼", "需人工審核"))
        self.assertEqual(findings["家庭暴力"], ("敏感資訊提示", "需人工審核"))
        self.assertTrue(all(item.decision == "pending" for item in session.findings))

    def test_contextual_name_hints_select_only_the_names(self):
        result = self.root / "contextual-names.pdf"
        with fitz.open() as doc:
            page = doc.new_page()
            for y, line in (
                (65, "案主姓名：　許霧芒；主責人員: 葉朔禾"),
                (90, "岑霂央（承辦社工）"),
                (115, "安弦舟 社工"),
                (140, "承辦人員：未提供"),
                (165, "社工姓名：示例基金會"),
                (190, "主責社工：星橋中心"),
                (215, "本案（社工）"),
                (240, "本案社工完成會談。"),
                (265, "服務紀錄提到岑霂央。"),
                (290, "案主姓名：長輩與其他人員同行。"),
                (395, "江霜禾　逆境少年個案"),
                (425, "本案 少年個案"),
                (455, "村里辦公處（社工）"),
                (615, "姓名：家長姓名"),
            ):
                page.insert_text((55, y), line, fontname="china-t")
            page.insert_text((55, 315), "姓名", fontname="china-t")
            page.insert_text((125, 315), "凌露陶", fontname="china-t")
            page.insert_text((55, 340), "承辦人員：", fontname="china-t")
            page.insert_text((125, 365), "朱雲芷", fontname="china-t")
            page.insert_text((55, 490), "謝冬梨", fontname="china-t")
            page.insert_text((125, 490), "非行少年個案", fontname="china-t")
            page.insert_text((55, 520), "主責人員", fontname="china-t")
            page.insert_text((125, 520), "劉秋苓（主責社工）", fontname="china-t")
            page.insert_text((55, 550), "案主姓名", fontname="china-t")
            page.insert_text((125, 550), "邱泉芽", fontname="china-t")
            page.insert_text((195, 550), "少年個案", fontname="china-t")
            page.insert_text((55, 580), "承辦人員", fontname="china-t")
            page.insert_text((440, 580), "黃暮渚", fontname="china-t")
            doc.save(result)
        session = self.session(result)
        self.assertFalse(session.blockers)
        expected = {
            "許霧芒", "葉朔禾", "岑霂央", "安弦舟", "凌露陶", "江霜禾", "謝冬梨", "劉秋苓", "邱泉芽",
        }
        self.assertCountEqual([item.text for item in session.findings], expected)
        for item in session.findings:
            self.assertEqual((item.kind, item.confidence), ("姓名線索", "需人工審核"))
            self.assertEqual(item.decision, "pending")
            start, end = item.occurrence
            self.assertEqual(session.texts[0][start:end], item.text)
            self.assertEqual(len(item.rects), 1)
            self.assertEqual(session.doc[0].get_textbox(fitz.Rect(item.rects[0])), item.text)
        self.assertEqual(session.add_term("岑霂央"), 1)
        self.assertEqual(session.findings[-1].kind, "手動文字")

    def test_contextual_name_keep_redaction_and_output_rescan(self):
        result = self.root / "name-decisions.pdf"
        with fitz.open() as doc:
            page = doc.new_page()
            page.insert_text((55, 65), "案主姓名：許霧芒", fontname="china-t")
            page.insert_text((55, 95), "主責人員", fontname="china-t")
            page.insert_text((125, 95), "許霧芒", fontname="china-t")
            page.insert_text((55, 125), "岑霂央（承辦社工）", fontname="china-t")
            page.insert_text((55, 155), "姓名：", fontname="china-t")
            page.insert_text((245, 155), "陸星芃", fontname="china-t")
            page.insert_text((55, 185), "承辦人員", fontname="china-t")
            page.insert_text((440, 185), "黃暮渚", fontname="china-t")
            doc.save(result)
        before = result.read_bytes()
        source_secondary = PdfReader(result).pages[0].extract_text()
        self.assertRegex(source_secondary, r"姓名： +陸星芃")
        self.assertRegex(source_secondary, r"承辦人員 +黃暮渚")
        session = self.session(result)
        self.assertFalse(session.blockers)
        self.assertCountEqual([item.text for item in session.findings], ["許霧芒", "許霧芒", "岑霂央", "陸星芃"])
        for index, item in enumerate(session.findings):
            if item.text == "岑霂央":
                session.decide(index, "remove", "P001")
            elif item.text == "陸星芃" or item.rects[0][1] < 80:
                session.decide(index, "remove")
            else:
                session.decide(index, "keep", reason="虛構保留理由")
        session.page_reviewed.add(0)
        with self.assertRaisesRegex(ReviewError, "仍可擷取"):
            session.inspect_output(before)
        data, report = session.build()
        report["final_pages_reviewed"] = True
        pdf, companion = save_reviewed(data, report, self.root / "reviewed-names.pdf", result)
        with fitz.open(pdf) as doc:
            primary = doc[0].get_text()
        secondary = PdfReader(pdf).pages[0].extract_text()
        for extracted in (primary, secondary):
            self.assertEqual(extracted.count("許霧芒"), 1)
            self.assertNotIn("岑霂央", extracted)
            self.assertNotIn("陸星芃", extracted)
            for term in ("案主姓名", "主責人員", "承辦社工", "P001", "黃暮渚"):
                self.assertIn(term, extracted)
        with fitz.open(pdf) as doc:
            doc[0].insert_text((55, 215), "姓名：徐露槐", fontname="china-t")
            unexpected = doc.tobytes()
        with self.assertRaisesRegex(ReviewError, "輸出重新掃描發現未經確認的規則候選"):
            session.inspect_output(unexpected)
        report_text = companion.read_text(encoding="utf-8")
        for term in ("許霧芒", "岑霂央", "陸星芃", "虛構保留理由", str(result)):
            self.assertNotIn(term, report_text)
        self.assertEqual(result.read_bytes(), before)

    def test_repeated_chinese_manual_name_reviewed_per_occurrence(self):
        result = self.root / "repeated.pdf"
        with fitz.open() as doc:
            page = doc.new_page()
            page.insert_text((55, 65), "測試林雨禾首次會談。測試林雨禾再次會談。", fontname="china-t")
            page = doc.new_page()
            page.insert_text((55, 65), "模擬課程又見測試林雨禾示範。", fontname="china-t")
            doc.save(result)
        session = self.session(result)
        self.assertEqual(session.add_term("測試林雨禾"), 3)
        self.assertEqual(session.add_term("測試林雨禾"), 0)
        self.assertEqual([item.page for item in session.findings], [0, 0, 1])
        self.assertNotEqual(session.findings[0].rects, session.findings[1].rects)
        session.decide(0, "remove", "P001")
        session.decide(1, "keep", reason="測試獨立保留")
        session.decide(2, "remove")
        session.page_reviewed.update((0, 1))
        data, report = session.build()
        for page, expected in zip(PdfReader(io.BytesIO(data)).pages, (1, 0)):
            self.assertEqual(page.extract_text().count("測試林雨禾"), expected)
        self.assertIn("P001", PdfReader(io.BytesIO(data)).pages[0].extract_text())
        self.assertNotIn("測試獨立保留", json.dumps(report, ensure_ascii=False))

    def test_pending_and_page_review_blocks(self):
        session = self.session()
        with self.assertRaisesRegex(ReviewError, "尚未決定"):
            session.build()
        for index in range(len(session.findings)):
            session.decide(index, "keep", reason="虛構測試")
        with self.assertRaisesRegex(ReviewError, "逐頁"):
            session.build()
        session.page_reviewed.add(0)
        session.decide(0, "remove")
        self.assertFalse(session.page_reviewed)

    def test_remove_cleans_original_payload_and_preserves_service(self):
        before = hashlib.sha256(self.source.read_bytes()).hexdigest()
        session = self.reviewed()
        data, report = session.build()
        with fitz.open(stream=data, filetype="pdf") as doc:
            text = doc[0].get_text()
            self.assertNotIn("Alias Example", text)
            self.assertNotIn("case@", text)
            self.assertNotIn("0900-", text)
            self.assertIn("60 minutes", text)
            self.assertFalse(doc[0].first_annot)
            self.assertFalse(doc[0].get_links())
            self.assertEqual(doc.embfile_count(), 0)
            self.assertFalse(doc.metadata["author"])
            self.assertFalse(doc.get_xml_metadata())
        reader = PdfReader(io.BytesIO(data))
        self.assertNotIn("Alias Example", reader.pages[0].extract_text())
        self.assertNotIn("/Info", reader.trailer)
        self.assertIsInstance(reader.pages[0].get("/Annots", NullObject()), NullObject)
        self.assertEqual(before, hashlib.sha256(self.source.read_bytes()).hexdigest())
        report_text = json.dumps(report, ensure_ascii=False)
        for term in ("Alias Example", "PRIVATE_", str(self.source)):
            self.assertNotIn(term, report_text)

    def test_saved_report_flags_inherited_source_metadata(self):
        source = Path(__file__).resolve().parents[1] / "samples" / "synthetic_test.pdf"
        session = self.session(source)
        for index in range(len(session.findings)):
            session.decide(index, "keep", reason="虛構測試")
        session.page_reviewed.update(range(len(session.doc)))
        data, report = session.build()
        report["final_pages_reviewed"] = True
        pdf, companion = save_reviewed(data, report, self.root / "reviewed.pdf", source)

        report_text = companion.read_text(encoding="utf-8")
        self.assertIs(json.loads(report_text)["cleanup"]["metadata_present_in_source"], True)
        with source.open("rb") as stream:
            source_metadata = PdfReader(stream).metadata
        for value in (source_metadata.author, source_metadata.title, str(source)):
            self.assertNotIn(json.dumps(value, ensure_ascii=False)[1:-1], report_text)
        with pdf.open("rb") as stream:
            reader = PdfReader(stream)
            self.assertNotIn("/Info", reader.trailer)
            self.assertNotIn("/Metadata", reader.root_object)

    def test_report_leaves_metadata_free_source_unflagged(self):
        for name, info in (
            ("absent", None),
            ("non-dictionary", "(standalone string)"),
            ("null-title", "<< /Title null >>"),
            ("indirect-null-title", "<< /Title {xref} 0 R >>"),
        ):
            with self.subTest(name=name):
                source = self.root / (name + ".pdf")
                with fitz.open() as doc:
                    doc.new_page().insert_text((50, 80), "Synthetic service content")
                    if name == "indirect-null-title":
                        null_xref = doc.get_new_xref()
                        doc.update_object(null_xref, "null")
                        info = info.format(xref=null_xref)
                    if info is not None:
                        doc.xref_set_key(-1, "Info", info)
                    doc.save(source)
                session = self.session(source)
                session.page_reviewed.add(0)
                _, report = session.build()
                self.assertIs(report["cleanup"]["metadata_present_in_source"], False)

    def test_final_review_no_overwrite_and_digest_gate(self):
        session = self.reviewed()
        data, report = session.build()
        out = self.root / "output.pdf"
        with self.assertRaisesRegex(ReviewError, "最終頁面"):
            save_reviewed(data, report, out, self.source)
        report["final_pages_reviewed"] = True
        with self.assertRaisesRegex(ReviewError, "原始文件"):
            save_reviewed(data, report, self.source, self.source)
        with self.assertRaisesRegex(ReviewError, "內容不同"):
            save_reviewed(data + b"X", report, out, self.source)
        pdf, companion = save_reviewed(data, report, out, self.source)
        self.assertEqual(pdf.read_bytes(), data)
        self.assertTrue(json.loads(companion.read_text("utf-8"))["final_pages_reviewed"])
        with self.assertRaisesRegex(ReviewError, "同名"):
            save_reviewed(data, report, out, self.source)

    def test_existing_report_prevents_pdf_creation(self):
        session = self.reviewed()
        data, report = session.build()
        report["final_pages_reviewed"] = True
        output = self.root / "output.pdf"
        companion = output.with_suffix(".report.json")
        companion.write_text("existing", encoding="utf-8")
        with self.assertRaises(ReviewError):
            save_reviewed(data, report, output, self.source)
        self.assertFalse(output.exists())
        self.assertEqual(companion.read_text("utf-8"), "existing")

    def test_source_changed_blocks(self):
        session = self.reviewed()
        self.source.write_bytes(self.source.read_bytes() + b"\n")
        with self.assertRaisesRegex(ReviewError, "已變更"):
            session.build()

    def test_keep_requires_reason(self):
        with self.assertRaisesRegex(ReviewError, "理由"):
            self.session().decide(0, "keep")

    def test_batch_keep_and_reset_replace_mixed_decisions_across_pages(self):
        session = self.batch_session()
        session.decide(0, "remove", "P001")
        session.decide(1, "keep", reason="原有合成保留理由")
        session.page_reviewed.update((0, 1, 2))

        self.assertEqual(session.decide_many([1, 0, 1], "keep", reason="共同合成保留理由"), 2)
        for finding in session.findings[:2]:
            self.assertEqual((finding.decision, finding.replacement, finding.reason),
                             ("keep", "", "共同合成保留理由"))
        self.assertEqual(session.findings[2].decision, "pending")
        self.assertEqual(session.page_reviewed, {2})

        session.page_reviewed.update((0, 1, 2))
        self.assertEqual(session.decide_many([0, 1], "pending"), 2)
        self.assertTrue(all((item.decision, item.replacement, item.reason) == ("pending", "", "")
                            for item in session.findings[:2]))
        self.assertEqual(session.page_reviewed, {2})

    def test_batch_replacement_exports_all_selected_pages_without_changing_source(self):
        session = self.batch_session()
        source_hash = hashlib.sha256(session.path.read_bytes()).hexdigest()
        session.page_reviewed.update((0, 1, 2))
        self.assertEqual(session.decide_many([2, 0, 1], "remove", "P001"), 3)
        self.assertEqual(session.page_reviewed, set())
        self.assertTrue(all((item.decision, item.replacement) == ("remove", "P001")
                            for item in session.findings))
        with self.assertRaisesRegex(ReviewError, "逐頁"):
            session.build()

        session.page_reviewed.update((0, 1, 2))
        data, report = session.build()
        pages = PdfReader(io.BytesIO(data)).pages
        self.assertEqual(len(pages), 3)
        for page, original in zip(pages, ("Fictional Alpha", "Fictional Beta", "Fictional Gamma")):
            extracted = page.extract_text()
            self.assertNotIn(original, extracted)
            self.assertIn("P001", extracted)
            self.assertIn("Synthetic service narrative remains.", extracted)
        self.assertEqual(report["counts"], {"remove": 3})
        self.assertEqual(hashlib.sha256(session.path.read_bytes()).hexdigest(), source_hash)

    def test_batch_invalid_inputs_leave_decisions_and_page_confirmation_unchanged(self):
        session = self.batch_session()
        session.decide(0, "remove", "P001")
        session.decide(1, "keep", reason="既有合成理由")
        session.page_reviewed.update((0, 1, 2))
        original = self.review_snapshot(session)
        invalid = (
            ([0, 1], "unknown", "", ""),
            ([0, 1], "keep", "", ""),
            ([0, 1], "keep", "", "短"),
            ([0, 1], "remove", "X" * 61, ""),
            ([0, 1], "remove", "P\x00Q", ""),
            ([0, 3], "remove", "", ""),
            ([0, -1], "remove", "", ""),
            ([0, True], "remove", "", ""),
            ([0, "1"], "remove", "", ""),
            (None, "remove", "", ""),
            (5, "remove", "", ""),
        )
        for indices, decision, replacement, reason in invalid:
            with self.subTest(indices=indices, decision=decision, replacement=replacement, reason=reason):
                with self.assertRaises(ReviewError):
                    session.decide_many(indices, decision, replacement, reason)
                self.assertEqual(self.review_snapshot(session), original)

    def test_batch_multiline_replacement_failure_is_atomic(self):
        session = self.batch_session(wrap_second=True)
        self.assertEqual(len(session.findings[0].rects), 1)
        self.assertGreater(len(session.findings[1].rects), 1)
        session.page_reviewed.update((0, 1, 2))
        original = self.review_snapshot(session)
        with self.assertRaisesRegex(ReviewError, "跨行"):
            session.decide_many([0, 1], "remove", "P001")
        self.assertEqual(self.review_snapshot(session), original)

        self.assertEqual(session.decide_many([0, 1], "remove"), 2)
        self.assertEqual([item.decision for item in session.findings], ["remove", "remove", "pending"])
        self.assertEqual(session.page_reviewed, {2})

    def test_batch_overlap_with_selected_or_existing_removal_is_atomic(self):
        session = self.batch_session()
        self.assertEqual(session.add_term("Alpha"), 1)
        session.page_reviewed.update((0, 1, 2))
        original = self.review_snapshot(session)
        with self.assertRaisesRegex(ReviewError, "重疊"):
            session.decide_many([0, 3], "remove")
        self.assertEqual(self.review_snapshot(session), original)

        session.decide(0, "remove")
        session.page_reviewed.update((0, 1, 2))
        original = self.review_snapshot(session)
        with self.assertRaisesRegex(ReviewError, "重疊"):
            session.decide_many([1, 3], "remove")
        self.assertEqual(self.review_snapshot(session), original)

        self.assertEqual(session.decide_many([0, 3], "keep", reason="合成重疊內容保留"), 2)
        self.assertEqual(session.page_reviewed, {1, 2})
        self.assertTrue(all(session.findings[index].decision == "keep" for index in (0, 3)))

    def test_batch_empty_selection_is_noop(self):
        session = self.batch_session()
        session.page_reviewed.update((0, 1, 2))
        original = self.review_snapshot(session)
        self.assertEqual(session.decide_many([], "remove"), 0)
        self.assertEqual(session.decide_many(iter(()), "keep"), 0)
        self.assertEqual(self.review_snapshot(session), original)

    def test_replacement_too_long_for_box(self):
        session = self.reviewed()
        self.decision(session, "Alias Example", replacement="W" * 55)
        session.page_reviewed.add(0)
        with self.assertRaisesRegex(ReviewError, "無法放入"):
            session.build()

    def test_overlap_blocks(self):
        session = self.session()
        session.add_term("Alias")
        session.add_term("Alias Example")
        self.decision(session, "Alias")
        with self.assertRaisesRegex(ReviewError, "重疊"):
            self.decision(session, "Alias Example")

    def test_manual_rectangle_removes_image_pixels_and_preserves_outside(self):
        result = self.root / "image.pdf"
        with fitz.open() as doc:
            page = doc.new_page()
            page.insert_text((40, 250), "Synthetic service content")
            bitmap = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 64, 64), False)
            bitmap.clear_with(0)
            page.insert_image(fitz.Rect(32, 32, 160, 160), pixmap=bitmap)
            doc.save(result)
        session = self.session(result)
        self.assertFalse(session.blockers)
        session.decide(0, "keep", reason="其餘像素經確認")
        session.add_region(0, [68, 68, 110, 110])
        session.decide(1, "remove")
        session.page_reviewed.add(0)
        data, _ = session.build()
        with fitz.open(stream=data, filetype="pdf") as doc:
            image = doc[0].get_image_info(xrefs=True)
            self.assertEqual(len(image), 1)
            self.assertEqual(len(doc[0].get_images()), 1)
            self.assertEqual(sum(doc.xref_is_image(ref) for ref in range(1, doc.xref_length())), 1)
            pixel_data = fitz.Pixmap(doc, image[0]["xref"])
            self.assertEqual(pixel_data.pixel(25, 25), (255, 255, 255))
            self.assertEqual(pixel_data.pixel(2, 2), (0, 0, 0))
            self.assertIn("service content", doc[0].get_text())

    def test_kept_image_reencodes_jpeg_metadata(self):
        path = self.root / "metadata-in-image.pdf"
        with fitz.open() as doc:
            page = doc.new_page()
            page.insert_text((40, 250), "Synthetic service content")
            bitmap = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 16, 16), False)
            bitmap.clear_with(80)
            jpeg = bitmap.tobytes("jpeg")
            private = b"PRIVATE_SYNTHETIC_IMAGE_COMMENT"
            comment = b"\xff\xfe" + (len(private) + 2).to_bytes(2, "big") + private
            page.insert_image(fitz.Rect(32, 32, 64, 64), stream=jpeg[:2] + comment + jpeg[2:])
            doc.save(path)
        self.assertIn(private, path.read_bytes())
        session = self.session(path)
        session.decide(0, "keep", reason="虛構圖像可保留")
        session.page_reviewed.add(0)
        data, _ = session.build()
        self.assertNotIn(private, data)
        with fitz.open(stream=data, filetype="pdf") as doc:
            xref = doc[0].get_images()[0][0]
            self.assertEqual(doc.xref_get_key(xref, "Filter"), ("name", "/FlateDecode"))
            self.assertEqual(fitz.Pixmap(doc, xref).pixel(2, 2), (80, 80, 80))

    def test_image_pixel_limit_blocks_before_review(self):
        def add_image(doc):
            bitmap = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 20, 20), False)
            bitmap.clear_with(0)
            doc[0].insert_image(fitz.Rect(32, 200, 80, 248), pixmap=bitmap)

        path = self.variant("pixel-limit", add_image)
        with patch("engine.MAX_IMAGE_PIXELS", 399):
            with self.assertRaisesRegex(ReviewError, "圖片像素"):
                self.session(path)

    def test_scan_page_blocks(self):
        path = self.variant("blank", lambda doc: doc.new_page())
        session = self.session(path)
        self.assertTrue(any("掃描頁" in item for item in session.blockers))
        with self.assertRaises(ReviewError):
            session.build()

    def test_rotation_and_crop_block(self):
        for name, change in (
            ("rotation", lambda doc: doc[0].set_rotation(90)),
            ("crop", lambda doc: doc[0].set_cropbox(fitz.Rect(10, 10, 580, 800))),
        ):
            with self.subTest(kind=name):
                session = self.session(self.variant(name, change))
                self.assertTrue(any("旋轉或裁切" in item for item in session.blockers))

    def test_encrypted_pdf_blocks_even_with_empty_user_password(self):
        path = self.variant("encrypted", lambda doc: None, encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="synthetic-owner")
        with self.assertRaisesRegex(ReviewError, "加密"):
            self.session(path)

    def test_form_signature_and_layers_block(self):
        def add_form(doc):
            widget = fitz.Widget()
            widget.field_name = "synthetic"
            widget.field_type = fitz.PDF_WIDGET_TYPE_TEXT
            widget.rect = fitz.Rect(50, 170, 200, 190)
            doc[0].add_widget(widget)

        actions = {
            "form": add_form,
            "signature": lambda doc: doc.xref_set_key(doc.pdf_catalog(), "Perms", "<< /DocMDP null >>"),
            "layer": lambda doc: doc.add_ocg("synthetic layer"),
        }
        for name, action in actions.items():
            with self.subTest(kind=name):
                session = self.session(self.variant(name, action))
                self.assertTrue(session.blockers)
                with self.assertRaises(ReviewError):
                    session.build()

    def test_invisible_text_blocks(self):
        def hide(doc):
            doc[0].insert_text((50, 180), "Hidden fictional text", render_mode=3)

        session = self.session(self.variant("hidden", hide))
        self.assertTrue(any("隱藏文字" in item for item in session.blockers))
        with self.assertRaises(ReviewError):
            session.build()

    def test_image_export_flattens_transparency_and_discards_hidden_text(self):
        def add_image_and_hidden_text(doc):
            page = doc[0]
            page.insert_text((50, 240), "SECRET_INVISIBLE_TEXT", render_mode=3)
            bounds = fitz.IRect(0, 0, 16, 16)
            pixels = fitz.Pixmap(fitz.csRGB, bounds, False)
            pixels.clear_with(0)
            mask = fitz.Pixmap(fitz.csGRAY, bounds, False)
            mask.clear_with(128)
            page.insert_image(
                fitz.Rect(10, 10, 40, 40),
                stream=pixels.tobytes("png"),
                mask=mask.tobytes("png"),
            )

        source = self.variant("transparent-and-hidden", add_image_and_hidden_text)
        original_hash = hashlib.sha256(source.read_bytes()).hexdigest()
        session = self.session(source)
        self.assertTrue(any("透明遮罩" in reason for reason in session.blockers))
        self.assertTrue(any("隱藏文字" in reason for reason in session.blockers))
        self.assertFalse(session.image_blockers)
        for index, item in enumerate(session.findings):
            decision = "keep" if item.kind == "圖片待審" else "remove"
            session.decide(index, decision, reason="其餘影像已檢查")
        session.add_region(0, [12.25, 12.25, 23.2, 24.3])
        session.decide(len(session.findings) - 1, "remove")
        session.page_reviewed.add(0)
        with self.assertRaisesRegex(ReviewError, "透明遮罩"):
            session.build()

        data, report = session.build(image_mode=True)
        self.assertEqual(report["export_mode"], "image")
        self.assertEqual(report["render_dpi"], 144)
        self.assertFalse(report["final_pages_reviewed"])
        with fitz.open(stream=data, filetype="pdf") as output:
            page = output[0]
            self.assertEqual(page.rect, session.doc[0].rect)
            self.assertFalse(page.get_text())
            self.assertFalse(page.get_links())
            self.assertFalse(page.first_annot)
            self.assertEqual(output.embfile_count(), 0)
            images = page.get_images()
            self.assertEqual(len(images), 1)
            self.assertEqual(images[0][1], 0)
            pixels = fitz.Pixmap(output, images[0][0])
            self.assertFalse(pixels.alpha)
            for x, y in ((23, 23), (26, 26), (47, 49)):
                self.assertEqual(pixels.pixel(x, y), (255, 255, 255))
            outside = session.doc[0].get_pixmap(dpi=144, alpha=False, annots=False).pixel(72, 72)
            self.assertEqual(pixels.pixel(72, 72), outside)
            self.assertNotEqual(outside, (255, 255, 255))

        other = PdfReader(io.BytesIO(data))
        self.assertFalse(other.pages[0].extract_text())
        self.assertFalse(other.attachments)
        self.assertNotIn("/Info", other.trailer)
        for original_string in (b"SECRET_INVISIBLE_TEXT", b"PRIVATE_ANNOTATION", b"PRIVATE_ATTACHMENT", b"PRIVATE_XML"):
            self.assertNotIn(original_string, data)
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), original_hash)

    def test_image_export_scanned_page_reaches_review_and_save(self):
        source = self.root / "scanned.pdf"
        with fitz.open() as doc:
            page = doc.new_page(width=120, height=80)
            image = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 16, 8), False)
            image.clear_with(61)
            page.insert_image(page.rect, pixmap=image)
            doc.save(source)
        session = self.session(source)
        self.assertTrue(any("掃描頁" in reason for reason in session.blockers))
        self.assertFalse(session.image_blockers)
        with self.assertRaisesRegex(ReviewError, "尚未決定"):
            session.build(image_mode=True)
        session.decide(0, "keep", reason="掃描頁已檢視")
        with self.assertRaisesRegex(ReviewError, "逐頁"):
            session.build(image_mode=True)
        session.page_reviewed.add(0)
        data, report = session.build(image_mode=True)
        output = self.root / "scanned-reviewed.pdf"
        with self.assertRaisesRegex(ReviewError, "最終頁面"):
            save_reviewed(data, report, output, source)
        report["final_pages_reviewed"] = True
        save_reviewed(data, report, output, source)
        self.assertEqual(output.read_bytes(), data)

    def test_image_export_masks_italic_and_accented_ink_outside_extracted_bbox(self):
        def rows(pixmap, top, bottom):
            return bytes(pixmap.samples_mv[top * pixmap.stride : bottom * pixmap.stride])

        for term in ("Accent", "ÁÉÖÜ"):
            with self.subTest(term=term):
                source = self.root / f"ink-{term}.pdf"
                with fitz.open() as doc:
                    page = doc.new_page(width=500, height=270)
                    page.insert_text((50, 155), term, fontsize=85, fontname="tiit")
                    page.insert_text((60, 230), "Separate synthetic line.", fontsize=15)
                    doc.save(source)
                session = self.session(source)
                self.assertEqual(session.add_term(term), 1)
                box = fitz.Rect(session.findings[0].rects[0]) * fitz.Matrix(2, 2)
                original = session.doc[0].get_pixmap(dpi=144, annots=False, alpha=False)
                unpadded = fitz.IRect(box.x0 - 2, box.y0 - 2, box.x1 + 2, box.y1 + 2)
                self.assertTrue(original.set_rect(unpadded, (255, 255, 255)))
                target_rows = rows(original, 0, 390)
                self.assertNotEqual(target_rows, b"\xff" * len(target_rows))

                session.decide(0, "remove")
                session.page_reviewed.add(0)
                data, _ = session.build(image_mode=True)
                with fitz.open(stream=data, filetype="pdf") as output:
                    pixel_map = fitz.Pixmap(output, output[0].get_images()[0][0])
                    self.assertEqual(rows(pixel_map, 0, 390), b"\xff" * len(target_rows))
                    self.assertEqual(rows(pixel_map, 400, 540), rows(original, 400, 540))

    def test_image_export_rejects_replacements_and_source_changes(self):
        session = self.reviewed()
        session.decide(0, "remove", replacement="P001")
        session.page_reviewed.add(0)
        with self.assertRaisesRegex(ReviewError, "只支援移除"):
            session.build(image_mode=True)
        session.build()
        session.decide(0, "remove")
        session.page_reviewed.add(0)
        self.source.write_bytes(self.source.read_bytes() + b"\n")
        with self.assertRaisesRegex(ReviewError, "已變更"):
            session.build(image_mode=True)

    def test_image_export_keeps_unsafe_structure_blockers(self):
        for name, change in (
            ("rotation", lambda doc: doc[0].set_rotation(90)),
            ("crop", lambda doc: doc[0].set_cropbox(fitz.Rect(10, 10, 580, 800))),
            ("layer", lambda doc: doc.add_ocg("synthetic image export layer")),
            ("signature", lambda doc: doc.xref_set_key(doc.pdf_catalog(), "Perms", "<< /DocMDP null >>")),
            ("interactive", lambda doc: doc.xref_set_key(doc.pdf_catalog(), "OpenAction", "<< /S /Named /N /NextPage >>")),
        ):
            with self.subTest(kind=name):
                session = self.session(self.variant(name, change))
                self.assertTrue(session.image_blockers)
                with self.assertRaisesRegex(ReviewError, "此文件無法匯出"):
                    session.build(image_mode=True)

    def test_image_export_fails_closed_when_pixels_are_not_removed(self):
        session = self.reviewed()
        with patch.object(fitz.Pixmap, "set_rect", return_value=True):
            with self.assertRaisesRegex(ReviewError, "未完整遮蔽"):
                session.build(image_mode=True)

    def test_image_export_applies_raster_budget_before_render(self):
        session = self.reviewed()
        with patch("engine.MAX_IMAGE_EXPORT_PIXELS", 10), patch.object(fitz.Page, "get_pixmap") as render:
            with self.assertRaisesRegex(ReviewError, "總像素超過上限"):
                session.build(image_mode=True)
        render.assert_not_called()

    def test_image_export_verifies_large_rgb_images_without_extracting_their_stream_as_text(self):
        source = self.root / "large-page.pdf"
        with fitz.open() as doc:
            no_text = doc.new_page(width=1100, height=1100)
            no_text.draw_rect(fitz.Rect(10, 10, 100, 100), fill=(0, 0.5, 1))
            doc.save(source)
        session = self.session(source)
        session.page_reviewed.add(0)
        data, _ = session.build(image_mode=True)
        with fitz.open(stream=data, filetype="pdf") as output:
            image = output[0].get_images()[0]
            self.assertEqual(image[2:4], (2200, 2200))
            self.assertGreater(image[2] * image[3] * 3, 12 * 1024 * 1024)

    def test_invalid_header_blocks(self):
        invalid = self.root / "invalid.pdf"
        invalid.write_bytes(b"not a PDF")
        with self.assertRaisesRegex(ReviewError, "不是支援"):
            self.session(invalid)

    def test_import_accepts_80_mib_and_rejects_an_extra_byte(self):
        source = self.root / "size-boundary.pdf"
        source.write_bytes(pad_before_startxref(self.source.read_bytes(), 80 * 1024 * 1024))
        session = self.session(source)
        self.assertEqual(len(session.doc), 1)
        with source.open("ab") as file:
            file.write(b"\n")
        with self.assertRaisesRegex(ReviewError, "80 MiB"):
            self.session(source)

    def test_import_accepts_120_pages_and_rejects_page_121(self):
        source = self.root / "pages-boundary.pdf"
        with fitz.open() as document:
            for _ in range(120):
                document.new_page().insert_text((50, 80), "Synthetic review content.")
            document.save(source)
            document.new_page().insert_text((50, 80), "Extra synthetic page.")
            extra_page = self.root / "extra-page.pdf"
            document.save(extra_page)
        session = self.session(source)
        self.assertEqual(len(session.doc), 120)
        self.assertFalse(session.blockers)
        session.page_reviewed.update(range(120))
        output, report = session.build()
        self.assertEqual(len(PdfReader(io.BytesIO(output)).pages), 120)
        self.assertEqual(report["pages"], 120)
        with self.assertRaisesRegex(ReviewError, "120 頁"):
            self.session(extra_page)

    def test_export_accepts_80_mib_and_rejects_an_extra_byte(self):
        session = self.reviewed()
        output, _ = session.build()
        padded = pad_before_startxref(output, 80 * 1024 * 1024)
        with patch.object(fitz.Document, "tobytes", return_value=padded):
            data, report = session.build()
        self.assertEqual(len(data), 83_886_080)
        self.assertEqual(report["output_sha256"], hashlib.sha256(padded).hexdigest())
        with patch.object(fitz.Document, "tobytes", return_value=padded + b"\n"):
            with self.assertRaisesRegex(ReviewError, "輸出.*80 MiB"):
                session.build()

    def test_object_page_character_and_time_limits(self):
        for limit, value, message in (
            ("MAX_OBJECTS", 1, "物件數"),
            ("MAX_PAGES", 0, "頁數"),
            ("MAX_PAGE_CHARACTERS", 1, "單頁可抽取文字"),
            ("MAX_PHASE_SECONDS", -1, "時間上限"),
        ):
            with self.subTest(limit=limit), patch(f"engine.{limit}", value):
                with self.assertRaisesRegex(ReviewError, message):
                    self.session()

    def test_both_parsers_detect_source_left_in_unredacted_pdf(self):
        session = self.reviewed()
        with self.assertRaisesRegex(ReviewError, "仍可擷取"):
            session.inspect_output(self.source.read_bytes())


if __name__ == "__main__":
    unittest.main()
