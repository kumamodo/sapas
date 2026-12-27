# 06 Script Development Reference (API Reference)

This document details the APIs, class attributes, and decorators available when writing Sapas test scripts (Python).

---

## 1. Core Classes: TestItem vs. ActionItem

In Sapas, scripts are divided into two main categories based on their purpose:

| Category | Purpose | Judgment Rule | Required Attributes |
| :--- | :--- | :--- | :--- |
| **`TestItem`** | Core test item (e.g., voltage measurement) | Must compare with CSV specifications to produce PASS/FAIL | Yes (5 attributes) |
| **`ActionItem`**| Utility script (e.g., initialization, report upload) | Only checks if the script crashes; no CSV comparison needed | No (no attributes required) |

---

## 2. TestItem Development Specifications

`TestItem` is the most core development class in Sapas. When you use the `verify` command in a Flow, the system expects to execute a `TestItem`.

### Interaction with Flow
When a Flow executes `verify my_test.py`:
1. **Instantiation**: The system loads `TestItem` and initializes the environment.
2. **Execution**: Calls the `run_test()` method.
3. **Judgment**: After the script finishes, `ResultManager` compares the data in `sapas.measure` with the `criteria_file`.
4. **Flow Control**: If the judgment result is **FAIL**, the Flow immediately interrupts and jumps to the `on_fail` block.

### Required Attributes
To allow the system to process data automatically, a `TestItem` must define the following five file path attributes:
- **`measure_file`**: Filename of the plain text file for temporary measurement storage.
- **`result_file`**: Filename of the CSV file for final judgment results.
- **`criteria_file`**: Filename of the CSV file for comparison specifications (must be located in the project's `criteria/` directory).
- **`logs_folder`**: Name of the log folder dedicated to this test item.
- **`logs_name`**: Filename of the log file for this test item.

### Required Methods
- **`run_test(self)`**: The main entry point for test logic. In this method, you must return key data via `sapas.measure`.

### TestItem Standard Template
```python
import sapas

class MyOsTest(sapas.TestItem):
    # 5 required path attributes
    measure_file  = "os_check.txt"
    result_file   = "os_check_result.csv"
    criteria_file = "os_check_criteria.csv"
    logs_folder   = "OS_CHECK_LOGS"
    logs_name     = "os_check.log"

    def run_test(self):
        sapas.info("Starting OS version check...")
        
        # 1. Execute action (e.g., get data via SSH or local command)
        # Example: get system information
        raw_output = "Microsoft Windows [Version 10.0.19045.4291]" 
        
        # 2. Process data
        extracted_name = "Windows" if "Windows" in raw_output else "Other"
        
        # 3. Record measurement (the name "OS_NAME" must exist in the criteria_file)
        sapas.measure.OS_NAME = extracted_name
        
        sapas.info(f"Extracted OS name: {extracted_name}")
```

### Custom `__init__` & Instance Variables

If you need to declare instance variables (e.g. `self.retry_count` or `self.readings_history`) that are shared across methods within your test class:

1. **Accept Arguments**: `__init__` must accept `(self, args, **kwargs)`.
2. **Call Super**: You must call `super().__init__(args, **kwargs)` as the very first line to complete Sapas framework initialization.

```python
import sapas

class MyCustomTest(sapas.TestItem):
    measure_file  = "my_test.txt"
    result_file   = "my_test_result.csv"
    criteria_file = "my_test_criteria.csv"
    logs_folder   = "MY_TEST_LOGS"
    logs_name     = "my_test.log"

    def __init__(self, args, **kwargs):
        # 1. Must call parent __init__ first
        super().__init__(args, **kwargs)

        # 2. Declare instance variables shared across functions
        self.target_voltage = 12.0
        self.max_retry = 3

    def helper_check(self):
        # Custom helper methods can freely read/write self.xxx
        sapas.info(f"Checking target voltage: {self.target_voltage}V")

    def run_test(self):
        self.helper_check()
        sapas.measure.VOLTAGE = 12.0
```

---

## 3. ActionItem Development Specifications

`ActionItem` is suitable for cases where you only need to execute an action without recording measurements.

### Required Methods
- **`run_action(self)`**: The main entry point for action execution.

### ActionItem Standard Template
```python
import sapas

class SetupSystem(sapas.ActionItem):
    def run_action(self):
        sapas.info("Performing system initialization...")
        ssh = sapas.link.get("main_dut")
        ssh.exec("rm -rf /tmp/old_logs")
        sapas.info("Cleanup complete")
```

### Development Notes
1. **Log Tag**: The default tag for `ActionItem` logs is `[  USER  ]`.
2. **No Judgment Result**: It does not produce a `result.csv`. If an exception is thrown during script execution, the flow is considered failed.
3. **Recommended Uses**: Suitable for environment setup (Setup), result reporting (Reporting), or rollback handling (on_fail) in `flows`.

---

## 4. Data Measurement and Judgment (sapas.measure)

`sapas.measure` is a proxy object that allows you to directly map measured values to items in `criteria`.

```python
def run_test(self):
    # Assume there is a test item called "CPU_TEMP" in the criteria CSV
    temp = 45.5
    sapas.measure.CPU_TEMP = temp  # Automatically records the measurement
    
    # Assume there is a string comparison test item called "OS_NAME"
    sapas.measure.OS_NAME = "Windows"
```

> **Note**: If the attribute name you assign does not exist in the `criteria_file`, the system will throw an error immediately.

---

## 5. Variable Access (sapas.var)

`sapas.var` is used to access variables defined in `YAML` configuration files or to pass dynamic data between different scripts.

- **`sapas.var.get(key, default=None)`**: Gets the variable value.
- **`sapas.var.set(key, value)`**: Sets or updates the variable value (limited to the current test cycle).
- **`sapas.var.require(key)`**: Gets the variable; throws an exception if it doesn't exist.

```python
import sapas

def run_test(self):
    # Get setting from YAML
    timeout = sapas.var.get("TIMEOUT_RETRY", 10)
    
    # Record measured MAC to Context for use by subsequent scripts
    sapas.var.set("DUT_MAC", "AA:BB:CC:DD:EE:FF")
```

### System Built-in Variables
The framework automatically injects the following system variables into `sapas.var` during test execution:
- **`sapas.var.get("SERIAL_NUMBER")`**: The serial number (SN) of the current DUT.
- **`sapas.var.get("TIME_STAMP")`**: The timestamp of the current test cycle (e.g., `20261002_215430`).

```python
import sapas

class ReportDemo(sapas.ActionItem):
    def run_action(self):
        sn = sapas.var.get("SERIAL_NUMBER")
        timestamp = sapas.var.get("TIME_STAMP")
        sapas.info(f"Uploading report for SN: {sn}, Time: {timestamp}")
```


---

## 6. Connection & Instrument Access (sapas.link / sapas.psu)

`sapas.link` is used to get connection objects defined in `station.yaml`. For power supplies, you can also use `sapas.psu.get(name)` to get a type-checked `BasePowerSupply` instance.

```python
import sapas

def run_test(self):
    # Get SSH connection named 'main_dut'
    ssh = sapas.link.get("main_dut")
    
    # Execute command and get results
    result = ssh.exec("uname -a")
    sapas.info(f"OS Version: {result.stdout}")

    # Get Power Supply named 'main_psu' and measure voltage
    psu = sapas.psu.get("main_psu")
    sapas.info(f"Voltage: {psu.measure_voltage()} V")
```

---

## 7. Log Output

Within a script, it is recommended to use the global log functions provided by `sapas`. The system automatically detects the current script execution context (`TestItem` or `ActionItem`), applies the correct tag, and outputs the logs simultaneously to the console and the corresponding log file.

- **`sapas.info(msg)`**: Records general information. Displayed as `[  USER  ]` in both `TestItem` and `ActionItem` (while standard `print()` statements output `[ PRINT  ]`).
- **`sapas.warn(msg)`**: Records warning information (Tag: `[  WARN  ]`).
- **`sapas.error(msg)`**: Records error information (Tag: `[ ERROR  ]`).
- **`sapas.fail(msg)`** / **`self.fail(msg)`**: Explicitly marks an Action test as failed and aborts execution (Exit Code `80` / Status `FAIL`). Automatically logs error message and sets `ERROR_DESCRIPTION`.

```python
import sapas

class LogDemo(sapas.ActionItem):
    def run_action(self):
        sapas.info("This is a general info log")
        sapas.warn("This is a warning log")
        sapas.error("This is an error log")
        
        # Abort cleanly on logical failure (no import sys needed)
        if not is_connected:
            sapas.fail("Device connection failed!")
```

---

## 8. Built-in Delay (sapas.sleep)

To prevent timeline opacity caused by standard Python `time.sleep()`, Sapas provides a built-in delay helper:

- **`sapas.sleep(seconds)`**: Delays execution for the specified duration (supports float and integer seconds) and logs a real-time countdown.

```python
import sapas

class SleepDemo(sapas.ActionItem):
    def run_action(self):
        sapas.info("Preparing to send Shopfloor data...")
        # Delay for 5.5 seconds with live countdown logs
        sapas.sleep(5.5)
        sapas.info("Data sent successfully")
```

Running this script outputs the following logs dynamically:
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

## 9. Network Checking & Reachability (`sapas.ping`)

Sapas provides cross-platform ping reachability checking and online waiting helpers in a single unified API:

- **`sapas.ping(target, count=1, timeout=1.0, port=None, interval=1.0)`**: Checks if a target IP or host is online (returns `True` / `False`). Supports IP addresses (e.g. `"192.168.1.110"`) or configured `LINK` target names from `station.yaml` (e.g. `"main_dut"`).
  - **Instant Check**: When `timeout <= 1.0`, performs a single fast status check.
  - **Polling Wait Mode**: When `timeout > 1.0` (e.g. `timeout=60`), polls up to `timeout` seconds with live countdown logging until the target comes online.

```python
import sapas

class PingDemo(sapas.ActionItem):
    def run_action(self):
        # 1. Single instant check of specific IP address
        if sapas.ping("192.168.1.110", timeout=1):
            sapas.info("IP 192.168.1.110 is ONLINE")

        # 2. Ping configured LINK target name from station.yaml (e.g. main_dut)
        if sapas.ping("main_dut"):
            sapas.info("main_dut is ONLINE")

        # 3. Trigger Reboot and wait for DUT to come back online (up to 60s with live countdown)
        ssh = sapas.link.get("main_dut")
        ssh.exec("reboot")
        
        if sapas.ping("main_dut", timeout=60):
            sapas.info("DUT came back online! Continuing test...")
        else:
            sapas.error("DUT reboot timeout!")
```

### Built-in Operator Prompt (`sapas.prompt`)

In addition to using `prompt` in `.flow` files, scripts can display the dark-themed operator dialog directly when conditional manual intervention or RD failure inspection is needed:

- **`sapas.prompt(text=None, show=None, pin=None)`**:
  - `text`: Instruction text displayed to the operator.
  - `show`: Image filename under `<project>/prompt_pictures/` (or a direct image file path).
  - `pin`: Optional unlock PIN string. When set, the dialog switches to alert-locked styling, hides the close button, blocks `Space`/`Alt+F4`, and requires entering the matching PIN before continuing.

```python
import sapas

# Standard operator prompt
sapas.prompt(text="Please insert the USB drive", show="usb_disk.png")

# PIN-locked prompt to hold a failure state until RD arrives
sapas.prompt(
    text="TEST FAILED! Do not power off or open the fixture. Please call RD.",
    pin=sapas.var.get("RD_UNLOCK_PIN", "RD2026"),
)
```

---

## 10. Custom Parameters and Access (@sapas.param and sapas.args)

If you need to pass arguments from a `.flow` to a script, using the `@sapas.param` decorator is recommended (backward-compatible alias `@sapas.arg` is also supported).

When accessing arguments inside your script, using **`sapas.args`** is recommended for idiomatic Sapas syntax (the standard OOP `self.args` syntax remains fully supported):

```python
import sapas

@sapas.param("--mode", type=str, default="normal", help="Test mode")
class MyTest(sapas.TestItem):
    ...
    def run_test(self):
        # Recommended: access arguments via sapas.args (self.args.mode is also supported)
        current_mode = sapas.args.mode
        sapas.info(f"Current mode is: {current_mode}")
```

Calling method in `.flow`:
```yaml
verify my_custom_test.py --mode fast
```

### Common Configuration Options for `@sapas.param`

Under the hood, `@sapas.param` supports standard Python `argparse` options:

| Option | Type | Description | Example |
| :--- | :--- | :--- | :--- |
| **`default`** | Any | Default value used when not supplied via Flow or CLI | `default="normal"` or `default=50.0` |
| **`type`** | Type | Automatic type conversion (`str`, `int`, `float`, etc.) | `type=float` |
| **`required`**| `bool` | Whether the parameter is mandatory (raises error if missing) | `required=True` |
| **`choices`** | `list` | Restricts valid inputs to a predefined list | `choices=["on", "off", "cycle"]` |
| **`help`** | `str` | Description text for documentation and debugging | `help="Upper threshold limit"` |

### Dynamic `criteria_file` Selection (Template Interpolation & `sapas_config()`)

Because Python evaluates a class body at module import time, `sapas.args` is not yet available directly inside class attributes. To dynamically switch `criteria_file` or log filenames based on parameters, Sapas provides two standard approaches:

#### Approach 1: String Template Interpolation `{param}` (For Predictable Naming)
Wrap the `@sapas.param` argument name in curly braces inside any of the 5 file/folder attributes (note: **do not** prefix with `f`):
```python
@sapas.param("--station_type", type=str, default="SMT", help="Station profile")
class CheckComPort(sapas.TestItem):
    measure_file  = "check_com_{station_type}.txt"
    result_file   = "check_com_{station_type}_result.csv"
    criteria_file = "check_com_{station_type}_criteria.csv"
    logs_folder   = "CHECK_COM_{station_type}"
    logs_name     = "check_com_{station_type}.log"
```

#### Approach 2: Override `def sapas_config(self):` (For `if / elif` Logic)
`sapas_config(self)` runs automatically after `sapas.args` and `sapas.tag` (as well as `self.sapas_tag`) are ready, and **before** output directories, loggers, and `ResultManager` are initialized:
```python
@sapas.param("--station_type", type=str, default="SMT", help="Station profile")
class CheckComPort(sapas.TestItem):
    measure_file  = "check_com.txt"
    result_file   = "check_com_result.csv"
    criteria_file = None  # Can be omitted or defaulted, then set in sapas_config()
    logs_folder   = "CHECK_COM"
    logs_name     = "check_com.log"

    def sapas_config(self):
        if sapas.args.station_type == "FA":
            self.criteria_file = "check_com_fa_criteria.csv"
        else:
            self.criteria_file = "check_com_default_criteria.csv"
```

> [!NOTE]
> When defining `@sapas.param`, avoid Sapas CLI reserved flags (`--tui`, `--project`, `--station`, `--test_flow`, `--serialNumber`, `--timeStamp`) so they are not intercepted by the outer CLI when running standalone `sapas script.py` commands.

---

## 11. Standard Script Template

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
        sapas.info("Starting standard test...")
        
        # 1. Get connection and arguments
        ssh = sapas.link.get("main_dut")
        limit = sapas.args.threshold
        
        # 2. Execute action
        output = ssh.exec("cat /proc/uptime").stdout
        uptime = float(output.split()[0])
        
        # 3. Record measurements (corresponding to criteria CSV)
        sapas.measure.UPTIME = uptime
        sapas.measure.STATUS = "1" if uptime > limit else "0"
        
        sapas.info(f"Test complete, Uptime: {uptime}")
```
---

## 12. Script Debugging Method

To ensure scripts run correctly within the Sapas environment, it is **not recommended** to execute them directly using `python script.py`. Please use the CLI command provided by Sapas for debugging:

```bash
# Debug a single script
sapas <script_name>
```

This ensures the system automatically loads the corresponding YAML configurations and connection information, simulating the most realistic execution environment.

---

## 13. Dynamic External Data Injection (`sapas.ctx.inject_yaml`)

Sapas provides `sapas.ctx.inject_yaml()` to dynamically inject external data (such as barcode scanner data, upstream MES/Shopfloor metadata, or external YAML config files) into global `sapas.var` / `sapas.ctx.external`:

- **`sapas.ctx.inject_yaml(source)`**: Accepts a dictionary (`dict`), YAML file path (`str` / `Path`), or raw YAML string.

> [!NOTE]
> The legacy `sapas.ctx.inject_sf()` method has been replaced by `inject_yaml()`. The old name is deprecated but retained for backward compatibility.

```python
import sapas

class ShopfloorInit(sapas.ActionItem):
    def run_action(self):
        # 1. Inject external YAML file directly
        sapas.ctx.inject_yaml("D:/output/sf_data.yaml")

        # 2. Or inject dictionary data directly
        sapas.ctx.inject_yaml({
            "MAC_ADDRESS": "AA:BB:CC:DD:EE:FF",
            "WORK_ORDER": "WO-20260918"
        })

        # 3. Access injected data via sapas.var in subsequent steps
        mac = sapas.var.get("MAC_ADDRESS")
        sapas.info(f"Loaded MAC: {mac}")
```

---

## 14. Output Directory & Tag Helpers (`sapas.output_dir` / `sapas.tag`)

- **`sapas.output_dir`**: Returns a `pathlib.Path` pointing to the active item's output directory (`output/{SN}/{Timestamp}/{logs_folder}` for `TestItem`, or `output/{SN}/{Timestamp}` for `ActionItem`). Automatically creates the directory if needed.
- **`sapas.tag`**: Retrieves the `--sapas-tag` string passed to the current step in the `.flow` file (`None` if unset). The legacy `self.sapas_tag` property is deprecated; use `sapas.tag` instead.

```python
import sapas

class ArtifactDemo(sapas.TestItem):
    measure_file  = "artifact_{}.txt"
    result_file   = "artifact_{}_result.csv"
    criteria_file = "artifact_{}_criteria.csv"
    logs_folder   = "ARTIFACT_{}"
    logs_name     = "artifact_{}.log"

    def run_test(self):
        # 1. Get current --sapas-tag
        current_tag = sapas.tag or "DEFAULT"

        # 2. Write extra diagnostic files using sapas.output_dir (Path object)
        dump_path = sapas.output_dir / f"raw_{current_tag}.bin"
        dump_path.write_text("diagnostic dump", encoding="utf-8")
        sapas.info(f"Saved artifact to: {dump_path}")
```
