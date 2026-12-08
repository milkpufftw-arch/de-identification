"""Local-only PDF inspection, review, redaction and export."""

from __future__ import annotations

import hashlib
import io
import json
import logging
import math
import re
import time
import unicodedata
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import pymupdf as fitz
from pypdf import Configuration, PdfReader, apply_configuration
from pypdf.errors import PdfReadError
from pypdf.generic import NullObject
from storage import local_path

VERSION = "1.2.0"
MAX_FILE_MIB = 80
MAX_FILE_BYTES = MAX_FILE_MIB * 1024 * 1024
MAX_PAGES = 120
MAX_OBJECTS = 15_000
MAX_PAGE_POINTS = 1500
MAX_PAGE_CHARACTERS = 15_000
MAX_DOCUMENT_CHARACTERS = 120_000
MAX_IMAGE_PIXELS = 12_000_000
MAX_DOCUMENT_IMAGE_PIXELS = 40_000_000
MAX_FINDINGS = 2000
MAX_PHASE_SECONDS = 20
MAX_DECODED_STREAM_BYTES = 12 * 1024 * 1024
IMAGE_EXPORT_DPI = 144
MAX_IMAGE_EXPORT_PIXELS = 260_000_000
PARSER_LIMITS = Configuration(
    maximum_declared_stream_length=MAX_FILE_BYTES,
    array_based_stream_maximum_output_length=MAX_DECODED_STREAM_BYTES,
    zlib_maximum_output_length=MAX_DECODED_STREAM_BYTES,
    lzw_maximum_output_length=MAX_DECODED_STREAM_BYTES,
    run_length_maximum_output_length=MAX_DECODED_STREAM_BYTES,
    brotli_maximum_output_length=MAX_DECODED_STREAM_BYTES,
    stream_decoding_work_maximum_length=2 * MAX_DECODED_STREAM_BYTES,
    stream_filters_maximum_length=4,
    page_tree_maximum_entries=2 * MAX_PAGES,
    page_tree_maximum_depth=20,
    xform_maximum_invocations_per_extraction=500,
    jbig2dec_binary=None,
    disable_legacy_handling=True,
)
WIDTH_TRANSLATION = str.maketrans({
    **{code: code - 0xFEE0 for code in range(0xFF01, 0xFF5F)},
    0x3000: " ",
})

fitz.TOOLS.set_small_glyph_heights(True)
fitz.TOOLS.mupdf_display_errors(False)
fitz.TOOLS.mupdf_display_warnings(False)
# Parsers may include original PDF structure in diagnostics. Present our own errors.
logging.getLogger("pypdf").addHandler(logging.NullHandler())
logging.getLogger("pypdf").propagate = False


class ReviewError(Exception):
    """A user-facing message containing no input contents or paths."""


def _local_path(path):
    try:
        return Path(local_path(path))
    except (ValueError, OSError):
        raise ReviewError("請選擇可存取的本機磁碟路徑。") from None


def digest(data):
    return hashlib.sha256(data).hexdigest()


def _deadline():
    return time.monotonic() + MAX_PHASE_SECONDS


def _check_time(limit):
    if time.monotonic() > limit:
        raise ReviewError("處理超過時間上限，請使用較小或結構較簡單的 PDF。")


def _read_pdf(path):
    path = _local_path(path)
    try:
        if not path.is_file() or path.stat().st_size > MAX_FILE_BYTES:
            raise ReviewError(f"請選擇可讀取且不超過 {MAX_FILE_MIB} MiB 的 PDF。")
        with path.open("rb") as stream:
            data = stream.read(MAX_FILE_BYTES + 1)
    except OSError:
        raise ReviewError("無法讀取 PDF。請檢查本機檔案權限。") from None
    if len(data) > MAX_FILE_BYTES:
        raise ReviewError(f"文件不得超過 {MAX_FILE_MIB} MiB。")
    if not data.startswith(b"%PDF-"):
        raise ReviewError("檔案內容不是支援的 PDF。")
    return data


def _fold_width(text):
    # Limited width folding preserves one-to-one offsets for character geometry.
    return text.translate(WIDTH_TRANSLATION)


def normalized(text):
    return re.sub(r"\s+", "", _fold_width(text))


def _taiwan_id(value):
    value = value.upper()
    if len(value) != 10 or not value[1:].isdigit():
        return False  # older two-letter numbers are candidates for manual review
    if value[1] not in "1289":
        return False
    code = "ABCDEFGHJKLMNPQRSTUVXYWZIO".index(value[0]) + 10
    digits = list(map(int, f"{code}{value[1:]}"))
    return sum(digit * weight for digit, weight in zip(digits, (1, 9, 8, 7, 6, 5, 4, 3, 2, 1, 1))) % 10 == 0


def _valid_date(value):
    year, month, day = map(int, re.findall(r"[0-9]+", value))
    if value.startswith("民國") or year < 1000:
        year += 1911
    try:
        date(year, month, day)
    except ValueError:
        return False
    return True


def _valid_email(value):
    local, domain = value.rsplit("@", 1)
    return (
        not local.startswith(".")
        and not local.endswith(".")
        and ".." not in local
        and all(label and not label.startswith("-") and not label.endswith("-") for label in domain.split("."))
    )


@dataclass(frozen=True)
class Rule:
    kind: str
    pattern: re.Pattern
    validate: object = None
    exclude: re.Pattern | None = None

    def confidence(self, text):
        if self.validate is None:
            return "需人工審核"
        return "符合格式" if self.validate(text) else "待確認"


def _rule(kind, pattern, validate=None, exclude=None):
    return Rule(kind, re.compile(pattern), validate, exclude)


_NAME_LABEL = (
    r"(?:(?:個案|案主|服務對象|兒少|申請人|聯絡人|關係人|家長|照顧者|社工|工作人員|承辦人員|主責人員)?姓名"
    r"|主責人員|主責社工|承辦人員|承辦社工|承辦人|工作人員|社工)"
)
_NAME_TEXT = r"[\u3400-\u9fff]{2,5}"
_JUVENILE_CASE_ROLE = (
    r"(?:(?:逆境|曝險|非行|觸法|司法|保護|安置|中輟|高風險|偏差行為)?少年個案|少年保護個案|兒少保護個案)"
)
_NAME_ROLES = (
    rf"(?:{_JUVENILE_CASE_ROLE}|個案|案主|服務對象|社工|承辦社工|主責社工|承辦人員|主責人員|母親|父親|照顧者)"
)
_NAME_ROLE_NOTE = rf"\([ \t]*{_NAME_ROLES}[ \t]*\)"
_NAME_END = r"(?=[ \t]*(?:$|[;|,。./、])|[ \t]+[\u3400-\u9fff]{2,10}[ \t]*:)"
_NAME_EXCLUSIONS = re.compile(
    r"^(?:不詳|不明|未知|未定|未填|待補|待填|待確認|未填寫|未提供|未記載|尚未提供|無資料|"
    r"資料不詳|空白|匿名|保密|從缺|另見附件|見附件|不適用|同上|範例|示例|測試|本案|案主|"
    r"個案|關係人|工作人員|主責人員|承辦人員|承辦人|社工|承辦社工|主責社工|"
    r"案母|案父|案家|家屬|家長|母親|父親|照顧者)$"
    r"|(?:中心|機構|協會|基金會|公司|醫院|診所|學校|國小|國中|高中|大學|幼兒園|公所|"
    r"政府|社會局|社會處|服務站|支持站|社工組|社工室|輔導室|工作站|工作室|事務所|辦公處|單位|姓名)$"
)
_NAME_FIELD = _rule(
    "姓名線索",
    rf"(?m)(?<![\u3400-\u9fffA-Za-z0-9]){_NAME_LABEL}(?:[ \t]*:[ \t]*|[ \t]+)"
    rf"({_NAME_TEXT})(?:[ \t]*{_NAME_ROLE_NOTE})?{_NAME_END}",
    exclude=_NAME_EXCLUSIONS,
)
_NAME_BEFORE_ROLE = _rule(
    "姓名線索",
    rf"(?m)(?:^|(?<=[;|,。、]))[ \t]*({_NAME_TEXT})"
    rf"(?:[ \t]*{_NAME_ROLE_NOTE}|[ \t]+{_NAME_ROLES}){_NAME_END}",
    exclude=_NAME_EXCLUSIONS,
)
_NAME_CELL = _rule(
    "姓名線索",
    rf"(?m)^[ \t]*(?P<anchor>{_NAME_LABEL}(?:[ \t]*:)?)[ \t]*\n[ \t]*(?P<name>{_NAME_TEXT})[ \t]*$",
    exclude=_NAME_EXCLUSIONS,
)
_NAME_BEFORE_ROLE_CELL = _rule(
    "姓名線索",
    rf"(?m)^[ \t]*(?P<name>{_NAME_TEXT})[ \t]*\n[ \t]*(?P<anchor>{_NAME_ROLE_NOTE}|{_JUVENILE_CASE_ROLE})[ \t]*$",
    exclude=_NAME_EXCLUSIONS,
)

RULES = (
    _rule("電子郵件", r"[A-Za-z0-9.!#$%&\x27*+/=?^`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+", _valid_email),
    _rule("電話", r"(?<![0-9])(?:\+886[- ]?[2-9][0-9]{0,2}[- ]?[0-9]{3,4}[- ]?[0-9]{3,4}|09[0-9]{2}[- ]?[0-9]{3}[- ]?[0-9]{3}|0[2-8][0-9]{0,2}[- ]?[0-9]{3,4}[- ]?[0-9]{4})(?![0-9])",
          lambda value: len(re.sub(r"[^0-9]", "", value.replace("+886", "0", 1))) in (9, 10)),
    _rule("證號格式候選", r"(?<![A-Za-z0-9])[A-Za-z](?:[0-9]{9}|[A-Da-d][0-9]{8})(?![A-Za-z0-9])", _taiwan_id),
    _rule("日期提示", r"(?:民國)?[0-9]{2,4}年[0-9]{1,2}月[0-9]{1,2}日|(?<![0-9])[0-9]{2,4}[/-][0-9]{1,2}[/-][0-9]{1,2}(?![0-9])", _valid_date),
    _rule("地址線索", r"(?:臺北|台北|新北|桃園|臺中|台中|臺南|台南|高雄|基隆|新竹|嘉義|苗栗|彰化|南投|雲林|屏東|宜蘭|花蓮|臺東|台東|澎湖|金門|連江|虛構|測試)[縣市][\u4e00-\u9fff]{1,8}[區鄉鎮市][\u4e00-\u9fff0-9]{1,16}[路街][\u4e00-\u9fff0-9巷弄段之-]{0,12}號"),
    _rule("服務識別碼", r"(?:個案|案主|服務對象|社工|工作者|承辦人)(?:識別碼|代碼|編號)[ :：\t]*([A-Za-z0-9][A-Za-z0-9_-]{2,31})(?![A-Za-z0-9_-])"),
    _rule("敏感資訊提示", r"精神健康|憂鬱症|性侵害|性剝削|家庭暴力|家庭衝突|安置|犯罪前科|失蹤|自殺|自傷"),
)


@dataclass
class Finding:
    page: int
    text: str
    kind: str
    rects: list[list[float]]
    source: str = "規則"
    confidence: str = "待確認"
    replacement: str = ""
    decision: str = "pending"
    reason: str = ""
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    occurrence: tuple[int, int] | None = None


@dataclass
class _PageText:
    text: str
    chars: list
    folded: str = field(init=False)

    def __post_init__(self):
        self.folded = _fold_width(self.text)

    @classmethod
    def extract(cls, page):
        text = []
        positions = []
        line_number = 0
        for block in page.get_text("rawdict", flags=fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES, sort=True)["blocks"]:
            for line in block.get("lines", ()):
                for span in line["spans"]:
                    for char in span["chars"]:
                        value = char["c"]
                        text.extend(value)
                        positions.extend([(line_number, char["bbox"])] * len(value))
                text.append("\n")
                positions.append(None)
                line_number += 1
        return cls("".join(text), positions)

    def regions(self, span):
        start, end = span
        lines = {}
        for entry in self.chars[start:end]:
            if entry is None:
                continue
            line, box = entry
            rect = fitz.Rect(box)
            if rect.is_empty or rect.is_infinite:
                continue
            previous = lines.get(line)
            lines[line] = rect if previous is None else previous | rect
        return [list(rect) for rect in lines.values()]


def _term_pattern(term):
    return re.compile(r"\s+".join(re.escape(part) for part in _fold_width(term).split()))


def _text_hits(text, rules):
    for rule in rules:
        for match in rule.pattern.finditer(text):
            group = 1 if match.lastindex else 0
            value = match.group(group)
            if rule.exclude is None or not rule.exclude.search(value):
                yield rule, match.span(group), value


def _hits(page_text):
    yield from _text_hits(page_text.folded, (*RULES, _NAME_FIELD, _NAME_BEFORE_ROLE))
    name_spans = set()
    for rule in (_NAME_CELL, _NAME_BEFORE_ROLE_CELL):
        for match in rule.pattern.finditer(page_text.folded):
            name = match.group("name")
            span = match.span("name")
            if span in name_spans or rule.exclude.search(name):
                continue
            anchor = match.span("anchor")
            regions = page_text.regions(min(span, anchor)) + page_text.regions(max(span, anchor))
            if len(regions) != 2:
                continue
            left, right = map(fitz.Rect, regions)
            vertical_overlap = min(left.y1, right.y1) - max(left.y0, right.y0)
            gap = right.x0 - left.x1
            # A colon supports a wider value cell when both blocks share the visual row.
            max_gap = (20 if match.group("anchor").endswith(":") else 8) * left.height
            if vertical_overlap >= min(left.height, right.height) * 0.6 and 0 <= gap <= max_gap:
                name_spans.add(span)
                yield rule, span, name


def _overlap(left, right):
    # Ignore sub-point numerical drift where two rectangles only share an edge.
    intersection = fitz.Rect(left) & fitz.Rect(right)
    return intersection.width > 0.05 and intersection.height > 0.05


def _objects(doc):
    for xref in range(1, doc.xref_length()):
        keys = doc.xref_get_keys(xref)
        if keys:
            yield xref, set(keys)


def _unusual_image(doc, xref):
    return any(
        doc.xref_get_key(xref, key)[0] != "null"
        for key in ("Mask", "SMask", "ImageMask")
    )


@dataclass(frozen=True)
class _ImagePage:
    width: int
    height: int
    pixel_hash: str
    masks: tuple[fitz.IRect, ...]


def _mask_pixels(pixmap, matrix, findings):
    masks = []
    for item in findings:
        for coords in item.rects:
            box = fitz.Rect(coords)
            if box.is_empty or not all(math.isfinite(value) for value in box):
                raise ReviewError("有移除範圍無法可靠定位到影像。請重新框選後再預覽。")
            box *= matrix
            # Extracted text boxes reflect glyph metrics, so italic and accented
            # text can paint outside them. Give text hits more room on each edge.
            # A manual region or image already marks the visual boundary.
            pad = math.ceil(box.height / 4) + 1 if item.occurrence is not None else 1
            mask = fitz.IRect(
                math.floor(box.x0) - pad, math.floor(box.y0) - pad,
                math.ceil(box.x1) + pad, math.ceil(box.y1) + pad,
            ) & pixmap.irect
            if mask.is_empty or not pixmap.set_rect(mask, (255, 255, 255)):
                raise ReviewError("有移除範圍無法可靠定位到影像。請重新框選後再預覽。")
            masks.append(mask)
    return tuple(masks)


def _write_image_page(doc, width, height, pixmap):
    # Construct one compressed RGB image stream directly from the edited pixels.
    # No source dictionary, compressed image payload, or page object is imported.
    page = doc.new_page(width=width, height=height)
    image = doc.get_new_xref()
    doc.update_object(
        image,
        f"<< /Type /XObject /Subtype /Image /Width {pixmap.width} /Height {pixmap.height}"
        " /BitsPerComponent 8 /ColorSpace /DeviceRGB >>",
    )
    doc.update_stream(image, pixmap.samples, compress=True)
    contents = doc.get_new_xref()
    doc.update_object(contents, "<< >>")
    doc.update_stream(contents, f"q {width:.6f} 0 0 {height:.6f} 0 0 cm /PageImage Do Q\n".encode("ascii"))
    doc.xref_set_key(page.xref, "Resources", f"<< /XObject << /PageImage {image} 0 R >> >>")
    doc.xref_set_key(page.xref, "Contents", f"{contents} 0 R")
    return int(doc.xref_get_key(image, "Length")[1])


def _verify_image_pixels(pixmap, expected):
    if (
        pixmap.alpha or pixmap.n != 3 or pixmap.width != expected.width or pixmap.height != expected.height
        or digest(pixmap.samples_mv) != expected.pixel_hash
    ):
        raise ReviewError("輸出頁面像素與已遮蔽的影像不同，已停止匯出。")
    samples = pixmap.samples_mv
    for mask in expected.masks:
        white = b"\xff" * (3 * mask.width)
        for y in range(mask.y0, mask.y1):
            offset = y * pixmap.stride + 3 * mask.x0
            if samples[offset : offset + len(white)] != white:
                raise ReviewError("輸出影像未完整遮蔽選取範圍，已停止匯出。")


_unsupported_catalog = {"/AcroForm", "/Perms", "/Collection", "/OCProperties", "/OpenAction", "/AA"}
_unsupported_object = {"ActualText", "Alt", "PieceInfo", "RichMediaContent", "XFA", "ByteRange", "OC"}
_unsafe_output_keys = {
    "Metadata", "AcroForm", "Names", "OpenAction", "AA", "JS", "Annots", "AF", "EF",
    "StructTreeRoot", "OCProperties", "Perms", "Thumb", "EmbeddedFiles", "URI",
    "FileSpec", "XFA", "ByteRange", "PieceInfo", "ActualText", "Alt"
}


class Session:
    def __init__(self, path):
        self.path = _local_path(path)
        if self.path.suffix.lower() != ".pdf":
            raise ReviewError("請選擇 PDF 文件。")
        source = _read_pdf(self.path)
        self.original_hash = digest(source)
        self.findings = []
        self.texts = []
        self.blockers = []
        self.image_blockers = []
        self.page_reviewed = set()
        self.annotation_count = 0
        self.link_count = 0
        self._pages = []
        self._seen = set()
        self.doc = None
        try:
            limit = _deadline()
            self.doc = fitz.open(stream=source, filetype="pdf")
            with apply_configuration(PARSER_LIMITS):
                self._inspect_source(source, limit)
        except ReviewError:
            self.close()
            raise
        except Exception:
            self.close()
            raise ReviewError("PDF 結構無法安全讀取，請改用另一份檔案。") from None
        finally:
            fitz.TOOLS.mupdf_warnings(reset=True)

    def _inspect_source(self, source, limit):
        if not self.doc.is_pdf or self.doc.is_repaired:
            raise ReviewError("PDF 損毀或需修復，無法進行安全審核。")
        if self.doc.needs_pass or self.doc.is_encrypted:
            raise ReviewError("不支援加密 PDF，請使用未加密的合成測試文件。")
        if not 1 <= len(self.doc) <= MAX_PAGES:
            raise ReviewError(f"PDF 頁數須介於 1 至 {MAX_PAGES} 頁。")
        if self.doc.xref_length() > MAX_OBJECTS:
            raise ReviewError("PDF 物件數超過處理上限。")
        _check_time(limit)
        reader = PdfReader(io.BytesIO(source), root_object_recovery_limit=MAX_OBJECTS)
        if reader.is_encrypted:
            raise ReviewError("不支援加密 PDF，請使用未加密的合成測試文件。")
        if len(reader.pages) != len(self.doc):
            raise ReviewError("兩種 PDF 解析器讀到的頁數不同。")
        root = reader.root_object
        if _unsupported_catalog.intersection(root) or self.doc.get_ocgs():
            self._block_both_exports("含表單、簽章、圖層、文件集或開啟動作，無法匯出。")

        images = {}
        for xref, keys in _objects(self.doc):
            _check_time(limit)
            if _unsupported_object.intersection(keys):
                self._block_both_exports("含不支援的替代文字、簽章、圖層或互動結構。")
            if self.doc.xref_is_image(xref):
                width = int(self.doc.xref_get_key(xref, "Width")[1])
                height = int(self.doc.xref_get_key(xref, "Height")[1])
                if width <= 0 or height <= 0 or width * height > MAX_IMAGE_PIXELS:
                    raise ReviewError("單張圖片像素超過處理上限。")
                if _unusual_image(self.doc, xref):
                    self.blockers.append("含透明遮罩或特殊圖片，無法確認已清理。")
                images[xref] = width * height
        if sum(images.values()) > MAX_DOCUMENT_IMAGE_PIXELS:
            raise ReviewError("文件圖片總像素超過處理上限。")

        self.blockers = list(dict.fromkeys(self.blockers))
        self.image_blockers = list(dict.fromkeys(self.image_blockers))
        self.metadata_present = bool(
            any(value for key, value in self.doc.metadata.items() if key not in {"format", "encryption"})
            or self.doc.get_xml_metadata()
        )
        # pypdf can recover /Info from an earlier incremental trailer.
        if not self.metadata_present:
            try:
                info = reader.metadata or {}
                values = (entry.get_object() for entry in info.values())
                self.metadata_present = any(value and not isinstance(value, NullObject) for value in values)
            except PdfReadError:
                # An unreadable optional /Info does not affect page review.
                pass
        self.attachment_count = self.doc.embfile_count()
        text_characters = 0
        for index, page in enumerate(self.doc):
            _check_time(limit)
            self._inspect_page(index, page, reader.pages[index])
            text_characters += len(self._pages[-1].text)
            if text_characters > MAX_DOCUMENT_CHARACTERS:
                raise ReviewError("文件可抽取文字總量超過處理上限。")
        _check_time(limit)

    def _block_both_exports(self, message):
        self.blockers.append(message)
        self.image_blockers.append(message)

    def _inspect_page(self, index, page, other_page):
        if (
            not all(math.isfinite(value) for value in page.rect)
            or not 0 < page.rect.width <= MAX_PAGE_POINTS
            or not 0 < page.rect.height <= MAX_PAGE_POINTS
        ):
            raise ReviewError("頁面尺寸超過處理上限。")
        if page.rotation or page.cropbox != page.mediabox:
            self._block_both_exports(f"第 {index + 1} 頁有旋轉或裁切，無法匯出。")
        if any(key in other_page for key in ("/AA", "/OC", "/PresSteps", "/B", "/VP")) or page.first_widget:
            self._block_both_exports(f"第 {index + 1} 頁含互動、圖層或表單，無法匯出。")
        contents = other_page.get_contents()
        if contents is not None and len(contents.get_data()) > MAX_DECODED_STREAM_BYTES:
            raise ReviewError("單頁 PDF 繪製資料超過解壓縮限制。")

        traces = page.get_texttrace()
        if any(
            span["type"] == 3 or span["opacity"] <= 0
            or (span["font"].split("+")[-1] == "GlyphLessFont")
            or not page.rect.intersects(fitz.Rect(span["bbox"]))
            for span in traces
        ):
            self.blockers.append(f"第 {index + 1} 頁可能有隱藏文字或看不見的文字，無法匯出。")

        page_text = _PageText.extract(page)
        if len(page_text.text) > MAX_PAGE_CHARACTERS:
            raise ReviewError("單頁可抽取文字超過處理上限。")
        self._pages.append(page_text)
        self.texts.append(page_text.text)

        other_text = other_page.extract_text() or ""
        if len(other_text) > MAX_PAGE_CHARACTERS:
            raise ReviewError("單頁可抽取文字超過處理上限。")
        if len(page_text.text.strip()) < 10 or len(other_text.strip()) < 10 or "\ufffd" in page_text.text:
            self.blockers.append(f"第 {index + 1} 頁可能是掃描頁或文字無法可靠擷取，無法匯出。")
        # Compare visible character counts as a layout-independent cross-check. Independent
        # extraction can insert different spaces even for ordinary supported PDFs.
        primary = Counter(normalized(page_text.text))
        secondary = Counter(normalized(other_text))
        mismatch = sum((primary - secondary).values()) + sum((secondary - primary).values())
        if mismatch > max(8, int(len(page_text.text) * 0.05)):
            self.blockers.append(f"第 {index + 1} 頁的兩種文字擷取結果差異過大，無法匯出。")

        self.annotation_count += sum(1 for _ in page.annots() or ())
        self.link_count += len(page.get_links())
        for image in page.get_image_info(xrefs=True):
            if not image["xref"] or image["width"] * image["height"] > MAX_IMAGE_PIXELS:
                self._block_both_exports(f"第 {index + 1} 頁有不支援的內嵌圖片，無法匯出。")
                continue
            rect = fitz.Rect(image["bbox"]) & page.rect
            if not rect.is_empty:
                self._append(Finding(index, "圖片區域（無 OCR）", "圖片待審", [list(rect)], "結構檢查", "需人工審核"))

        for rule, span, matched in _hits(page_text):
            finding = self._text_finding(index, span, rule.kind, "規則", rule.confidence(matched))
            if finding is None:
                self.blockers.append(f"第 {index + 1} 頁有規則候選無法定位，無法匯出。")
            else:
                self._append(finding)

    def close(self):
        if self.doc is not None and not self.doc.is_closed:
            self.doc.close()
        self._pages.clear()
        self.texts.clear()
        self.findings.clear()
        self._seen.clear()

    def _text_finding(self, page, span, kind, source, confidence):
        content = self._pages[page]
        regions = content.regions(span)
        if not regions:
            return None
        start, end = span
        return Finding(page, content.text[start:end], kind, regions, source, confidence, occurrence=span)

    def _append(self, finding):
        if len(self.findings) >= MAX_FINDINGS:
            raise ReviewError("候選總數超過處理上限，請分割檔案後再審核。")
        self.findings.append(finding)
        if finding.occurrence is not None:
            self._seen.add((finding.page, finding.occurrence))
        self.page_reviewed.discard(finding.page)

    def add_term(self, text, kind="手動文字", source="人工", pages=None):
        text = text.strip()
        if not text or len(text) > 500:
            raise ReviewError("請輸入 1～500 字的原文。")
        pattern = _term_pattern(text)
        new_findings = []
        for index in range(len(self.doc)) if pages is None else pages:
            for match in pattern.finditer(self._pages[index].folded):
                span = match.span()
                if (index, span) in self._seen:
                    continue
                item = self._text_finding(index, span, kind, source, "原文相符")
                if item is not None:
                    new_findings.append(item)
                if len(self.findings) + len(new_findings) > MAX_FINDINGS:
                    raise ReviewError("候選總數超過處理上限，請分割檔案後再審核。")
        for item in new_findings:
            self._append(item)
        return len(new_findings)

    def add_region(self, page, rect):
        if not all(math.isfinite(value) for value in rect):
            raise ReviewError("選取範圍無效。")
        selected = fitz.Rect(rect).normalize() & self.doc[page].rect
        if selected.width < 2 or selected.height < 2:
            raise ReviewError("選取範圍太小。")
        if any(
            _overlap(selected, box)
            for item in self.findings if item.page == page and item.decision == "remove"
            for box in item.rects
        ):
            raise ReviewError("框選與已接受的移除範圍重疊，請先調整原有項目。")
        captured = self.doc[page].get_textbox(selected).strip()
        self._append(Finding(page, captured or "手動框選區域", "手動框選", [list(selected)], "人工", "需人工審核"))

    def decide(self, index, decision, replacement="", reason=""):
        self.decide_many((index,), decision, replacement, reason)

    def decide_many(self, indices, decision, replacement="", reason=""):
        """Apply one decision to selected findings only after the whole batch is valid."""
        try:
            indices = tuple(indices)
        except TypeError:
            raise ReviewError("選取候選無效，請重新選取。") from None
        if not indices:
            return 0
        if any(type(index) is not int or not 0 <= index < len(self.findings) for index in indices):
            raise ReviewError("選取候選無效，請重新選取。")
        indices = tuple(dict.fromkeys(indices))
        selected = set(indices)
        if decision not in ("pending", "keep", "remove"):
            raise ReviewError("無法辨識這項審核決定。")
        if decision == "keep" and len(reason.strip()) < 2:
            raise ReviewError("保留項目需要填寫至少兩個字的理由。")
        replacement = replacement.strip()
        if len(replacement) > 60 or any(unicodedata.category(char).startswith("C") for char in replacement):
            raise ReviewError("替換文字上限為 60 個可顯示字元，請使用簡短代碼。")
        if decision == "remove":
            removals = {}
            for index, finding in enumerate(self.findings):
                if index in selected or finding.decision == "remove":
                    removals.setdefault(finding.page, []).append((index, finding))
            for index in indices:
                finding = self.findings[index]
                if len(finding.rects) > 1 and replacement:
                    raise ReviewError("跨行候選可整段移除。替換請以逐行框選處理。")
                for other_index, other in removals[finding.page]:
                    if other_index == index or (other_index in selected and other_index < index):
                        continue
                    if any(_overlap(a, b) for a in finding.rects for b in other.rects):
                        raise ReviewError("與另一個已接受的項目重疊。請調整項目，並在重複項目註明由其他範圍處理。")

        for index in indices:
            finding = self.findings[index]
            finding.decision = decision
            finding.replacement = replacement if decision == "remove" else ""
            finding.reason = reason.strip() if decision == "keep" else ""
        self.page_reviewed.difference_update(self.findings[index].page for index in indices)
        return len(indices)

    def ready(self, image_mode=False):
        blockers = self.image_blockers if image_mode else self.blockers
        if blockers:
            raise ReviewError("此文件無法匯出。\n" + "\n".join(dict.fromkeys(blockers)))
        pending = sum(item.decision == "pending" for item in self.findings)
        if pending:
            raise ReviewError(f"還有 {pending} 項尚未決定。")
        if image_mode and any(item.decision == "remove" and item.replacement for item in self.findings):
            raise ReviewError("純影像匯出目前只支援移除。請將已接受項目的替換文字清空，再重新複核相應頁面。")
        if self.page_reviewed != set(range(len(self.doc))):
            raise ReviewError("請逐頁查看全文，並勾選每頁已複核。")
        if digest(_read_pdf(self.path)) != self.original_hash:
            raise ReviewError("原始文件在審核期間已變更，請重新匯入。")

    def build(self, image_mode=False):
        self.ready(image_mode=image_mode)
        limit = _deadline()
        try:
            if image_mode:
                return self._build_image_pdf(limit)
            with fitz.open() as result:
                # Use a fresh page tree and exclude all original annotations, links and widgets.
                result.insert_pdf(self.doc, links=False, annots=False, widgets=False)
                for index, page in enumerate(result):
                    _check_time(limit)
                    accepted = [item for item in self.findings if item.page == index and item.decision == "remove"]
                    self._redact_page(page, accepted)
                result.scrub(hidden_text=False, redactions=False)
                self._clean_raster_images(result, limit)
                for page in result:
                    result.xref_set_key(page.xref, "Annots", "null")
                data = result.tobytes(garbage=4, deflate=True, clean=True, no_new_id=True)
            _check_time(limit)
            if len(data) > MAX_FILE_BYTES:
                raise ReviewError(f"輸出 PDF 不得超過 {MAX_FILE_MIB} MiB。")
            return data, self.inspect_output(data, limit)
        except ReviewError:
            raise
        except Exception:
            raise ReviewError("PDF 無法完成清理或重新檢查，已停止匯出。") from None
        finally:
            fitz.TOOLS.mupdf_warnings(reset=True)

    def _build_image_pdf(self, limit):
        scale = IMAGE_EXPORT_DPI / 72
        matrix = fitz.Matrix(scale, scale)
        expected = []
        total_pixels = 0
        compressed_size = 0
        with fitz.open() as result:
            for index, source in enumerate(self.doc):
                _check_time(limit)
                bounds = (source.rect * matrix).irect
                page_pixels = bounds.width * bounds.height
                if not 0 < page_pixels <= MAX_IMAGE_PIXELS:
                    raise ReviewError("單頁轉成影像後超過像素上限。")
                total_pixels += page_pixels
                if total_pixels > MAX_IMAGE_EXPORT_PIXELS:
                    raise ReviewError("純影像輸出的總像素超過上限。請分成較少頁的 PDF。")
                fitz.TOOLS.mupdf_warnings(reset=True)
                pixmap = source.get_pixmap(matrix=matrix, colorspace=fitz.csRGB, alpha=False, annots=False)
                if fitz.TOOLS.mupdf_warnings(reset=True) or pixmap.irect != bounds or pixmap.alpha or pixmap.n != 3:
                    raise ReviewError("原始頁面無法可靠轉成影像，已停止匯出。")
                removals = (item for item in self.findings if item.page == index and item.decision == "remove")
                masks = _mask_pixels(pixmap, matrix, removals)
                expected.append(_ImagePage(pixmap.width, pixmap.height, digest(pixmap.samples_mv), masks))
                compressed_size += _write_image_page(result, source.rect.width, source.rect.height, pixmap)
                if compressed_size > MAX_FILE_BYTES:
                    raise ReviewError(f"輸出 PDF 不得超過 {MAX_FILE_MIB} MiB。")
            result.xref_set_key(result.pdf_catalog(), "Info", "null")
            data = result.tobytes(garbage=3, deflate=True, no_new_id=True)
        _check_time(limit)
        if len(data) > MAX_FILE_BYTES:
            raise ReviewError(f"輸出 PDF 不得超過 {MAX_FILE_MIB} MiB。")
        self._inspect_image_output(data, expected, limit)
        report = self._export_report(data)
        report.update(export_mode="image", render_dpi=IMAGE_EXPORT_DPI)
        report["limitations"].append("純影像 PDF 無文字層，不能搜尋或選取文字。影像中可見內容須逐頁檢查。")
        return data, report

    def _inspect_image_output(self, data, expected, limit):
        message = "純影像 PDF 仍有非預期結構，已停止匯出。"
        with fitz.open(stream=data, filetype="pdf") as doc, apply_configuration(PARSER_LIMITS):
            reader = PdfReader(io.BytesIO(data), strict=True)
            if (
                doc.is_repaired or reader.is_encrypted or doc.embfile_count()
                or len(doc) != len(expected) or len(reader.pages) != len(expected)
                or doc.xref_length() > MAX_OBJECTS or set(reader.trailer) - {"/Size", "/Root"}
                or set(reader.root_object) - {"/Type", "/Pages", "/Info"}
                or not isinstance(reader.root_object.get("/Info", NullObject()), NullObject)
            ):
                raise ReviewError(message)
            for xref, keys in _objects(doc):
                _check_time(limit)
                if any(doc.xref_get_key(xref, key)[0] != "null" for key in _unsafe_output_keys.intersection(keys)):
                    raise ReviewError(message)
            for index, (page, other_page, verified) in enumerate(zip(doc, reader.pages, expected)):
                _check_time(limit)
                if set(other_page) - {"/Type", "/Parent", "/MediaBox", "/Rotate", "/Contents", "/Resources"}:
                    raise ReviewError(message)
                source_rect = self.doc[index].rect
                if page.rotation or not all(
                    math.isclose(a, b, rel_tol=0, abs_tol=0.001) for a, b in zip(page.rect, source_rect)
                ):
                    raise ReviewError(message)
                resources = other_page["/Resources"].get_object()
                if set(resources) != {"/XObject"} or set(resources["/XObject"]) != {"/PageImage"}:
                    raise ReviewError(message)
                operations = other_page.get_contents().operations
                if [operator for _, operator in operations] != [b"q", b"cm", b"Do", b"Q"]:
                    raise ReviewError(message)
                transform = operations[1][0]
                if (
                    operations[0][0] or operations[3][0] or operations[2][0] != ["/PageImage"]
                    or len(transform) != 6 or not all(
                        math.isclose(float(a), b, rel_tol=0, abs_tol=0.001)
                        for a, b in zip(transform, (page.rect.width, 0, 0, page.rect.height, 0, 0))
                    )
                ):
                    raise ReviewError(message)
                images = page.get_images()
                if len(images) != 1 or images[0][1:6] != (0, verified.width, verified.height, 8, "DeviceRGB"):
                    raise ReviewError(message)
                xref = images[0][0]
                if set(doc.xref_get_keys(xref)) - {
                    "Type", "Subtype", "Width", "Height", "ColorSpace", "BitsPerComponent", "Length", "Filter",
                } or doc.xref_get_key(xref, "Filter")[1] not in ("null", "/FlateDecode"):
                    raise ReviewError(message)
                _verify_image_pixels(fitz.Pixmap(doc, xref), verified)
                if page.get_text() or other_page.extract_text():
                    raise ReviewError(message)
        _check_time(limit)

    @staticmethod
    def _redact_page(page, accepted):
        if not accepted:
            return
        for item in accepted:
            for coords in item.rects:
                page.add_redact_annot(fitz.Rect(coords), fill=(1, 1, 1), cross_out=False)
        if not page.apply_redactions(
            images=fitz.PDF_REDACT_IMAGE_PIXELS,
            graphics=fitz.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED,
            text=fitz.PDF_REDACT_TEXT_REMOVE,
        ):
            raise ReviewError("頁面未能完成實質移除，已停止匯出。")
        for item in accepted:
            if not item.replacement:
                continue
            box = fitz.Rect(item.rects[0])
            fontname = "helv" if item.replacement.isascii() else "china-t"
            font = fitz.Font(fontname)
            if any(not font.has_glyph(ord(char)) for char in item.replacement):
                raise ReviewError("替換文字有字元無法顯示，請改用簡短代碼。")
            size = min(10, box.height * 0.8, box.width / max(font.text_length(item.replacement, fontsize=1), 0.01))
            if size < 5:
                raise ReviewError("有替換文字無法放入原位置，請縮短代碼或改為移除。")
            page.insert_text((box.x0, box.y0 + size), item.replacement, fontname=fontname, fontsize=size)

    @staticmethod
    def _clean_raster_images(doc, limit):
        # Re-encode used raster images as pixels to drop JPEG EXIF, comments and other
        # compressed source payload. Leave the displayed transform in the page unchanged.
        cleaned = set()
        for page in doc:
            _check_time(limit)
            # Enumerate actual resource references. Using image digests alone can
            # conflate distinct streams that show identical pixels.
            for xref, _, width, height, *_ in page.get_images():
                _check_time(limit)
                if xref in cleaned:
                    continue
                if not 0 < width * height <= MAX_IMAGE_PIXELS:
                    raise ReviewError("輸出圖片像素超過處理上限。")
                if _unusual_image(doc, xref):
                    raise ReviewError("含透明遮罩或特殊圖片，無法確認已清理。")
                pixmap = fitz.Pixmap(doc, xref)
                if pixmap.colorspace is None or pixmap.alpha:
                    raise ReviewError("特殊圖片色彩空間無法清理。")
                if pixmap.colorspace.n not in (1, 3):
                    pixmap = fitz.Pixmap(fitz.csRGB, pixmap)
                color = "/DeviceGray" if pixmap.colorspace.n == 1 else "/DeviceRGB"
                doc.update_object(
                    xref,
                    f"<< /Type /XObject /Subtype /Image /Width {pixmap.width} /Height {pixmap.height}"
                    f" /BitsPerComponent 8 /ColorSpace {color} >>",
                )
                doc.update_stream(xref, pixmap.samples, compress=True)
                cleaned.add(xref)

    def inspect_output(self, data, limit=None):
        limit = _deadline() if limit is None else limit
        failures = []
        try:
            with fitz.open(stream=data, filetype="pdf") as doc, apply_configuration(PARSER_LIMITS):
                reader = PdfReader(io.BytesIO(data), strict=True)
                if doc.is_repaired or reader.is_encrypted or doc.xref_length() > MAX_OBJECTS:
                    raise ReviewError("輸出 PDF 結構異常。")
                if len(doc) != len(self.doc) or len(reader.pages) != len(self.doc):
                    raise ReviewError("輸出頁數異常。")
                if doc.embfile_count() or any(p.first_annot or p.first_widget or p.get_links() for p in doc):
                    failures.append("輸出仍有附件、註解、表單或連結。")
                if reader.trailer.get("/Info") or any(
                    doc.xref_get_key(xref, key)[0] != "null"
                    for xref, keys in _objects(doc)
                    for key in _unsafe_output_keys.intersection(keys)
                ):
                    failures.append("輸出仍有中繼資料或不支援的文件結構。")
                for index, page in enumerate(doc):
                    _check_time(limit)
                    if any(not image["xref"] for image in page.get_image_info(xrefs=True)):
                        failures.append("輸出仍含未確認的內嵌圖片。")
                    extracted = _PageText.extract(page)
                    other_text = reader.pages[index].extract_text() or ""
                    if max(len(extracted.text), len(other_text)) > MAX_PAGE_CHARACTERS:
                        raise ReviewError("單頁輸出文字量超過處理上限。")
                    failures.extend(self._check_text(index, extracted, other_text, limit))
        except ReviewError:
            raise
        except Exception:
            raise ReviewError("無法重新檢查輸出 PDF，已停止匯出。") from None
        _check_time(limit)
        if failures:
            raise ReviewError("\n".join(dict.fromkeys(failures)))
        return self._export_report(data)

    def _export_report(self, data):
        return {
            "tool_version": VERSION,
            "status": "完成機器檢查，須完成最終逐頁確認及機構審核",
            "pages": len(self.doc),
            "counts": dict(Counter(item.decision for item in self.findings)),
            "cleanup": {
                "annotations": self.annotation_count, "links": self.link_count,
                "attachments": self.attachment_count, "metadata_present_in_source": self.metadata_present,
            },
            "output_sha256": digest(data),
            "limitations": ["僅以合成資料試用", "圖片無 OCR", "關係、事件及罕見資訊組合須人工檢查"],
            "final_pages_reviewed": False,
        }

    def _check_text(self, index, output, other_text, limit):
        items = [item for item in self.findings if item.page == index]
        removed = [item for item in items if item.decision == "remove"]
        source = self._pages[index]
        primary = normalized(output.text)
        secondary = normalized(other_text)
        original = normalized(source.text)
        failures = []
        removed_terms = Counter(normalized(item.text) for item in removed if item.occurrence is not None)
        for term, count in removed_terms.items():
            _check_time(limit)
            if not term:
                continue
            allowed_count = max(0, original.count(term) - count)
            if primary.count(term) > allowed_count or secondary.count(term) > allowed_count:
                failures.append("已選取移除的文字仍可擷取。")
                break
        output_positions = [(char, entry[1]) for char, entry in zip(output.text, output.chars) if entry is not None]
        replacements = Counter(normalized(item.replacement) for item in removed if item.replacement)
        for replacement, count in replacements.items():
            if secondary.count(replacement) < count:
                failures.append("第二種擷取方式讀不到完整替換文字。")
        for item in removed:
            _check_time(limit)
            # Check painted text at each removal region, including manual text regions.
            # This disambiguates two independently reviewed occurrences of the same term.
            visible = []
            for left, top, right, bottom in item.rects:
                inside = [
                    char for char, (x0, y0, x1, y1) in output_positions
                    if x0 >= left - 0.4 and y0 >= top - 0.4 and x1 <= right + 0.4 and y1 <= bottom + 0.4
                ]
                visible.append("".join(inside))
            if normalized("".join(visible)) != normalized(item.replacement):
                failures.append("移除位置仍可擷取原文，或替換文字未能完整寫入。")
                break
        keep = [item for item in items if item.decision == "keep"]
        for _, span, term in _hits(output):
            if not any(
                normalized(term) in normalized(item.text)
                and any(_overlap(a, b) for a in output.regions(span) for b in item.rects)
                for item in keep
            ):
                failures.append("輸出重新掃描發現未經確認的規則候選。")
                break
        # The plain-text parser can merge unrelated fields. Contextual names are
        # rescanned with positions above, and selected terms are checked in both parsers.
        for term, hits in Counter(normalized(term) for _, _, term in _text_hits(_fold_width(other_text), RULES)).items():
            if hits > sum(term in normalized(item.text) for item in keep):
                failures.append("第二種擷取方式發現未經確認的規則候選。")
                break
        return failures


def save_reviewed(data, report, path, original_path):
    path = _local_path(path)
    original = _local_path(original_path)
    if path.suffix.lower() != ".pdf":
        raise ReviewError("輸出檔名須以 .pdf 結尾。")
    if path == original:
        raise ReviewError("不可覆寫原始文件。")
    if not report.get("final_pages_reviewed"):
        raise ReviewError("尚未完成最終頁面確認。")
    if report.get("output_sha256") != digest(data):
        raise ReviewError("待儲存 PDF 與重新檢查時的內容不同。")
    report_path = path.with_suffix(".report.json")
    payload = json.dumps(report, ensure_ascii=False, indent=2).encode("utf-8")
    created = []
    try:
        with path.open("xb") as pdf_file:
            created.append(path)
            with report_path.open("xb") as report_file:
                created.append(report_path)
                pdf_file.write(data)
                report_file.write(payload)
    except OSError as error:
        for created_path in reversed(created):
            try:
                created_path.unlink(missing_ok=True)
            except OSError:
                pass
        if isinstance(error, FileExistsError):
            raise ReviewError("同名 PDF 或報告已存在，請選擇新的檔名。") from None
        raise ReviewError("無法另存 PDF 與報告。請檢查本機磁碟空間及權限。") from None
    return path, report_path
