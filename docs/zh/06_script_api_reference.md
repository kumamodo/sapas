# 06 腳本開發參考 (API Reference)

本文件詳細說明在撰寫 Sapas 測試腳本（Python）時可用的 API、類別屬性與裝飾器。

---

## 1. 核心類別：TestItem vs. ActionItem

在 Sapas 中，腳本根據用途分為兩大類：

| 類別 | 用途 | 判定規則 | 必須屬性 |
| :--- | :--- | :--- | :--- |
| **`TestItem`** | 核心測試項 (如電壓測量) | 需比對 CSV 規範，產出 PASS/FAIL | 是 (5個屬性) |
| **`ActionItem`**| 工具類腳本 (如初始化、報表上傳) | 僅看腳本是否崩潰，不需比對 CSV | 否 (不需定義屬性) |

---

## 2. TestItem 開發規範

`TestItem` 是 Sapas 最核心的開發類別，當你在 Flow 中使用 `verify` 指令時，系統預期執行的就是一個 `TestItem`。

### 與 Flow 的互動
當 Flow 執行 `verify my_test.py` 時：
1. **實例化**：系統加載 `TestItem`並初始化環境。
2. **執行**：呼叫 `run_test()` 方法。
3. **判定**：腳本執行完畢後，`ResultManager` 會根據 `sapas.measure` 的數據與 `criteria_file` 進行比對。
4. **流控**：若判定結果為 **FAIL**，Flow 會立即中斷並跳轉至 `on_fail` 區塊。

### 必須定義的屬性
為了讓系統自動化處理數據，`TestItem` 必須定義以下五個檔案路徑屬性：
- **`measure_file`**: 暫存量測值的純文字檔名。
- **`result_file`**: 最終判定結果的 CSV 檔名。
- **`criteria_file`**: 比對規範的 CSV 檔名（需位於專案的 `criteria/` 目錄下）。
- **`logs_folder`**: 該測項專屬的日誌資料夾名稱。
- **`logs_name`**: 該測項的日誌檔名。

### 必須實作的方法
- **`run_test(self)`**: 測試邏輯的主入口。在此方法中，你必須透過 `sapas.measure` 回傳關鍵數據。

### TestItem 標準模板
```python
import sapas

class MyOsTest(sapas.TestItem):
    # 必須定義的 5 個路徑屬性
    measure_file  = "os_check.txt"
    result_file   = "os_check_result.csv"
    criteria_file = "os_check_criteria.csv"
    logs_folder   = "OS_CHECK_LOGS"
    logs_name     = "os_check.log"

    def run_test(self):
        sapas.info("開始檢查作業系統版本...")
        
        # 1. 執行動作 (例如透過 SSH 或本地指令獲取數據)
        # 這裡以獲取系統資訊為例
        raw_output = "Microsoft Windows [Version 10.0.19045.4291]" 
        
        # 2. 處理數據
        extracted_name = "Windows" if "Windows" in raw_output else "Other"
        
        # 3. 紀錄量測值 (名稱 "OS_NAME" 必須存在於 criteria_file 中)
        sapas.measure.OS_NAME = extracted_name
        
        sapas.info(f"提取的系統名稱為: {extracted_name}")
```

### 自訂 `__init__` 與類別變數共享

若需要在腳本類別 (Class) 內部宣告跨 Function 共用的變數（如 `self.retry_count` 或 `self.readings_history`）：

1. **接收參數**：`__init__` 必須宣告接收 `(self, args, **kwargs)`。
2. **呼叫父類**：必須在第一行呼叫 `super().__init__(args, **kwargs)` 完成 Sapas 框架初始化。

```python
import sapas

class MyCustomTest(sapas.TestItem):
    measure_file  = "my_test.txt"
    result_file   = "my_test_result.csv"
    criteria_file = "my_test_criteria.csv"
    logs_folder   = "MY_TEST_LOGS"
    logs_name     = "my_test.log"

    def __init__(self, args, **kwargs):
        # 1. 必須先呼叫父類 __init__
        super().__init__(args, **kwargs)

        # 2. 定義跨 function 共用的屬性變數
        self.target_voltage = 12.0
        self.max_retry = 3

    def helper_check(self):
        # 自訂的 Helper Function 可以自由讀寫 self.xxx
        sapas.info(f"Checking target voltage: {self.target_voltage}V")

    def run_test(self):
        self.helper_check()
        sapas.measure.VOLTAGE = 12.0
```

---

## 3. ActionItem 開發規範

`ActionItem` 適用於不需要紀錄測量值，只需執行動作的情況。

### 必須實作的方法
- **`run_action(self)`**: 動作執行的主入口。

### ActionItem 標準模板
```python
import sapas

class SetupSystem(sapas.ActionItem):
    def run_action(self):
        sapas.info("正在執行系統初始化...")
        ssh = sapas.link.get("DUT")
        ssh.exec("rm -rf /tmp/old_logs")
        sapas.info("清理完成")
```

### 開發注意事項
1. **日誌 Tag**: `ActionItem` 的日誌預設 Tag 為 `[  USER  ]`。
2. **無判定結果**: 它不會產出 `result.csv`，若腳本執行過程中拋出例外，流程會被視為失敗。
3. **用途建議**: 適合用於 `flows` 中的環境設置 (Setup)、結果上傳 (Reporting) 或失敗後的回退處理 (on_fail)。

---

## 4. 數據量測與判定 (sapas.measure)

`sapas.measure` 是一個代理物件，讓您能直接將量測值與 `criteria` 中的項目對應。

```python
def run_test(self):
    # 假設 criteria CSV 中有一個測項叫 "CPU_TEMP"
    temp = 45.5
    sapas.measure.CPU_TEMP = temp  # 自動紀錄量測值
    
    # 假設有一個字串比對測項叫 "OS_NAME"
    sapas.measure.OS_NAME = "Windows"
```

> **注意**：若您賦值的屬性名稱不在 `criteria_file` 中，系統會立即拋出錯誤。

---

## 5. 變數存取 (sapas.var)

`sapas.var` 用於存取在 `YAML` 設定檔中定義的變數，或在不同腳本間傳遞動態數據。

- **`sapas.var.get(key, default=None)`**: 獲取變數值。
- **`sapas.var.set(key, value)`**: 設置或更新變數值（僅限本次測試循環）。
- **`sapas.var.require(key)`**: 獲取變數，若不存在則拋出例外。

```python
import sapas

def run_test(self):
    # 獲取 YAML 中的設定
    timeout = sapas.var.get("TIMEOUT_RETRY", 10)
    
    # 將本次量測到的 MAC 紀錄到 Context，供後續腳本使用
    sapas.var.set("DUT_MAC", "AA:BB:CC:DD:EE:FF")
```

### 系統內建全域變數 (System Built-in Variables)
框架會在執行期間自動將以下系統變數寫入 `sapas.var`，供所有腳本隨時讀取：
- **`sapas.var.get("SERIAL_NUMBER")`**: 當前測試裝置的序號 (SN)。
- **`sapas.var.get("TIME_STAMP")`**: 當前測試循環的時間戳記 (例如 `20261002_215430`)。

```python
import sapas

class ReportDemo(sapas.ActionItem):
    def run_action(self):
        sn = sapas.var.get("SERIAL_NUMBER")
        timestamp = sapas.var.get("TIME_STAMP")
        sapas.info(f"Uploading report for SN: {sn}, Time: {timestamp}")
```


---

## 6. 連線與儀器存取 (sapas.link / sapas.psu)

`sapas.link` 用於獲取在 `station.yaml` 中定義的連線物件；若目標為電源供應器，也可直接使用 `sapas.psu.get(name)` 取得型別檢查過的 `BasePowerSupply` 實例。

```python
import sapas

def run_test(self):
    # 獲取名為 'DUT1' 的 SSH 連線
    ssh = sapas.link.get("DUT1")
    
    # 執行指令並獲取結果
    result = ssh.exec("uname -a")
    sapas.info(f"OS Version: {result.stdout}")

    # 獲取名為 'main_psu' 的電源供應器並量測電壓
    psu = sapas.psu.get("main_psu")
    sapas.info(f"Voltage: {psu.measure_voltage()} V")
```

---

## 7. 日誌輸出

在腳本中，推薦使用 `sapas` 提供之全域日誌函數進行日誌輸出。系統會自動檢測目前執行腳本的上下文（`TestItem` 或 `ActionItem`），自動套用合適的日誌標籤（Tag）並將日誌同時輸出至終端機與對應的日誌檔案中。

- **`sapas.info(msg)`**: 紀錄一般資訊。在 `TestItem` 與 `ActionItem` 中皆顯示標籤為 `[  USER  ]`（而腳本內的 `print()` 會顯示為 `[ PRINT  ]`）。
- **`sapas.warn(msg)`**: 紀錄警告資訊 (Tag: `[  WARN  ]`)。
- **`sapas.error(msg)`**: 紀錄錯誤資訊 (Tag: `[ ERROR  ]`)。
- **`sapas.fail(msg)`** / **`self.fail(msg)`**: 主動宣告 Action 測試失敗並中斷執行 (Exit Code `80` / Status `FAIL`)。自動記錄 Error 日誌並將原因寫入全域 `ERROR_DESCRIPTION`。

```python
import sapas

class LogDemo(sapas.ActionItem):
    def run_action(self):
        sapas.info("這是一條一般資訊日誌")
        sapas.warn("這是一條警告日誌")
        sapas.error("這是一條錯誤日誌")
        
        # 邏輯失敗時優雅退出 (無需 import sys)
        if not is_connected:
            sapas.fail("裝置連線失敗！")
```

---

## 8. 內建延遲 (sapas.sleep)

為了避免使用 Python 原生的 `time.sleep()` 導致日誌時間不透明，Sapas 提供了內建的延遲功能：

- **`sapas.sleep(seconds)`**: 延遲指定的秒數（支援整數與浮點數），並在終端機或 TUI 中顯示即時倒數計時。

```python
import sapas

class SleepDemo(sapas.ActionItem):
    def run_action(self):
        sapas.info("準備發送 Shopfloor 數據...")
        # 延遲 5.5 秒，會在 Log 中輸出倒數資訊，避免畫面凍結
        sapas.sleep(5.5)
        sapas.info("數據發送成功")
```

執行此腳本時，會自動在 Log 中輸出如下內容：
```text
[  USER  ] [DELAY] Sleep for 5.5 seconds.
[  USER  ] [DELAY] Countdown 0.5 sec...
[  USER  ] [DELAY] Countdown 5 sec...
[  USER  ] [DELAY] Countdown 4 sec...
[  USER  ] [DELAY] Countdown 3 sec...
[  USER  ] [DELAY] Countdown 2 sec...
[  USER  ] [DELAY] Countdown 1 sec...
[  USER  ] [DELAY] Sleep finished.
```

---

## 9. 網路檢查與等待 (`sapas.ping`)

Sapas 提供了內建的跨平台 `sapas.ping` 檢測與等待上線功能：

- **`sapas.ping(target, count=1, timeout=1.0, port=None, interval=1.0)`**: 檢測裝置或 IP 是否在線（傳回 `True` / `False`）。支援直接傳入 IP 地址（如 `"192.168.1.110"`）或在 `station.yaml` 中定義的 `LINK` 名稱（如 `"main_dut"`）。
  - **單次檢測 (即時)**: 當 `timeout <= 1.0` 時，執行單次快速連線檢查。
  - **輪詢等待 (重啟恢復)**: 當 `timeout > 1.0` 時（例如 `timeout=60`），自動開啟輪詢與倒數計時 Log，等待裝置重啟完成上線。

```python
import sapas

class PingDemo(sapas.ActionItem):
    def run_action(self):
        # 1. 單次快速 Ping 指定 IP
        if sapas.ping("192.168.1.110", timeout=1):
            sapas.info("IP 192.168.1.110 在線")

        # 2. Ping station.yaml 中設定的 LINK 目標 (如 main_dut)
        if sapas.ping("main_dut"):
            sapas.info("main_dut 在線")

        # 3. 觸發 Reboot 後，輪詢等待 DUT 重新開機上線 (最長等待 60 秒倒數)
        ssh = sapas.link.get("main_dut")
        ssh.exec("reboot")
        
        if sapas.ping("main_dut", timeout=60):
            sapas.info("DUT 已順利開機上線，繼續執行測試")
        else:
            sapas.error("DUT 開機超時！")
```

### 內建操作員提示視窗 (`sapas.prompt`)

除了在 `.flow` 裡使用 `prompt` 指令外，測試腳本亦可依條件直接在程式碼內彈出暗色調提示視窗：

- **`sapas.prompt(text=None, show=None, pin=None)`**：
  - `text`：顯示給操作員的指示文字。
  - `show`：圖片檔名（自動從 `<project>/prompt_pictures/` 尋找）或完整圖片路徑。
  - `pin`：選用解除碼（任意字串）。設定後視窗會切換為警示紅鎖定樣式、隱藏關閉鈕、停用空白鍵與 `Alt+F4`，必須輸入正確 PIN 才會放行（適合保留 FAIL 現場等待 RD 檢查）。

```python
import sapas

# 一般操作員提示
sapas.prompt(text="請插入 USB 隨身碟", show="usb_disk.png")

# PIN 鎖定提示（防止 OP 誤按空白鍵清掉 FAIL 現場）
sapas.prompt(
    text="測試 FAIL！已保留現場（未斷電、未抬治具），請聯絡 RD 到場檢視。",
    pin=sapas.var.get("RD_UNLOCK_PIN", "RD2026"),
)
```

---

## 10. 自定義參數與存取 (@sapas.param 與 sapas.args)

如果您需要從 `.flow` 傳遞參數給腳本，推薦使用 `@sapas.param` 裝飾器定義參數（亦支援相容別名 `@sapas.arg`）。

在腳本內存取參數時，推薦使用現代統一的 **`sapas.args`**（亦完全相容物件導向寫法 `self.args`）：

```python
import sapas

@sapas.param("--mode", type=str, default="normal", help="測試模式")
class MyTest(sapas.TestItem):
    ...
    def run_test(self):
        # 推薦寫法：透過 sapas.args 存取參數（亦支援 self.args.mode）
        current_mode = sapas.args.mode
        sapas.info(f"當前模式為: {current_mode}")
```

在 `.flow` 中呼叫方式：
```yaml
verify my_custom_test.py --mode fast
```

### `@sapas.param` 常用設定選項

`@sapas.param` 底層支援標準 Python `argparse` 選項，常見設定如下：

| 參數 | 型態 | 說明 | 範例 |
| :--- | :--- | :--- | :--- |
| **`default`** | 任意 | 當 Flow 或 CLI 未帶入該參數時使用的預設值 | `default="normal"` 或 `default=50.0` |
| **`type`** | 類別 | 自動轉換資料型態（`str`, `int`, `float` 等） | `type=float` |
| **`required`**| `bool` | 是否為必填項。若為 `True` 且未帶入，系統會中斷並報錯 | `required=True` |
| **`choices`** | `list` | 限制輸入的合法選項，超出範圍會自動拋出錯誤 | `choices=["on", "off", "cycle"]` |
| **`help`** | `str` | 參數用途說明文字（供除錯與文件化） | `help="測試上限門檻值"` |

### 依參數動態切換 `criteria_file`（模板插值與 `sapas_config()`）

由於 Python 的 Class Body 會在載入檔案時就執行完畢，無法直接在 Class Body 存取 `sapas.args`。若需要依參數切換不同的 `criteria_file` 或日誌路徑，Sapas 提供兩種標準做法：

#### 做法 1：字串模板插值 `{參數名}`（檔名有固定規律時）
直接將 `@sapas.param` 的參數名稱用大括號包在檔名屬性中（注意：**前面不加 `f`**）：
```python
@sapas.param("--station_type", type=str, default="SMT", help="測站類型")
class CheckComPort(sapas.TestItem):
    measure_file  = "check_com_{station_type}.txt"
    result_file   = "check_com_{station_type}_result.csv"
    criteria_file = "check_com_{station_type}_criteria.csv"
    logs_folder   = "CHECK_COM_{station_type}"
    logs_name     = "check_com_{station_type}.log"
```

#### 做法 2：覆寫 `def sapas_config(self):`（需要 `if / elif` 條件判斷時）
`sapas_config(self)` 會在 `sapas.args` 與 `sapas.tag`（亦支援 `self.sapas_tag`）就緒後、建立資料夾與讀取 Criteria **之前** 自動執行：
```python
@sapas.param("--station_type", type=str, default="SMT", help="測站類型")
class CheckComPort(sapas.TestItem):
    measure_file  = "check_com.txt"
    result_file   = "check_com_result.csv"
    criteria_file = None  # 可留空或設預設值，交由 sapas_config() 決定
    logs_folder   = "CHECK_COM"
    logs_name     = "check_com.log"

    def sapas_config(self):
        if sapas.args.station_type == "FA":
            self.criteria_file = "check_com_fa_criteria.csv"
        else:
            self.criteria_file = "check_com_default_criteria.csv"
```

> [!NOTE]
> 定義 `@sapas.param` 時，請避開 Sapas CLI 的保留參數名稱（`--tui`、`--project`、`--station`、`--test_flow`、`--serialNumber`、`--timeStamp`），以免在終端機單跑 `sapas script.py` 時被外層 CLI 優先攔截。

---

## 11. 標準腳本模板

```python
import sapas
import sys

@sapas.param("--threshold", type=float, default=50.0)
class StandardTest(sapas.TestItem):
    measure_file  = "std_measure.txt"
    result_file   = "std_result.csv"
    criteria_file = "std_criteria.csv"
    logs_folder   = "STD_LOGS"
    logs_name     = "std.log"

    def run_test(self):
        sapas.info("開始執行標準測試...")
        
        # 1. 獲取連線與參數
        ssh = sapas.link.get("DUT")
        limit = sapas.args.threshold
        
        # 2. 執行動作
        output = ssh.exec("cat /proc/uptime").stdout
        uptime = float(output.split()[0])
        
        # 3. 紀錄量測值 (對應 criteria CSV)
        sapas.measure.UPTIME = uptime
        sapas.measure.STATUS = "1" if uptime > limit else "0"
        
        sapas.info(f"測試完成，Uptime: {uptime}")
```
---

## 12. 腳本偵錯方式

為了確保腳本在 Sapas 環境下正確運行，**不建議**直接使用 `python script.py` 執行。請統一使用 Sapas 提供的 CLI 指令進行偵錯：

```bash
# 偵錯單一腳本
sapas <腳本名稱>
```

這樣系統會自動加載對應的 YAML 設定與連線資訊，模擬最真實的執行環境。

---

## 13. 動態外部數據注入 (`sapas.ctx.inject_yaml`)

Sapas 提供了 `sapas.ctx.inject_yaml()` 函式，用於在測試執行期間動態將外部數據（例如條碼槍掃碼資訊、上游 MES/Shopfloor 數據或外部 YAML 配置文件）注入到全域 `sapas.var` / `sapas.ctx.external` 數據中：

- **`sapas.ctx.inject_yaml(source)`**: 支援傳入字典 (`dict`)、YAML 檔案路徑 (`str` / `Path`) 或 YAML 內容字串。

> [!NOTE]
> 舊有的 `sapas.ctx.inject_sf()` 函式已被 `inject_yaml()` 取代，舊名稱目前已棄用（Deprecated）但維持向下相容。

```python
import sapas

class ShopfloorInit(sapas.ActionItem):
    def run_action(self):
        # 1. 直接讀取並注入外部 YAML 檔案內容
        sapas.ctx.inject_yaml("D:/output/sf_data.yaml")

        # 2. 或直接注入字典格式數據
        sapas.ctx.inject_yaml({
            "MAC_ADDRESS": "AA:BB:CC:DD:EE:FF",
            "WORK_ORDER": "WO-20260918"
        })

        # 3. 在隨後的步驟中透過 sapas.var 讀取
        mac = sapas.var.get("MAC_ADDRESS")
        sapas.info(f"Loaded MAC: {mac}")
```

---

## 14. 輸出目錄與標籤助手 (`sapas.output_dir` / `sapas.tag`)

- **`sapas.output_dir`**: 回傳目前執行中項目對應輸出資料夾的 `pathlib.Path` 物件（`TestItem` 會指向該測項的 `output/{SN}/{Timestamp}/{logs_folder}`；`ActionItem` 則指向 `output/{SN}/{Timestamp}`）。若目錄尚未建立會自動建立。
- **`sapas.tag`**: 取得當前步驟在 `.flow` 中透過 `--sapas-tag` 傳入的標籤字串（無標籤時為 `None`）。舊寫法 `self.sapas_tag` 已棄用（Deprecated），請改用 `sapas.tag`。

```python
import sapas

class ArtifactDemo(sapas.TestItem):
    measure_file  = "artifact_{}.txt"
    result_file   = "artifact_{}_result.csv"
    criteria_file = "artifact_{}_criteria.csv"
    logs_folder   = "ARTIFACT_{}"
    logs_name     = "artifact_{}.log"

    def run_test(self):
        # 1. 取得當前 --sapas-tag
        current_tag = sapas.tag or "DEFAULT"

        # 2. 使用 sapas.output_dir (Path 物件) 寫入額外除錯檔案
        dump_path = sapas.output_dir / f"raw_{current_tag}.bin"
        dump_path.write_text("diagnostic dump", encoding="utf-8")
        sapas.info(f"Saved artifact to: {dump_path}")
```

