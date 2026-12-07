# v1.1.0 批次複核候選版驗證紀錄

日期：2026-12-07（臺灣時間）。本次僅使用附帶的合成 PDF 與程式產生的合成測試資料。未匯入、測試或上傳真實個案文件；使用者的截圖只用來理解功能需求。

## 本次完成與保存位置

候選清單支援 Ctrl／Shift 多選、全選及取消選取，並顯示選取筆數與跨頁數。下方移除／替換、保留並註記及改回待審按鈕會套用全部選取項目。替換文字或理由在同批共用；整批先驗證，失敗時所有選取項目維持原狀。人物代碼仍限單選，原有頁面複核與結構匯出限制繼續有效。

- 儲存庫：[milkpufftw-arch/de-identification](https://github.com/milkpufftw-arch/de-identification)
- 開發分支：[feat/batch-candidate-review](https://github.com/milkpufftw-arch/de-identification/tree/feat/batch-candidate-review)
- 受測程式提交：[a8b481fc124faf640a29ca083682832505a165a1](https://github.com/milkpufftw-arch/de-identification/commit/a8b481fc124faf640a29ca083682832505a165a1)
- 公開基準：`fix/pdf-review-navigation` 的 `31b53c936f5f0369d855ffd6f5ba68d49b958d9f`，一併保存先前本機預覽清晰度修改。
- 審閱：[PR #4](https://github.com/milkpufftw-arch/de-identification/pull/4)，尚未合併至 `main`。
- 建置：[Windows Actions run 47743607751](https://github.com/milkpufftw-arch/de-identification/actions/runs/47743607751)，測試及候選包建置成功。
- 產物：`Windows-x64-portable-candidate`，artifact ID `16027296086`。Actions 產物預計保留至 2026-12-21；正式 Release 尚未建立。逾期可依受測提交及[建置指引](build-and-release.md)重建，重建產物須重新記錄雜湊。

程式、測試、打包版本、README、CHANGELOG 與 PROJECT_STATUS 已更新。驗證文件可在建置後補記，候選 ZIP 對應的受測程式仍以上述 SHA 為準。

## 逐項驗證

| 項目 | 結果 | 實際範圍 |
| --- | --- | --- |
| Windows 完整自動測試 | 通過 | 共 61 項：60 通過、1 項 Linux 專用測試跳過、0 失敗。新增 6 項引擎及 6 項 GUI 測試。 |
| Ctrl／Shift、全選與取消選取 | 通過 | Qt 自動互動測試涵蓋多選及選取保持；離屏中文介面檢查選取計數、共用欄位與按鈕邊界。 |
| 批次移除／替換、保留、待審 | 通過 | 合成候選驗證共用理由、共用替換、混合既存值、多頁狀態及不影響未選項目。 |
| 批次失敗時維持原狀 | 通過 | 重疊、理由、替換文字等錯誤均先驗證；決策及逐頁確認不會部分變更。 |
| 跨頁與原有匯出限制 | 通過 | 成功變更只撤銷受影響頁確認；受限結構 PDF 不因批次複核而取得匯出權限。 |
| 合成輸出 PDF／JSON 與原檔防覆寫 | 通過 | GUI 自動測試完成批次替換與另存，檢查輸出及原檔雜湊。此為自動測試，並非完整原生視窗人工另存驗收。 |
| Windows x64 打包 | 通過 | CI 建立 Windows ZIP、對應原始碼 ZIP 與 SHA256SUMS.txt。 |
| 解壓後 EXE 自測 | 通過 | CI、解壓位置及桌面安裝位置均成功；本機以非管理員權杖執行，結束碼 0，版本 1.1.0、5 頁、20 筆候選，`batch_review_controls` 為 `true`。本機採離屏模式。 |
| 防火牆封鎖下 EXE 自測 | 通過 | GitHub Windows runner 封鎖 EXE 網路後執行自測成功；不能等同完整程序網路監測。 |
| ZIP SHA-256 | 通過 | 外層下載 ZIP 與同次產物資料一致，兩個內層 ZIP 與 SHA256SUMS.txt 一致。 |
| 完整解壓 | 通過 | 256 個檔案逐一以大小及 SHA-256 對照 Windows ZIP 內容，均相符。 |
| 附帶合成 PDF 原檔不變 | 通過 | 本機 EXE 自測前後 SHA-256 均為下表所列值。 |
| 本機原生視窗互動 | 未測 | 自動操作工具未列出本次啟動的新版視窗，未進行可見視窗操作；只關閉本次啟動的空白測試程序，未操作使用者的既有文件視窗。 |
| 桌面安裝與捷徑切換 | 通過 | 以獨立 1.1.0 資料夾放置完整程式，256 個檔案逐一核對 SHA-256 相符。先備份舊捷徑，再切換並回讀新版 EXE 目標及專案根工作目錄，既有合成測試輸出 PDF、JSON 雜湊維持不變。 |
| Windows 10／11 乾淨標準帳戶完整人工驗收 | 未測 | 本次 CI 與離屏測試不代替乾淨環境、兩階段逐頁人工確認、完整預覽與另存、加密代碼庫及重開測試。 |

受限本機最初完整套件為 59 通過、1 跳過、1 既有 ACL 子案例失敗，原因是測試環境未實際拒絕寫入。未修改或跳過原斷言，該案例及完整套件隨後在真實 Windows CI 通過。這與程式批次功能的 12 項新增測試結果分開記錄。

## SHA-256

| 檔案 | SHA-256 |
| --- | --- |
| `Windows-x64-portable-candidate` 外層下載 ZIP | `2aae775f6e7bfef45f52a79cbf6d3e1fe0c9c168200ec8db6377670d9c652e74` |
| `SocialWorkPrivacyTool-Windows-x64-v1.1.0-test.zip` | `12fe185f3bb8c4ff60f92fbec3be800f19970984a2e5b81cde33264971240bb6` |
| `SocialWorkPrivacyTool-Source-v1.1.0.zip` | `3ff4345745a5e37640d21651797e178471be98163293a3c7740df385e4a14186` |
| `SocialWorkPrivacyTool.exe` | `8b1581903560bfa129ee6194ff35b25246036842da973d550a3c9050010872dc` |
| `samples/synthetic_test.pdf` | `8278d928e64d0e347996fe32ef92bcda65fdfd0be5ce0c4a7388cd755665d9b2` |

## 已知限制與後續

批次處理會共用同一段替換文字或保留理由。不同人物需要不同代碼時，應分批選取；多選時不開放單人人物代碼取得。掃描件仍無 OCR，圖片內文字與間接識別組合仍須人工檢查。文件原本不能匯出時，批次決策不會解除限制。

桌面安裝及捷徑切換完成；非管理員權杖的安裝位置離屏自測通過，可見原生視窗互動仍未測。完整 Windows 人工驗收、第三方元件發行檢查、擁有者 PR 審閱與正式 Release 仍未完成。後續依 [Windows 驗收表](windows-acceptance.md) 補驗，不將本次自測通過當成匿名保證。
