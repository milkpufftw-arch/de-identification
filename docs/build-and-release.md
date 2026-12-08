# 開發、建置與發行

## 開發與測試

保留 v0.2.3 的 `app.py`、`engine.py` 與 `vault.py` 結構，分別管理桌面介面、PDF 掃描與輸出、加密代碼庫。新版本集中在 `src/`，自動測試在 `tests/`，虛構樣本在 `samples/`。

Windows 開發使用 Python 3.12 x64，請確認 `python.exe` 可從 PATH 取得。從專案根目錄執行下列命令。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:PYTHONPATH = "$PWD/src"
$env:QT_QPA_PLATFORM = 'offscreen'
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
Remove-Item Env:QT_QPA_PLATFORM
.\.venv\Scripts\python.exe src/app.py
```

## Windows 免安裝候選包

在 Windows x64 開發機上執行。建立 Python 虛擬環境和取得建置依賴由維護者完成。PyInstaller 採一個資料夾的配置，發行包內須保留 `SocialWorkPrivacyTool.exe` 及同層的整個 `_internal` 目錄。

```powershell
.\scripts\build-windows.ps1
```

預設建置輸出到 `artifacts/`。以 v1.2.0 為例，產生 `SocialWorkPrivacyTool-Windows-x64-v1.2.0-test.zip`、`SocialWorkPrivacyTool-Source-v1.2.0.zip` 與 `SHA256SUMS.txt`。如已有輸出目錄，使用 `-OutputDirectory` 指定新目錄。用建置產出的 ZIP 可重跑解壓啟動與合成 PDF 的圖片型匯出測試。

```powershell
.\scripts\smoke-windows.ps1 -Zip .\artifacts\SocialWorkPrivacyTool-Windows-x64-v1.2.0-test.zip
```

在有管理員權限的測試機可加上 `-Isolated`，暫時對受測 EXE 套用防火牆阻擋規則。完整驗收還須做 [Windows 實機驗收表](windows-acceptance.md) 的標準帳戶、切斷網路、網路監測及人工輸出驗證。

## 準備正式發行

1. 在乾淨 Windows 10 和 Windows 11 x64 執行驗收，逐項記錄實測結果及 ZIP 雜湊。確認 GitHub Actions 建置成功，並以相同下載檔完成驗收。
2. 依 [第三方聲明](../THIRD_PARTY_NOTICES.md) 比對 Windows 套件內的執行檔、DLL、Qt 外掛、Python 及內含函式庫。準備對應原始碼、授權全文、實際版權、第三方聲明、必要組建腳本，並在解壓後的副本驗證相容 Qt DLL 可以更換。合規資料夾應含 `Corresponding-Source.zip`、`SOURCE-MANIFEST.md` 及收錄實際授權與第三方聲明的 `licenses/` 資料夾。清冊逐項記錄二進位組件版本、對應原始碼封存檔與雜湊、著作權及授權資料的位置、改動與重建方式，再以 `-Release -ComplianceBundle` 參數指定該資料夾進行正式打包。
3. 針對正式 ZIP 再做一次解壓驗證並核對腳本產出的 SHA-256。記錄版號、建置用 Git 提交、Python 修訂版、Windows 版本、依賴版本與 ZIP 雜湊。
4. 在 GitHub 比對對應的 Git 提交，建立同版標籤及 Releases 草稿。上傳 `SocialWorkPrivacyTool-Windows-x64-v1.0.zip`、`SocialWorkPrivacyTool-Source-v1.0.zip`、`Corresponding-Source.zip`、`SOURCE-MANIFEST.md` 與 `SHA256SUMS.txt`，並提供實際組建的第三方授權資料。貼上 [發行說明](release-notes-v1.0.md) 及實測結果，檢查下載權限和雜湊後發布。
5. 提供同仁 Releases 下載頁。若需簽章，請先完成簽章，再封裝及驗證最終的 ZIP，並重新公布 SHA-256。

建置和封裝只可使用專案檔與合成資料。請在發行前檢查包內沒有實際個案、代碼庫、密碼、使用者檔名、機構資料、開發機設定、虛擬環境或由測試衍生的暫存原文。
