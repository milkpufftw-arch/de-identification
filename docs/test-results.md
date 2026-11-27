# v1.0 自動與實機驗證結果

測試日期為 2026-11-27（臺灣時間）。Linux 自動測試使用 Linux x86_64、Python 3.12.14 與鎖定的依賴版本；GitHub Actions 與本機 Windows 互動驗收分開記錄。所有輸入均為合成資料。

| 驗證 | 結果 | 證據 |
| --- | --- | --- |
| Linux 自動測試 | 通過 33、失敗 0、跳過 1 | 21 項 PDF 引擎、3 項 Qt 介面、6 項加密代碼庫及 3 項 Linux 適用的程序限制測試通過。跳過的項目為 Windows Job Object 記憶體限制。 |
| 合成 PDF 匯出及檔案複驗 | 通過 | 五頁、18 筆候選全部處理後另存。PyMuPDF 與 pypdf 皆可重新開啟，複驗附件、連結、註解和中繼資料，核對原檔雜湊不變及報告雜湊與輸出檔相符。 |
| 真正移除與匯出防護 | 通過 | 測試確認文字不可再擷取，手動區域會移除實際像素，保留圖像也會重新編碼。未完成審核、候選重疊、替換放不下、原檔變動或結構不支援時，均有阻擋測試。 |
| Linux 封裝程式在網路系統呼叫遭拒時啟動 | 通過 | PyInstaller 封裝在核心 seccomp 規則下啟動。對照連線能力檢查被系統拒絕。程式正常結束，讀入五頁、顯示 18 筆候選。以 strace 監看，除受控對照外，未觀察到程式的 socket、connect 等網路系統呼叫。 |
| Windows x64 建置前檢查 | 通過 | 取得 Python 3.12 x64 對應套件，檢查兩支 PowerShell 腳本的語法及 Linux 上的作業系統檢查。 |
| Windows Server 2022 GitHub Actions | 通過 | GitHub 從 `4df050e` 建置 Windows x64 候選 ZIP，執行自動測試，從 ZIP 解壓後啟動 EXE 匯入合成 PDF，並上傳附 SHA-256 的候選包。[建置結果](https://github.com/milkpufftw-arch/de-identification/actions/runs/45927388837#artifacts) |
| Windows Server 2022 防火牆隔離 | 通過 | 在有效的防火牆入站及出站封鎖規則下，從解壓後的候選資料夾啟動 EXE 並完成合成 PDF 測試。[防火牆與建置步驟](https://github.com/milkpufftw-arch/de-identification/actions/runs/45927388837/job/140271821849) |
| Windows x64 本機互動流程 | 通過（限本次範圍） | 既有 Windows Professional x64 環境，登錄版本 25H2、組建 26200.9974。候選 ZIP 雜湊、255 檔完整解壓、EXE 一般啟動、合成 PDF 匯入、18 筆候選決策、兩階段逐頁確認、預覽與另存均完成；原檔雜湊不變，輸出雜湊符合 JSON。此項未證明標準帳戶及乾淨環境。[逐項紀錄](windows-acceptance-2026-11-27.md) |
| Windows 本機驗收已知問題 | 失敗 2 項 | 另存對話框可預設至受保護的程式資料夾；改存桌面後成功。JSON 的來源中繼資料存在旗標與兩種獨立解析器結果不一致，輸出清理本身通過。候選包程式尚未修正這兩項。 |
| Windows 10／11 完整發行驗收 | 未測／未完成 | 本機逐項紀錄共 19 通過、2 失敗、12 未測。仍須補驗標準帳戶與未提升權杖、乾淨環境、斷網、完整程序網路事件、人工姓名補查、框選、代碼替換、重疊、覆寫防護、例外 PDF、代碼庫與重開等項目；亦未新增 Windows Job Object 實機測試。先前 Actions 防火牆隔離結果維持獨立紀錄。 |
| 正式 Windows ZIP、第三方對應原始碼審查、GitHub Releases | 未完成 | 須完成 Windows 實機驗收、核對執行檔實際收錄的 DLL 與第三方聲明，才能提供正式 ZIP 及其 SHA-256。 |

在 Linux 重現單元及 Qt 測試時，從專案根目錄使用已裝好 `requirements.txt` 的 Python 3.12。

```bash
QT_QPA_PLATFORM=offscreen PYTHONPATH=src python -m unittest discover -s tests -v
```

[Windows 實機驗收表](windows-acceptance.md) · [2026-11-27 逐項實機紀錄](windows-acceptance-2026-11-27.md) · [漏判與誤判紀錄](detection-record.md) · [限制與個資處理](limitations.md)
