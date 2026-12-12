# 05 Connection Layer Guide (Protocols)

Sapas manages connections with the Device Under Test (DUT) uniformly through `ConnectionManager`.

## Driver Configuration (YAML)

You can define connection information in `station.yaml` or `project.yaml`:

```yaml
# Define connectivity for all physical hardware units
LINK:
  # --- MAIN DUT: Primary Device Under Test ---
  main_dut:
    type: ssh                # Connection type: supports ssh, adb, uart, udp, power_supply (psu)
    host: 192.168.1.110      # Device IP address
    user: kumamodo           # Login username
    password: ''             # Login password
    stop_chars: ':~$'        # [Optional] Shell prompt termination characters
```

## Accessing Drivers (Python API)

Sapas provides two ways to retrieve connection instances in your scripts:

1.  **Universal Link Manager**: Use `sapas.link.get(name)` for any protocol.
2.  **Dedicated Context Managers**: Use `ctx.ssh.get(name)`, `ctx.adb.get(name)`, `ctx.udp.get(name)`, `ctx.uart.get(name)`, or `sapas.psu.get(name)` (`ctx.psu.get(name)`) for better type hinting and protocol-specific validation.

---

## SSH / SFTP Driver (SSHDriver)

Integrates remote command execution over SSH and file transfers over SFTP.

### Code Example:
```python
import sapas
from sapas.runtime.runtime import ctx

# Method A: Universal Access
ssh = sapas.link.get('main_dut')

# Method B: Dedicated Access
ssh = ctx.ssh.get('main_dut')

# 1. Execute remote shell command
result = ssh.exec('uname -a')
print(result)

# 2. SFTP File Transfers
# Upload single file (remote parent directories are created automatically if missing)
ssh.upload("local/config.txt", "/data/config.txt")

# Download single file (local parent directories are created automatically if missing)
ssh.download("/data/log.txt", "local/logs/log.txt")

# Recursively upload directory (target can be parent directory or full path)
ssh.upload_dir("tools/my_app", "/data")        # Uploads to /data/my_app
ssh.upload_dir("tools/my_app", "/data/my_app") # Also uploads to /data/my_app

# Recursively download directory
ssh.download_dir("/data/output_logs", "local/output_logs")

# Check remote file existence / create remote directory
if not ssh.check_file_exists("/data/my_app/ready.flag"):
    ssh.mkdir("/data/my_app", ignore_existing=True)

# Check connection health and reconnect
if not ssh.is_alive():
    ssh.reconnect()
```

## ADB Driver (ADBDriver)

Supports Android devices with strict "Physical USB (`adb_usb`)" and "Network TCP/IP (`adb_network`)" dedicated connection targets without silent fallback, ensuring 100% accurate factory hardware interface testing.

> [!WARNING]
> The `adb_device` target is deprecated. Please migrate to `adb_usb` or `adb_network`.

### Configuration Example:
```yaml
LINK:
  # Physical USB ADB Target
  adb_usb:
    type: adb
    usb_serial: ""                     # Optional. Auto-discovers physical USB device if empty.

  # Network TCP/IP ADB Target
  adb_network:
    type: adb
    network_host: "192.168.1.110:5555" # Dedicated Network ADB Target
```

### Code Example:
```python
import sapas

# Physical USB ADB (Fails immediately if USB is disconnected, validating physical USB port)
usb_dev = sapas.link.get('adb_usb')
model = usb_dev.exec('getprop ro.product.model')

# Network ADB (Dedicated TCP/IP connection)
net_dev = sapas.link.get('adb_network')
wifi_ip = net_dev.exec('ifconfig wlan0')
```

## UDP Driver (UDPDriver)

Used for communication with MCU or other network-based hardware via UDP packets.

### Configuration Example:
```yaml
LINK:
  mcu:
    type: udp
    host: "192.168.1.111"
    server_port: 5088
    client_port: 5088
    drain_timeout: 0.05    # [Optional] Timeout in seconds between UDP packet chunks (Default: 0.05 / 50ms)
```

### Code Example:
```python
from sapas.runtime.runtime import ctx

# Get UDP connection
udp = ctx.udp.get('mcu')

# Send command and get response
response = udp.exec('READ_VER')
print(response)
```

## UART Driver (SerialDriver)

Used for communication with hardware via serial ports (RS232/TTL).

### Configuration Example:
```yaml
LINK:
  uart_device:
    type: uart
    port: "COM4"             # Serial port (e.g., COM3 on Win, /dev/ttyUSB0 on Linux)
    baudrate: 115200         # [Optional] Default: 115200
    timeout: 1               # [Optional] Default: 1 (s)
    stop_chars: ":~$"        # [Optional] Shell prompt characters to wait for
```

### Code Example:
```python
import sapas
from sapas.runtime.runtime import ctx

# Method A: Universal Access
uart = sapas.link.get('uart_device')

# Method B: Dedicated Access
uart = ctx.uart.get('uart_device')

# Execute command and get clean output (echo-stripped)
response = uart.exec('uname -a')
print(response)
```

## Power Supply Instrument Layer (PSU)

Sapas includes a unified DC Power Supply abstraction under `sapas.instruments.power_supply`, supporting multiple vendors (`gw_instek`, `itech`, `xulian`, and generic `scpi`) across multiple transports (`tcp`, `uart`, `visa`), with built-in over-voltage and over-current safety limits (`protection`).

### Configuration Example:
```yaml
LINK:
  main_psu:
    type: power_supply        # Alias: psu
    driver: gw_instek         # Supported: gw_instek (gw), itech (it), xulian, scpi
    transport:
      type: tcp               # Supported: tcp (socket/lan), uart (serial/com), visa (usbtmc)
      host: "192.168.1.200"   # TCP uses host/port; UART uses port/baudrate; VISA uses resource
      port: 2268
      timeout: 3.0
    protection:
      max_voltage: 24.0       # [Optional] Raises ValueError if requested voltage exceeds limit
      max_current: 5.0        # [Optional] Current limit protection (A)
```

### Code Example:
```python
import sapas

# Retrieve PSU instance (sapas.link.get('main_psu') is also supported)
psu = sapas.psu.get('main_psu')

# Configure voltage/current limit and turn output on
psu.output_on(voltage=12.0, current=2.0)

# Measure real-time output voltage and current
v = psu.measure_voltage()
i = psu.measure_current()
sapas.info(f"PSU Output: {v} V / {i} A")

# Turn output off
psu.output_off()
```

All drivers and instruments are encapsulated under `sapas.drivers` and `sapas.instruments`, allowing developers to easily extend custom communication protocols and instruments.
