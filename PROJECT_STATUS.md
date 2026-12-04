# 專案進度與工作交接

- **專案名稱及用途**　社工文件本機去識別化工具，供臺灣社工在本機掃描、複核並另存 PDF。採規則提示與人工決策，試用和驗收限合成資料。
- **GitHub Repository**　[milkpufftw-arch/de-identification](https://github.com/milkpufftw-arch/de-identification)，預設分支為 `main`。
- **目前開發版本**　程式內部版本 `1.0.0`，對外名稱為 v1.0 Windows x64 候選版。正式 Release 尚未建立。
- **最近一次更新日期**　2026-12-04（臺灣時間）。
- **此份交接的基準**　`fix/pdf-review-navigation` 從原另存及來源中繼資料修正的 [4121815a66a2c002333aca7873d55b1c021f3b91](https://github.com/milkpufftw-arch/de-identification/commit/4121815a66a2c002333aca7873d55b1c021f3b91) 開出。接手時核對最新分支與 PR 的基準及 SHA。

## 專案架構及使用技術

| 位置 | 用途 |
| --- | --- |
| `src/app.py` | PySide6 桌面介面、人工複核、前後預覽及另存流程 |
| `src/engine.py` | PyMuPDF／pypdf PDF 規則掃描、實質移除、結構及輸出檢查 |
| `src/vault.py` | 以 cryptography 的 Scrypt 與 AES-GCM 保存本機加密人物代碼庫 |
| `src/storage.py`、`src/limits.py` | 本機路徑檢查及文件操作的時間、記憶體上限 |
| `tests/`、`samples/synthetic_test.pdf` | Python unittest、Qt 互動測試及合成 PDF |
| `requirements.txt`、`requirements-build.txt` | 鎖定 Python 3.12 執行與 PyInstaller 建置依賴 |
| `scripts/`、`.github/workflows/windows.yml` | Windows x64 候選版打包、解壓啟動、防火牆隔離、SHA-256 與 CI 產物 |
| `docs/` | 建置與發行、驗收、已知限制及授權佐證 |

## 已完成功能

- PDF 本機匯入及頁面檢視，規則式辨識聯絡資訊、證號、地址、日期、帶欄位提示的姓名及其他可能識別線索。
- 全文人工搜尋、區域框選、保留註記、實質移除或代碼替換，以及兩階段逐頁複核。
- PDF 重建與重新掃描、原檔防覆寫、另存輸出 PDF 和無原文的檢核 JSON，以及可選的本機加密人物代碼庫。
- GitHub Actions 已產出 Windows x64 候選 ZIP、對應專案原始碼 ZIP 及 SHA-256，並通過 Windows Server 2022 解壓啟動及 EXE 防火牆封鎖測試。[候選包建置紀錄](https://github.com/milkpufftw-arch/de-identification/actions/runs/45927388837)

## 進行中與最近一次重要開發成果

- **產品**　v1.0 候選包處於 Windows 驗收及發行準備階段。2026-11-27 的本機驗收用合成 PDF 完成匯入、候選決策、預覽與另存，原檔 SHA-256 維持相同。33 項紀錄為 **19 項通過、2 項失敗、12 項未測**。候選包來自 `4df050e343fd7a3cf082f87b9ea39652ff78612e`。[實機逐項紀錄](docs/windows-acceptance-2026-11-27.md)
- **交接**　`docs/project-governance` 分支建立永久開發、保存與交付規範，供專案擁有者經 PR 審閱。[開發規範](AGENTS.md)
- **本次修正**　加入姓名線索、圖片選取標示與定位。因透明遮罩等結構限制無法匯出時，仍可操作適合的搜尋和複核功能。結構匯出檢查維持有效。
- **本次驗證**　Linux 回歸測試 40 項通過、0 項失敗、1 項 Windows 專屬測試跳過。合成 PDF 驗證姓名欄位、同列位置、圖片定位、有透明遮罩時的可見內容複核，以及所有候選完成審核後依然不能繞過匯出限制。
- **前次修正**　另存對話框以本機使用者資料夾為預設選項，來源中繼資料存在旗標採計兩套現有解析器。互動複驗須使用重新建置的 EXE。
- **修正分支驗證**　2026-12-03 在 Linux 執行回歸測試，36 項通過、0 項失敗、1 項 Windows 專屬測試跳過。使用不同啟動目錄驗證 Qt 另存對話框，並用五頁合成 PDF 驗證來源旗標、未輸出原始中繼資料及原檔雜湊不變。
- **交接分支驗證**　2026-12-02 在 Linux 重跑自動測試，33 項通過、0 項失敗、1 項 Windows 專屬測試跳過。GUI 自我測試讀入合成 PDF 共 5 頁、18 筆候選。文件連結及忽略規則檢查通過。
- **證據位置**　歷史 Linux 自動測試、Windows Actions 與本機互動驗收分開記錄。Actions 產物有保存期限，若需重建曾驗收的候選版本，從對應提交依建置指引重建並記錄新產物雜湊。[測試結果](docs/test-results.md) · [建置與發行](docs/build-and-release.md)

## 待開發事項及已知問題

1. **另存預設目的地待複驗**　舊 EXE 曾從受保護的程式資料夾開啟另存對話框。請用新版 EXE 在 Windows 標準帳戶驗證，包含從程式資料夾啟動且可直接另存到本機使用者資料夾的情境。
2. **來源中繼資料旗標待複驗**　舊 EXE 對含作者與標題的合成樣本回傳 `false`，影響報告的來源旗標。使用新版 EXE 匯出同一樣本時，核對旗標為 `true`，再確認輸出 PDF 中繼資料已清除、JSON 僅保留存在旗標。
3. **完整 Windows 驗收**　完成乾淨 Windows 10／11 x64 標準帳戶、斷網與程序網路監測。補驗姓名及機構人工補查、框選、代碼替換、重疊、覆寫防護、例外 PDF、加密代碼庫及重開等未測項目。[Windows 驗收表](docs/windows-acceptance.md)
4. **正式發行準備**　核對實際收錄的 DLL、第三方聲明及對應原始碼。將完整驗收的 ZIP、對應原始碼及雜湊依核准的發行流程保存。[第三方聲明](THIRD_PARTY_NOTICES.md) · [建置與發行](docs/build-and-release.md)

目前處理可抽取文字的 PDF，掃描件無 OCR，Word 及 Excel 功能列在後續階段。候選版的規則和人工複核提供去識別化輔助，正式使用或分享前仍需社工及機構審查。[限制與個資處理](docs/limitations.md)

## 外部服務、環境變數與部署

- 桌面程式在本機執行。無 AI 或模型服務、外部 API、登入、資料庫與正式網站。
- GitHub 保存程式、PR、CI 和發行紀錄。開發與建置安裝鎖定的 Python 套件時使用套件來源。GitHub 開發權限應用已核准的 GitHub 連線取得。
- 桌面程式無必要環境變數。開發測試可使用 `PYTHONPATH` 匯入 `src/` 及 `QT_QPA_PLATFORM` 執行無顯示測試。範本是選用的開發者參考。[環境變數範本](.env.example)
- 發行方式為 Windows x64 免安裝 ZIP。正式檔案及雜湊待驗收後發布至 GitHub Releases。[候選版及發行方式](README.md) · [正式發行位置](https://github.com/milkpufftw-arch/de-identification/releases)

## 重新安裝、測試及建置

在新環境先取得 GitHub checkout，依 [AGENTS.md](AGENTS.md) 核對遠端分支及 SHA，從專案根目錄執行。使用 Python 3.12，且只使用 `samples/synthetic_test.pdf` 或完全合成資料。

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
QT_QPA_PLATFORM=offscreen PYTHONPATH=src .venv/bin/python -m unittest discover -s tests -v
QT_QPA_PLATFORM=offscreen .venv/bin/python src/app.py --self-test samples/synthetic_test.pdf "$(mktemp -d)"
```

Linux 自我測試的合成樣本應顯示 5 頁、20 筆候選。確認測試的結束碼為 0，並檢查輸出目錄的 `result.json`。Windows 開發、打包及防火牆測試請參考 [建置與發行](docs/build-and-release.md)。

## 下一階段建議

使用新候選 ZIP 及合成 PDF，在 Windows 實機複驗姓名候選、圖片定位，以及有特殊結構時的複核操作與匯出限制。再對照實機清單完成前次另存與來源旗標等剩餘驗收。將提交、測試條件、結果和產物雜湊更新到本文件及驗收紀錄。
