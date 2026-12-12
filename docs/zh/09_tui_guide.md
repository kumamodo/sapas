# 09 TUI 儀表板操作與視覺說明書

> **適用對象**：產線操作員、測試工程師、設備整合工程師  
> **介面版本**：Sapas TUI Dashboard v0.1.0+

---

## 1. 介面佈局概述

Sapas TUI 儀表板採用三層垂直式佈局，搭配左右分割的主體內容區，將測試過程中所有關鍵資訊整合在單一終端機畫面中，讓操作員無需切換視窗即可掌握完整的測試狀態。

![Sapas TUI 儀表板截圖](../images/tui_screenshot.png)

### 1.1 標題列（Header）

| 元素 | 說明 |
|------|------|
| **Sapas TUI Tester** | 應用程式名稱 |
| **)) Cycle N/N ((** | 目前執行迴圈數 / 總迴圈數（如 `Cycle 1/1`） |
| **HH:MM:SS** | 系統時鐘（24 小時制），顯示於右上角 |

---

### 1.2 頂部狀態看板（Top Status Bar）

頂部分為四個獨立區塊：

#### 📌 Information（資訊欄）
位於左側，顯示目前工位的靜態環境資訊：

| 欄位 | 說明 |
|------|------|
| `Project` | 目前執行的專案名稱 |
| `Station` | 目前使用的測試工位名稱與執行中的流程檔（格式：`工位名稱 ▸ 流程檔名.flow`） |
| `Script` | 測試腳本版本號 |

#### 📌 Error Code（結果狀態）
顯示目前測試的整體判定結果，顏色會隨狀態即時變化（詳見第 2 節）。

#### 📌 Elapsed Time（已耗時）
顯示自測試啟動後的累計秒數（格式：`HH:MM:SS.ss`），用於估算測試進度。

#### 📌 Serial Number + Start（序號輸入與啟動控制）
- **Serial Number 輸入框**：操作員輸入或掃碼待測品序號的欄位，聚焦時顯示黃色外框。
- **Start 按鈕**：輸入序號後，按下 `Enter` 或點擊此按鈕啟動測試流程。

---

### 1.3 主體內容區（Main Body）

主體採用左右分割設計：

#### 左側：Items（測試項目清單）

以斑馬紋格式列出目前工位設定的所有測試項目，包含：

| 欄位 | 說明 |
|------|------|
| `Items` | 測試項目編號與腳本名稱（如 `[01] get_os_name.py`） |
| `Status` | 目前執行狀態（PENDING / RUNNING / PASS / FAIL / SKIP） |

> 測試進行時，RUNNING 中的項目會**自動捲動**至可視範圍內，無需手動操作。

#### 右側：Live Log（即時執行記錄）

以滾動式文字顯示測試引擎的原始輸出，包含：

- `[ ITEM ]`：測試項目邊界分隔線
- `[ RUNNER ]`：測試框架狀態訊息（如快照匯出、資源釋放）
- `[ USER ]`：測試腳本中的 `sapas.info()` 業務訊息
- `[ PRINT ]`：使用者腳本 `print()` 原始輸出
- `[ WARN ]`：非嚴重性警告訊息（黃色顯示）
- `[ ERROR ]`：嚴重性錯誤訊息（紅色顯示）

測試完成後，中央會出現**結果 Banner**（詳見第 2 節），醒目顯示最終判定結果。

---

### 1.4 底列（Footer）

| 區域 | 說明 |
|------|------|
| **左側快捷鍵** | 列出目前可用的鍵盤快捷鍵（如 `^q Quit`、`f2 Serial Number`） |
| **中央狀態列** | 顯示 **SHOPFLOOR ONLINE** 或 **SHOPFLOOR OFFLINE** 連線狀態 |

> ⚠️ **注意**：當 Shopfloor 離線時，底列文字呈紅色，且整個儀表板**外框會變為紅色**，提醒操作員工廠系統目前無法上傳測試結果。

---

## 2. 狀態燈號與視覺語意

### 2.1 測試項目狀態（Items 欄位）

| 狀態標籤 | 顏色 | 意義 | 產線操作指引 |
|----------|------|------|-------------|
| `PENDING` | 灰白色 | 等待執行中，尚未開始 | 正常等待，無需操作 |
| `RUNNING` | 黃色（閃動） | 目前正在執行此步驟 | 請勿移動待測品，勿強制中斷 |
| `✓ PASS` | 亮綠色 | 此步驟測試通過 | 正常，繼續等待 |
| `✗ FAIL` | 紅色 | 此步驟測試失敗 | 測試終止後，依失敗項目判斷維修方向 |
| `- SKIP` | 藍灰色 | 此步驟被跳過（非錯誤） | 正常，通常為條件性跳過或前序失敗導致 |

---

### 2.2 Error Code 整體結果

| 顯示文字 | 顏色 | 意義 | 產線操作指引 |
|----------|------|------|-------------|
| `PASS` | 🟢 亮綠色 | 所有測試步驟均通過 | 貼上 PASS 標籤，放行至下一工站 |
| `CHECK` | 🟡 黃色 | 部分項目需人工確認 | 呼叫測試工程師確認，**不可自行放行** |
| `FAIL` | 🔴 紅色 | 測試失敗，至少一個步驟未通過 | 隔離待測品，依 FAIL 項目填寫不良報告 |

---

### 2.3 Live Log 顏色語意

| 標籤 | 顏色 | 意義 |
|------|------|------|
| `[ USER ]` | 青綠色 | 測試腳本中 `sapas.info()` 的業務資訊 |
| `[ PRINT ]` | 預設前景色 | 測試腳本中 `print()` 的原始輸出 |
| `[ ACTION ]` | 紫灰色 | 流程/動作層級訊息 |
| `[ WARN ]` | 🟡 黃色 | 非嚴重性警告，測試繼續執行 |
| `[ ERROR ]` | 🔴 紅色 | 嚴重性錯誤，可能導致後續步驟失敗 |
| `[ RUNNER ]` | 灰藍色 | 測試引擎框架訊息（快照、資源管理） |
| `[ ITEM ]` | 藍白色 | 測試項目邊界分隔線 |
| `[ DELAY ]` | 預設前景色 / 青色標記 | 延遲計時器倒數訊息 |

---

### 2.4 結果 Banner（測試完成後顯示）

測試完成後，Live Log 頂部會出現一個大型 Banner，以邊框顏色與文字雙重提示最終結果：

![PASS Result Banner](../images/tui_pass_banner.png)

| Banner 樣式 | 邊框顏色 | 文字顏色 | 意義 |
|-------------|----------|----------|---------|
| `PASS ... UNIT ACCEPTED` | 🟢 綠色 | 🟢 綠色 | 測試通過，單元允許放行 |
| `CHECK ... MANUAL CHECK REQUIRED` | 🟡 黃色 | 🟡 黃色 | 需人工確認後才能判定 |
| `FAIL ... TEST FAILED` | 🔴 紅色 | 🔴 紅色 | 測試失敗，單元不得放行 |

---

## 3. 操作導引

### 3.1 啟動 TUI 儀表板

```bash
# 在工作目錄（如 example/）執行
sapas --tui
```

或指定特定專案、工位與測試流程：

```bash
sapas --tui --project Alishan --station Function --test_flow Function.flow
```

---

### 3.2 標準測試操作流程

```
① 確認底列「SHOPFLOOR ONLINE」（若需 Shopfloor 上報）
         │
         ▼
② 掃描或輸入待測品序號至 Serial Number 輸入框
         │
         ▼
③ 按下 Enter 或點擊 [ Start ] 啟動測試
         │
         ▼
④ 觀察左側 Items 欄位：RUNNING 的項目會自動卷動至畫面
         │
         ▼
⑤ 等待所有項目執行完畢，中央出現結果 Banner
         │
         ▼
⑥ 依 Banner 顏色與文字判斷後續動作（放行 / 維修 / 呼叫工程師）
         │
         ▼
⑦ 掃描下一個待測品序號，進入下一個測試循環
```

---

### 3.3 鍵盤快捷鍵總覽

| 快捷鍵 | 功能 |
|--------|------|
| `Ctrl+Q` / `Ctrl+C` | 請求退出 TUI（彈出確認對話框，預設聚焦於「No」以防誤觸） |
| `F2` | 將輸入焦點移回 Serial Number 輸入框 |
| `F3` | 切換 UI 佈景主題（Theme Cycle） |
| `F4` | 開啟 / 關閉 Device Manager（裝置管理器）覆蓋視窗 |
| `F6` | 開啟 / 關閉 Station Environment Monitor（站別環境監控）覆蓋視窗 |
| `F7` | 開啟 / 關閉 Debug Mode（除錯診斷模式） |
| `r` | （Debug 模式專用）單步重測選定步驟（支援 PENDING、PASS、FAIL） |
| `e` | （Debug 模式專用）開啟 Sapas 內建微型編輯器（Micro Editor） |
| `Y` / `N` / `Escape` | 退出確認對話框中的快速鍵回應 |

---

### 3.4 退出儀表板

按下 `Ctrl+Q` 或 `Ctrl+C` 後，畫面中央會出現確認對話框：

![Quit Confirmation Dialog](../images/tui_quit_dialog.png)

- **預設焦點落在「No」**（帶有白色外框）：防止操作員在測試中誤按 `Enter` 而中斷測試。
- 按 `Y` 確認退出，按 `N` 或 `Escape` 返回測試畫面，無需動滑鼠。

> ⚠️ **警告**：若在測試進行中退出，當前測試項目將**於執行完畢後停止**，測試結果不會被完整上報至 Shopfloor。

---

### 3.5 Device Manager（裝置管理器）

按下 `F4` 可開啟 System Device Manager 覆蓋視窗，掃描並列出目前連接的裝置清單：

![System Device Manager](../images/tui_device_manager.png)

| 欄位 | 說明 |
|------|------|
| `Device Name` | 裝置名稱（如 USB Controller、COM Port） |
| `Port` | 對應的通訊埠號（若無則顯示 `—`） |
| `Status` | 裝置狀態（`OK` 綠色 / 異常紅色） |

- **Refresh (F5)**：重新掃描所有裝置，適合在接上新硬體後使用。
- **Close (Esc)**：關閉視窗，返回主儀表板。

---

### 3.6 Station Environment Monitor（站別環境監控）

按下 `F6` 可開啟 Station Environment Monitor 覆蓋視窗，即時輪詢監測 `station.yaml` 中所定義的環境目標（如 Gateway、治具 PLC、DUT、伺服器等）：

| 欄位 | 說明 |
|------|------|
| `Target Name` | 目標設備名稱（如 Local Gateway、Fixture PLC、DUT） |
| `Host / Address` | 目標 IP 位址或 `IP:Port` |
| `Status` | 連線狀態（`✓ ONLINE` 綠色 / `❌ OFFLINE` 紅色） |
| `Latency` | 網路連線延遲時間（如 `<1 ms`、`12 ms`，離線顯示 `---`） |

- **動態倒數自動輪詢**：停留在 F6 視窗時，系統預設以 3 秒倒數（`Refreshing in 3s` ➔ `2s` ➔ `1s`）持續在背景進行並行輪詢，隨時掌握設備燈號變化，排查網路或插拔硬體時無須手動敲鍵盤。
- **手動刷新 (F5)**：若剛接上線路不想等待倒數，可隨時按下鍵盤 `F5` 立即插隊檢測並重置倒數。
- **Close (Esc)**：按 `Esc` 或點擊關閉按鈕退出並返回主儀表板，視窗關閉後計時器立即銷毀，背景零耗能。

> 💡 **提示**：環境目標於 `station.yaml`（或本地 `site_infra.yaml`）中的 `MONITOR:` 區塊進行設定。

---

### 3.7 Debug Mode 與 In-App Micro Editor（微型編輯器）

為解決跨國遠端排查海外機台之痛點，Sapas 提供了完整的現場除錯與程式碼微調閉環：

#### 1. 進入除錯模式（F7）與產線防呆（Safety Interlock）
- 按下 `F7` 進入 Debug Mode，全螢幕外框亮起黃色警戒邊框。
- **產線防呆**：在 Debug Mode 期間，**Start 按鈕與條碼輸入會強制鎖定（Disabled）**，防止現場操作員誤刷板子進行量產測試。

#### 2. 單步重測（`r`）
- 游標移至步驟清單中任何一個步驟（包含未執行的 `PENDING`），按下 `r` 即可**獨立執行該步驟**進行診斷。
- 診斷輸出與執行結果完全呈現於右側 Live Terminal Log 中，**左側步驟狀態清單（如原本的 FAIL 或 PENDING）全程凍結、絕不竄改**，確保待測物真實的不良事實紀錄 100% 完整無損。
- 診斷過程完全獨立於本機，不會修改機台整機最終結果，亦不會上報 Shopfloor。

#### 3. 內建微型編輯器（`e`）
在 Debug Mode 下按下 `e`，即可開啟微型編輯器，收斂排查最常修改的 5 大核心檔案：
1. **`[F1] 當前腳本檔`**：動態鎖定當前選定步驟的 Python 腳本（分頁標籤直接顯示實際檔名，如 `mcu_max2008x_inttest.py`）。
2. **`[F2] 當前流程檔`**：當前執行的測試流程檔（分頁標籤直接顯示實際流程檔名，如 `station_a.flow`）。
3. **`[F3] site_infra.yaml`**：本地機台環境檔（`site_infra.yaml`，覆蓋本機 COM Port、本地 IP）。
4. **`[F4] station.yaml`**：工位標配檔（`station.yaml`）。
5. **`[F5] project.yaml`**：專案全域檔（`project.yaml`）。

- **切換分頁**：使用滑鼠點擊分頁，或按下快捷鍵 `F1` ~ `F5`。
- **流程控制指令智慧導航（Smart Routing）**：若選中的測試步驟為 `IF`、`END_IF`、`DELAY` 或 `PROMPT` 等流程控制語法，編輯器會自動切換至 **`[F2]` 流程檔**分頁，並自動將游標定位至該指令所在的行號。
- **存檔與熱重載**：按下 `Ctrl+S` 存檔。若修改的是 YAML 設定檔，Sapas 會**自動即時熱重載（Live Hot-Reload）進 Context**；若修改的是 `.flow` 流程檔，Sapas 會**自動即時熱重載並即刻刷新左側測試項目清單（如新增 delay 3 即刻上榜）**，免重啟程式。
- **關閉與未存檔防呆**：按下 `Esc` 關閉編輯器。若緩衝區有未存檔修改，系統會強制彈出確認視窗（`Save & Close (s)` / `Discard & Close (d)` / `Keep Editing (Esc)`），防止誤按遺失代碼；若無任何修改則直接關閉。

#### 4. 退出防呆與時間戳記備份（Rollback & Audit）
當除錯完成按下 **`Esc`** 或 **`F7`** 準備退出 Debug Mode 時，若本次除錯有修改過檔案，系統會強制彈出確認視窗：
- **`[ Keep Changes ] (k)`**：
  1. 系統自動將修改前的原始代碼備份為時間戳記檔案：`xxx.py.YYYYMMDD_HHMMSS.bak`。
  2. 正式落地新代碼，並在 Terminal 印出 Audit 審計日誌。
  3. 解鎖並回歸量產模式。
- **`[ Revert to Original ] (r)`**：
  1. 系統自動將進入 Debug 前的快照寫回硬碟，乾淨還原至出廠狀態。
  2. Terminal 印出還原日誌，解鎖並回歸量產模式。

---

## 4. Shopfloor 連線狀態說明

| 外框顏色 | 底列訊息 | 意義 | 注意事項 |
|----------|----------|------|----------|
| 🟢 綠色外框 | `SHOPFLOOR ONLINE` | Shopfloor 系統連線正常 | 測試結果將自動上報 |
| 🔴 紅色外框（閃爍） | `SHOPFLOOR OFFLINE` | 無法連線至 Shopfloor | 測試結果**不會**自動上報，請通知 IT 或測試工程師排查 |

---

## 5. 常見問題與處理

| 現象 | 可能原因 | 建議處理方式 |
|------|----------|-------------|
| 整體外框紅色閃爍 | Shopfloor 系統離線 | 聯絡 IT 確認網路或 Shopfloor 服務 |
| 特定項目顯示 `SKIP` | 前置步驟失敗或條件性跳過 | 確認 FAIL 的步驟並排查根本原因 |
| `Error Code` 顯示 `CHECK` | 部分測試結果需人工目視確認 | 呼叫測試工程師，不可自行放行 |
| Start 按鈕無法按下 | 序號欄位為空，或測試正在進行中 | 確認已輸入序號，或等待目前測試結束 |
| Live Log 訊息超出畫面 | Log 內容過多 | 可使用滾動條查看歷史記錄，下次測試後自動清空 |

> 💡 **進階整合**：TUI 亦整合了 **Station Guard 遠端維護鎖定**（解鎖後會自動彈出 `RemoteRestartScreen` 提示重啟站台）以及 **外部觸發與延遲序號綁定 (Trigger & Lazy SN)**，詳見 [10 機台守護者指南](10_station_guard_guide.md) 與 [11 外部觸發與延遲序號綁定指南](11_station_trigger_and_lazy_sn_guide.md)。
