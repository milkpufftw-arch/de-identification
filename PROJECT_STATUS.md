# 專案進度與工作交接

- **專案名稱及用途**　社工文件本機去識別化工具，供臺灣社工在本機掃描、複核並另存 PDF。採規則提示與人工決策，試用和驗收限合成資料。
- **GitHub Repository**　[milkpufftw-arch/de-identification](https://github.com/milkpufftw-arch/de-identification)，預設分支為 `main`。
- **目前開發版本**　程式內部版本 `1.2.0`，對外名稱為 v1.2.0 Windows x64 候選版。正式 Release 尚未建立。
- **最近一次更新日期**　2026-12-08（臺灣時間）。
- **此份交接的基準**　`feat/pdf-image-export` 從 `main` 的 [d65c83502caadc0d335a4c5ba6d260a1ad033816](https://github.com/milkpufftw-arch/de-identification/commit/d65c83502caadc0d335a4c5ba6d260a1ad033816) 開出，接續 [PR #5](https://github.com/milkpufftw-arch/de-identification/pull/5) 合併的 PDF 匯入及輸出上限調整。接手時重新核對遠端分支及 SHA。
- **v1.1.0 歷史驗證基準**　[feat/batch-candidate-review](https://github.com/milkpufftw-arch/de-identification/tree/feat/batch-candidate-review) 的受測程式為 [a8b481fc124faf640a29ca083682832505a165a1](https://github.com/milkpufftw-arch/de-identification/commit/a8b481fc124faf640a29ca083682832505a165a1)，後續經 [PR #4](https://github.com/milkpufftw-arch/de-identification/pull/4) 合併至 `main`。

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
- GitHub Actions 已產出 v1.1.0 Windows x64 候選 ZIP、對應專案原始碼 ZIP 及 SHA-256，並通過 Windows Server 2022 解壓啟動及 EXE 防火牆封鎖測試。[v1.1.0 候選包建置紀錄](https://github.com/milkpufftw-arch/de-identification/actions/runs/47743607751)

## v1.2.0 圖片型 PDF 匯出

- **本次調整**　從原始 PDF 匯入。僅在一般匯出因符合條件的遮罩、隱藏文字、掃描頁或文字擷取問題受阻時，提供使用者選擇的圖片型 PDF 匯出。
- **處理方式**　把頁面渲染為 144 DPI 不透明圖片，將框選區域的像素移除後建立新 PDF。沿用原始與輸出畫面對照、逐頁複核及另存流程。原檔保持唯讀，輸出頁面無可選取或搜尋的文字，功能不含 OCR 或代碼替換。
- **匯出限制**　加密、損毀、互動結構、圖層、頁面幾何異常及資源超限等情況仍會阻擋。PDF 匯入與輸出上限各為 80 MiB，匯入上限為 120 頁。
- **驗證**　Linux 回歸測試 73 項通過，1 項 Windows 專屬測試跳過。合成樣本已驗證透明圖片與隱藏文字、掃描頁、文字筆畫與框選像素移除、兩階段複核、來源雜湊及結構阻擋。另以合成 A4 文件驗證 120 頁圖片型匯出。Windows 候選包建置結果請核對本分支對應的 Actions，Windows 10／11 實機操作尚待驗收。[Windows 建置紀錄](https://github.com/milkpufftw-arch/de-identification/actions/workflows/windows.yml)

## v1.1.1 PDF 容量與頁數上限歷史紀錄

- **v1.1.1 調整**　PDF 匯入與輸出上限各為 80 MiB，匯入頁數上限為 120 頁。頁面尺寸、文字、圖像像素、PDF 物件數、候選數、處理時間與程序記憶體各有上限，既有文件結構及匯出檢查繼續適用。
- **驗證**　Linux 自動測試 63 項通過、1 項 Windows 專屬測試跳過。驗證 80 MiB 匯入及輸出、120 頁匯入及超限拒絕，另以同一份 80 MiB、120 頁的合成檔驗證匯入與 120 頁輸出。GUI 自我測試顯示 1.1.1、5 頁、20 筆候選及批次操作通過。[Windows 建置紀錄](https://github.com/milkpufftw-arch/de-identification/actions/workflows/windows.yml)

## v1.1.0 批次複核歷史紀錄

- **候選批次處理**　清單改為多選，支援 Ctrl／Shift、全選、取消選取與選取計數。既有三個決策按鈕可套用所有選取項目；同一替換文字或保留理由會共用。單人人物代碼功能限制單選。跨頁批次只撤銷受影響頁的全文確認，結構匯出限制維持有效。
- **批次一致性**　`Session.decide_many` 在變更前檢查整批，包含與既有移除範圍及同批項目的重疊。任何驗證失敗都保留原有決策、原因、替換文字與逐頁確認狀態。單筆操作共用同一驗證路徑。
- **本次測試**　新增 6 項引擎與 6 項 GUI 回歸測試，均通過。完整 61 項在 GitHub Windows runner 執行，60 通過、1 項 Linux 專用測試跳過、0 失敗。受限本機先前有 1 項既有 ACL 子案例因未實際拒絕寫入而失敗，原斷言保留；該案例已在真實 Windows CI 通過。CI 建置、解壓 EXE 自測與防火牆封鎖下的 EXE 自測均成功。所有測試限程式產生或附帶的合成資料。[驗證範圍](docs/batch-review-2026-12-07.md)
- **本次產物核對**　下載同次 CI 產物，核對外層 ZIP 與 `SHA256SUMS.txt` 中兩個內層 ZIP 的 SHA-256。完整解壓後 256 個檔案逐一核對大小與 SHA-256 均相符。本機解壓及桌面安裝位置的 EXE 離屏自測結束碼皆為 0；安裝位置自測以非管理員權杖執行，顯示版本 1.1.0、5 頁、20 筆候選、批次控制通過，附帶合成 PDF 雜湊不變。
- **交付狀態**　README、CHANGELOG、引擎、介面、測試與 Windows 打包版本已更新至 1.1.0；程式及 PR 已保存於 GitHub。本機以獨立 1.1.0 版本資料夾放置完整 256 個檔案，逐一核對 SHA-256 相符；桌面捷徑已備份並切換，回讀目標及工作目錄正確。既有合成測試輸出 PDF、JSON 雜湊維持不變。自動操作工具未列出本次啟動的新版可見視窗，原生互動複驗標記未測，不將此階段視為正式發行或完整 Windows 人工驗收。

## v1.0 候選版及修正的歷史紀錄

- **預覽清晰度修正**　Windows 本機候選包匯入合成 PDF 後，窄欄位的強制符合寬度使文字難以閱讀。主頁與前後比對新增 50%～400% 縮放、預設 125% 與符合寬度；倍率變更依螢幕密度重新點陣化，並保持候選定位與手動框選的 PDF 座標。
- **本次 Windows 離屏驗證**　新增 8 項縮放、座標、DPI 切換與按鈕邊界回歸測試；先確認未修正時測試失敗。最終完整執行 49 項，48 項通過、0 項失敗、1 項 Linux 專用測試跳過。受限執行環境無法正確施加 ACL 拒寫規則，該既有測試及完整套件改在受限環境外重跑後通過。PyInstaller Windows x64 建置成功，ZIP 解壓後 EXE 自測結束碼 0，載入 5 頁、20 筆候選。自測只涵蓋匯入與部分桌面控制，不代表完整人工匯出驗收。
- **本次清晰度實機複驗**　關閉原候選程式後，從新 ZIP 的獨立解壓位置開啟修正版。Windows 原生介面與中文字型正常；匯入附帶合成 PDF，以 125% 查看第 1～4 頁，切頁保留倍率；第 4 頁可放大至 150%，文字清晰可讀。完整人工預覽／另存仍待續，不能列為全項驗收完成。原合成 PDF SHA-256 維持 `8278d928e64d0e347996fe32ef92bcda65fdfd0be5ce0c4a7388cd755665d9b2`。
- **本次本機候選產物**　Windows ZIP `SocialWorkPrivacyTool-Windows-x64-v1.0-test.zip` SHA-256：`bef3d7399e255926315c47336d0b85e834844bf38a2f42064cc94c0ae1871b86`；原始碼 ZIP SHA-256：`ab79dc2708d83d59406f4c01335ede23a303e919c9048d2e9ccd6439e5900caf`。這是本機修正版候選，尚未發布正式 Release。管理交接文件在打包後補記本段驗證結果。
- **本次實機狀態**　原候選包 Actions run `47234954089` 的外層與內層 SHA-256 核對相符，附帶 PDF 顯示 5 頁、20 筆候選。已驗證姓名及圖片定位與候選跨頁；因使用者發現預覽不清晰而中止該次驗收。原候選包的全頁預覽／另存尚未完成，不應列為完整通過。舊版資料夾、原始 PDF、既有輸出報告及代碼庫未清理。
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

一般匯出處理可擷取文字的 PDF。符合條件的原始 PDF 可選擇圖片型匯出。掃描件無 OCR，Word 及 Excel 功能列在後續階段。候選版的規則和人工複核提供去識別化輔助，正式使用或分享前仍需社工及機構審查。[限制與個資處理](docs/limitations.md)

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

以合成 PDF 驗證圖片型匯出的適用條件、框選像素移除、一般匯出及禁止匯出情境。使用新候選 ZIP 在 Windows 實機複驗逐頁操作、前後比對及另存。再對照實機清單完成前次另存與來源旗標等剩餘驗收。將提交、測試條件、結果和產物雜湊更新到本文件及驗收紀錄。
