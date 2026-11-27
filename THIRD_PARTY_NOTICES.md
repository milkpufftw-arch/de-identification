# 第三方聲明

專案採 GNU Affero General Public License v3，全文在 `LICENSE`。下列版本來自專案鎖定套件與開發環境的套件中繼資料。Windows 分發版本以建置產出的元件清冊及實際檔案為準。原著作權、授權與聲明須隨分發內容保留。

| 元件 | 版本或來源 | 授權與分發資料 |
| --- | --- | --- |
| PyMuPDF 與內含 MuPDF | PyMuPDF 1.28.2，Linux wheel 的 MuPDF 為 1.28.2 | GNU AGPLv3 或 Artifex 商業授權。本專案採 AGPLv3。提供兩者對應原始碼、建置資料及內嵌元件聲明。[PyMuPDF](https://github.com/pymupdf/PyMuPDF) · [MuPDF](https://github.com/ArtifexSoftware/mupdf) |
| PySide6 Essentials、shiboken6 | 6.12.0 | wheel 列 LGPLv3、GPLv2 或 GPLv3 選項。本專案預定以 LGPLv3 散布適用的動態程式庫。提供兩者對應原始碼及修改（如有）。[Qt for Python](https://code.qt.io/cgit/pyside/pyside-setup.git/) |
| Qt 與 Qt 外掛 | Linux Qt 為 6.12.0。Windows 依實際 DLL 清冊 | 逐項核對 LGPLv3 可用性、外掛及內嵌元件條款。隨附 Qt 對應原始碼、授權文本、第三方聲明及相容更換指引。[Qt 開源義務](https://www.qt.io/licensing/open-source-lgpl-obligations) · [Qt 原始碼](https://download.qt.io/official_releases/qt/) |
| pypdf | 6.20.1 | BSD 3-Clause。保留 wheel 中的授權與版權。[pypdf](https://github.com/py-pdf/pypdf) |
| cryptography 與 OpenSSL | cryptography 50.0.2。Linux wheel 的 SBOM 顯示 OpenSSL 4.0.3 | cryptography 為 Apache 2.0 或 BSD 3-Clause。OpenSSL 4.0.3 採 Apache 2.0。Windows wheel 的版本與內含元件依實際 SBOM 核對並附聲明。[cryptography](https://github.com/pyca/cryptography) · [OpenSSL](https://github.com/openssl/openssl) |
| cffi 與 pycparser | cffi 2.1.1、pycparser 3.12 | cffi 的 wheel 標示 MIT No Attribution，pycparser 採 BSD 3-Clause。另核對內嵌 libffi 與其聲明。[cffi](https://github.com/python-cffi/cffi) · [pycparser](https://github.com/eliben/pycparser) |
| CPython 與內含程式庫 | Python 3.12 x64，依建置清冊的實際修訂版 | 保留 Python 授權全集及實際內含第三方聲明，包括供應商的再散布條件。[Python 授權](https://docs.python.org/3.12/license.html) |
| PyInstaller | 6.22.3 | GPLv2 或更新版本，並有 bootloader 散布例外。保留 `COPYING.txt`、其例外與所散布的 bootloader 來源對應資料。[PyInstaller](https://pyinstaller.org/en/stable/license.html) |
| 建置相依 | pyinstaller-hooks-contrib、altgraph、packaging、setuptools、pefile、pywin32-ctypes | 以 Windows 建置清冊確認是否有元件被放入免安裝包。hooks 依檔案類型使用 GPLv2 或更新版本或 Apache 2.0，altgraph 及 setuptools 為 MIT，packaging 為 Apache 2.0 或 BSD 2-Clause。pefile 標示 MIT，pywin32-ctypes 標示 BSD 3-Clause。保留實際收錄項目的版權與授權。 |

`docs/licenses/` 提供 GNU GPLv3、GNU LGPLv3、MuPDF 1.28.2 使用的 AGPLv3，以及 Linux 開發環境已查核的 OpenSSL 4.0.3 授權。Windows 發行前以包內實際版本為準，補齊該版本授權全文、著作權聲明與元件清冊。Windows C/C++ 執行庫、Qt 內含函式庫，以及 OpenSSL 或 MuPDF 靜態編入的元件，均須逐項查核。

## 對應原始碼與程式庫更換

- 公開發行時，從同一個 Releases 版本提供可免費下載的對應原始碼。包括本專案、實際搭配散布的 AGPL/LGPL 元件、修改（如有）及重建所需腳本、版本與指示。保存對應來源封存檔、來源版本及雜湊。以實際套件來源及建置方式查核對應的二進位組建。
- Qt 與 PySide6/Shiboken 隨 Windows 套件以分開的 DLL 提供。使用者應可更換與其介面、架構及組建版本相容的動態程式庫。以解壓後的副本更換實際清冊所列 DLL 及相關外掛，再測試程式啟動與 PDF 匯入。散布條款需保留為除錯及修改而進行的逆向工程權利。
- 若實際 Qt 外掛或嵌入元件的條款無法滿足，先排除未使用元件，再重新打包及測試。無法完成 PyMuPDF 的 AGPL 對應原始碼義務時，可評估取得 Artifex 商業授權，或改用授權條款可滿足且能真正移除 PDF 內容的元件。Qt 條款有未解事項時可洽詢商業授權。每項替代方案仍需重新查核授權及驗證行為。

更完整的發行檢核見 [開發、建置與發行](docs/build-and-release.md)。
