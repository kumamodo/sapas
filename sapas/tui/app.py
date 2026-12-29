import asyncio
import contextlib
import os
import signal
import sys
import yaml
from argparse import Namespace
from datetime import datetime
from pathlib import Path

from rich.text import Text
from textual import events, on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container
from textual.events import Resize
from textual.theme import Theme
from textual.widgets import Button, DataTable, Digits, Input, Static, Footer, Header

from sapas.cli import setup_context
from sapas.core.flow_loader import FlowLoader

# Subcomponents & modules
from sapas.tui.components.info_panel import InfoPanel
from sapas.tui.components.steps_table import StepsTable
from sapas.tui.components.log_view import LogView
from sapas.tui.screens.quit_confirm import QuitConfirmScreen
from sapas.tui.screens.device_manager import DeviceManagerScreen
from sapas.tui.screens.station_monitor import StationMonitorScreen
from sapas.tui.utils.constants import PASS_SYMBOL, FAIL_SYMBOL, SKIP_FLOW_COMMANDS, get_default_step_status
from sapas.tui.utils.data_types import TestStep, parse_flow_tree
from sapas.tui.engine.log_interceptor import LogInterceptor
from sapas.tui.engine.runner_worker import run_flow_in_daemon_thread, run_single_step_in_daemon_thread
from sapas.trigger import (
    TriggerServer,
    ACTION_START,
    ACTION_STOP,
    ACTION_STATUS,
    STATUS_OK,
    STATUS_BUSY,
    STATUS_BLOCKED,
    STATUS_ERROR,
)


sapas_classic_theme = Theme(
    name="sapas-classic",
    primary="#123244",
    secondary="#0E4C70",
    accent="#f2c94c",
    background="#071016",
    foreground="#d9e1e7",
    surface="#081218",
    panel="#0B1C28",
    success="#40c878",
    warning="#f2c94c",
    error="#ff5d5d",
)


class SapasDashboard(App[None]):
    """Factory-grade Sapas production test dashboard built with Textual."""

    AUTO_FOCUS = "#serial-input"
    CSS_PATH = Path(__file__).with_name("dashboard.tcss")
    BINDINGS = [
        ("ctrl+q", "request_quit", "Quit"),
        ("ctrl+c", "request_quit", "Quit"),
        ("f2", "focus_serial", "Serial Number"),
        ("f3", "cycle_theme", "Theme"),
        ("f4", "toggle_device_manager", "Device Manager"),
        ("f6", "toggle_station_monitor", "Monitor"),
        ("f7", "toggle_debug_mode", "Debug Mode"),
        Binding("r", "debug_retest_step", "Run Step", show=False),
        Binding("e", "open_micro_editor", "Micro Editor", show=False),
        Binding("escape", "handle_escape", "Exit / Cancel", show=False),
    ]

    def __init__(self, context=None, cli_args=None) -> None:
        super().__init__()
        self.args = cli_args or Namespace(project=None, station=None, test_flow=None, serialNumber="", timeStamp="")
        self.context = context
        self.resolved_flow_path: Path | None = None
        self._session_snapshots: dict[Path, str] = {}
        self._session_modified_files: set[Path] = set()
        self.test_steps: list[TestStep] = []
        self.on_fail_steps: list[TestStep] = []
        self.final_steps: list[TestStep] = []
        self.post_run_steps: list[TestStep] = []
        self.step_index_by_runner_index: dict[str, str] = {}
        self.pending_step_ids_by_item: dict[str, list[str]] = {}
        self.pending_on_fail_ids_by_item: dict[str, list[str]] = {}
        self.pending_final_ids_by_item: dict[str, list[str]] = {}
        self.pending_post_run_ids_by_item: dict[str, list[str]] = {}
        self.step_status: dict[str, str] = {}
        self.running_step_key: str | None = None
        self.started_at: datetime | None = None
        self.is_testing = False
        self.is_debug_mode = False
        self.is_retesting = False
        self.stop_requested = False
        self.current_cycle = 1
        self.total_cycles = 1
        self._abort_ui = False
        self._cycle_task: asyncio.Task | None = None
        self._previous_sigint_handler = None
        self.is_in_fail_block = False
        self.is_in_final_block = False
        self.is_in_post_run_block = False
        self.has_failed_in_cycle = False
        self._sigint_pending = False
        self._sf_blink_counter = 2
        self.is_station_remote_locked = False
        self._previous_lock_msg: str | None = None
        self._last_lock_data: dict | None = None
        self.is_emergency_brake_active = False
        self._override_event_data: dict | None = None
        self._trigger_server: TriggerServer | None = None
        self.is_lazy_sn = False

        # Instantiate log parser with callbacks
        self.log_interceptor = LogInterceptor(
            on_cycle_start=self._handle_cycle_start,
            on_step_start=self._handle_step_start,
            on_delay_start=self._handle_delay_start,
            on_step_result=self._handle_step_result,
            on_delay_finish=self._handle_delay_finish,
            on_step_skip=self._handle_step_skip,
            on_prompt_start=self._handle_prompt_start,
            on_prompt_finish=self._handle_prompt_finish,
            on_fail_start=self._handle_fail_start,
            on_fail_finish=self._handle_fail_finish,
            on_final_start=self._handle_final_start,
            on_final_finish=self._handle_final_finish,
            on_post_run_start=self._handle_post_run_start,
            on_post_run_finish=self._handle_post_run_finish,
            on_post_run_skip=self._handle_post_run_skip,
        )

    def _handle_context_created(self, context) -> None:
        self.context = context
        context.add_listener('SERIAL_NUMBER', self._on_serial_number_change_from_runner)

    def _on_serial_number_change_from_runner(self, new_sn: str) -> None:
        self.call_from_thread(self._update_serial_number_ui, new_sn)

    def _update_serial_number_ui(self, new_sn: str) -> None:
        if not getattr(self, "is_lazy_sn", False):
            return
        if not new_sn:
            return
        clean_sn = str(new_sn).strip()
        if not clean_sn or clean_sn in ("[SCANNING...]", "WAITING_SN"):
            return
        self.args.serialNumber = clean_sn
        try:
            serial_input = self.query_one("#serial-input", Input)
            serial_input.value = clean_sn
        except Exception:
            pass
        self.update_info_display()
        if not clean_sn.startswith(("_SAPAS_NOSN_", "_TEMP_")):
            self.write_terminal_log(f"[LAZY-SN] Serial Number updated: {clean_sn}", "bold cyan")
            self.is_lazy_sn = False

    def _handle_cycle_start(self, current_cycle: int, total_cycles: int) -> None:
        self.is_in_fail_block = False
        self.is_in_final_block = False
        self.is_in_post_run_block = False
        self.has_failed_in_cycle = False
        self.current_cycle = current_cycle
        self.total_cycles = total_cycles
        self.update_info_display()
        self.reset_cycle_view()

    def _handle_fail_start(self) -> None:
        self.is_in_fail_block = True
        self.has_failed_in_cycle = True
        self.running_step_key = None
        self.rebuild_on_fail_indexes()
        try:
            table = self.query_one("#items-table", StepsTable)
            table.highlight_on_fail_separator()
        except Exception:
            pass

    def _handle_fail_finish(self) -> None:
        self.is_in_fail_block = False
        self.running_step_key = None

    def _handle_final_start(self) -> None:
        if self.stop_requested:
            return
        self.is_in_final_block = True
        self.running_step_key = None
        self.rebuild_final_indexes()
        # If no fail occurred in this cycle, mark unexecuted on_fail steps as SKIP!
        if not self.has_failed_in_cycle and not self.stop_requested:
            try:
                table = self.query_one("#items-table", StepsTable)
            except Exception:
                table = None
            for step in self.on_fail_steps:
                if self.step_status.get(step.row_key) == "PENDING":
                    self.set_step_status(step.row_key, "SKIP")
                    if table:
                        table.set_skip_reason(step.row_key, "All tests passed (no failure occurred in main flow)")

    def _handle_final_finish(self) -> None:
        self.is_in_final_block = False
        self.running_step_key = None

    def _handle_post_run_start(self) -> None:
        if self.stop_requested:
            return
        self.is_in_post_run_block = True
        self.running_step_key = None
        self.rebuild_post_run_indexes()

    def _handle_post_run_finish(self) -> None:
        self.is_in_post_run_block = False
        self.running_step_key = None

    def _handle_post_run_skip(self, reason: str = "") -> None:
        self.is_in_post_run_block = False
        try:
            table = self.query_one("#items-table", StepsTable)
        except Exception:
            table = None
        for step in self.post_run_steps:
            if self.step_status.get(step.row_key) == "PENDING":
                self.set_step_status(step.row_key, "SKIP")
                if table:
                    table.set_skip_reason(step.row_key, f"Post-run skipped ({reason})" if reason else "Post-run skipped")

    def _handle_step_start(self, item_name: str) -> None:
        if self.is_debug_mode or self.stop_requested:
            return
        if self.is_in_post_run_block:
            row_key = self.pop_next_pending_post_run_step(item_name)
        elif self.is_in_final_block:
            row_key = self.pop_next_pending_final_step(item_name)
            if not row_key:
                row_key = self.pop_next_pending_step(item_name)
        elif self.is_in_fail_block:
            row_key = self.pop_next_pending_on_fail_step(item_name)
            if not row_key:
                self.is_in_fail_block = False
                row_key = self.pop_next_pending_step(item_name)
        else:
            row_key = self.pop_next_pending_step(item_name)
        if row_key:
            self.running_step_key = row_key
            self.set_step_status(row_key, "RUNNING")

    def _handle_delay_start(self, delay_item: str) -> None:
        if self.is_debug_mode or self.stop_requested:
            return
        if self.is_in_final_block:
            row_key = self.pop_next_pending_final_step(delay_item)
            if not row_key:
                row_key = self.pop_next_pending_step(delay_item)
        elif self.is_in_fail_block:
            row_key = self.pop_next_pending_on_fail_step(delay_item)
            if not row_key:
                self.is_in_fail_block = False
                row_key = self.pop_next_pending_step(delay_item)
        else:
            row_key = self.pop_next_pending_step(delay_item)
        if row_key:
            self.running_step_key = row_key
            self.set_step_status(row_key, "RUNNING")

    def _handle_prompt_start(self, prompt_item: str) -> None:
        if self.is_debug_mode or self.stop_requested:
            return
        if self.is_in_final_block:
            row_key = self.pop_next_pending_final_step(prompt_item)
            if not row_key:
                row_key = self.pop_next_pending_step(prompt_item)
        elif self.is_in_fail_block:
            row_key = self.pop_next_pending_on_fail_step(prompt_item)
            if not row_key:
                self.is_in_fail_block = False
                row_key = self.pop_next_pending_step(prompt_item)
        else:
            row_key = self.pop_next_pending_step(prompt_item)
        if row_key:
            self.running_step_key = row_key
            self.set_step_status(row_key, "RUNNING")
        try:
            start_button = self.query_one("#start-button", Button)
            start_button.disabled = True
        except Exception:
            pass

    def _handle_step_result(self, item: str, return_code: int) -> None:
        if self.is_debug_mode:
            return
        if self.is_in_post_run_block:
            row_key = self.running_step_key or self.pop_next_pending_post_run_step(item)
        elif self.is_in_final_block:
            row_key = self.running_step_key or self.pop_next_pending_final_step(item)
            if not row_key:
                row_key = self.running_step_key or self.pop_next_pending_step(item)
        elif self.is_in_fail_block:
            row_key = self.running_step_key or self.pop_next_pending_on_fail_step(item)
            if not row_key:
                self.is_in_fail_block = False
                row_key = self.running_step_key or self.pop_next_pending_step(item)
        else:
            row_key = self.running_step_key or self.pop_next_pending_step(item)
        if row_key:
            self.set_step_status(row_key, "PASS" if return_code == 0 else "FAIL")
            self.running_step_key = None

    def _handle_delay_finish(self) -> None:
        if self.is_debug_mode:
            return
        if self.running_step_key:
            self.set_step_status(self.running_step_key, "PASS")
            self.running_step_key = None

    def _handle_prompt_finish(self) -> None:
        if self.is_debug_mode:
            return
        if self.running_step_key:
            self.set_step_status(self.running_step_key, "PASS")
            self.running_step_key = None
        try:
            start_button = self.query_one("#start-button", Button)
            if self.is_testing:
                start_button.disabled = False
                start_button.can_focus = False
        except Exception:
            pass

    def _handle_step_skip(self, item_name: str, condition: str = "") -> None:
        if self.is_debug_mode:
            return
        if self.is_in_final_block:
            row_key = self.pop_next_pending_final_step(item_name)
            if not row_key:
                row_key = self.pop_next_pending_step(item_name)
        elif self.is_in_fail_block:
            row_key = self.pop_next_pending_on_fail_step(item_name)
            if not row_key:
                row_key = self.pop_next_pending_step(item_name)
        else:
            row_key = self.pop_next_pending_step(item_name)

        if row_key:
            self.set_step_status(row_key, "SKIP")
            try:
                table = self.query_one("#items-table", StepsTable)
                table.set_skip_reason(row_key, condition)
                self._update_step_detail_bar(row_key)
            except Exception:
                pass

    def _update_step_detail_bar(self, row_key: str) -> None:
        """Updates the persistent detail bar at the bottom of the items panel with step info."""
        try:
            step = next((s for s in self.test_steps + self.on_fail_steps + self.final_steps + self.post_run_steps if s.row_key == row_key), None)
            if not step:
                return

            if step.is_condition:
                text = Text()
                text.append("[CONDITION] ", style="bold yellow")
                if step.command == "end_if":
                    cond_info = f" ({step.condition})" if step.condition else ""
                    text.append(f"END OF IF{cond_info}", style="bold white")
                elif step.command == "else":
                    cond_info = f" ({step.condition})" if step.condition else ""
                    text.append(f"ELSE BRANCH{cond_info}", style="bold white")
                else:
                    text.append(f"IF {step.condition}", style="bold white")
                self.query_one("#step-detail-bar", Static).update(text)
                return

            status = self.step_status.get(row_key, "PENDING")
            table = self.query_one("#items-table", StepsTable)
            skip_reason = table.get_skip_reason(row_key)

            text = Text()
            text.append(f"[{step.item_id}] {step.flow_item} ", style="bold")
            if status == "SKIP":
                text.append("[- SKIP]\n", style="bold yellow")
                reason_str = skip_reason or 'Condition False'
                if any(reason_str.startswith(p) for p in ("ELSE", "IF", "All ", "Main ", "No ")):
                    text.append(reason_str, style="yellow")
                else:
                    text.append(f"IF {reason_str}", style="yellow")
            elif status == "RUNNING":
                text.append("[RUNNING]", style="bold cyan")
            elif status == "PASS":
                text.append("[PASS]", style="bold green")
            elif status == "FAIL":
                text.append("[FAIL]", style="bold red")
            else:
                text.append("[PENDING]", style="dim")

            self.query_one("#step-detail-bar", Static).update(text)
        except Exception:
            pass

    @on(DataTable.RowHighlighted, "#items-table")
    def on_step_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        """Fired when operator clicks or navigates to a table row."""
        if event.row_key and event.row_key.value:
            self.currently_highlighted_row_key = event.row_key.value
            self._update_step_detail_bar(event.row_key.value)

    @on(DataTable.RowSelected, "#items-table")
    def on_step_row_selected(self, event: DataTable.RowSelected) -> None:
        """Fired when operator double clicks or presses Enter on a table row."""
        if event.row_key and event.row_key.value:
            self.currently_highlighted_row_key = event.row_key.value
            self._update_step_detail_bar(event.row_key.value)

    def compose(self) -> ComposeResult:
        """Constructs the TUI visual tree hierarchy layout."""
        yield Container(
            Header(show_clock=True),
            InfoPanel(id="top-row"),
            Container(
                Container(
                    StepsTable(id="items-table"),
                    Static("Select a step to view details", id="step-detail-bar"),
                    id="items-panel"
                ),
                Container(
                    Static("Live Log", id="log-title"),
                    Static("", id="result-banner"),
                    LogView(id="live-log", wrap=False, auto_scroll=True, highlight=False),
                    id="log-panel"
                ),
                id="main-body",
            ),
            Footer(),
            id="app-root",
        )

    async def on_mount(self) -> None:
        """Triggers asynchronous setup routines once screen mounting finishes initialization."""
        self.register_theme(sapas_classic_theme)
        self.theme = "sapas-classic"

        self.install_signal_handlers()
        
        self.setup_dashboard_flow()       
        self.reset_station_view(clear_log=True)
        self.set_interval(0.5, self.update_elapsed)
        self.set_interval(0.1, self.check_signal_quit_request)
        self.set_interval(1, self.toggle_sf_blink)
        self.set_interval(0.5, self.check_station_lock)
        # External automation trigger server
        try:
            self._trigger_server = TriggerServer(handler=self._handle_trigger_action)
            self._trigger_server.start()
            self.write_terminal_log(f"[TRIGGER] Automation IPC server active on port {self._trigger_server.port}", "dim")
        except Exception as e:
            self.write_terminal_log(f"[WARN] Failed to start trigger server: {e}", "bold yellow")
            self._trigger_server = None

        self.apply_responsive_layout(self.screen.size.width)
        self.query_one("#live-log", LogView).can_focus = False

        # If this is a remote SSH session, apply distinct remote-session styling (purple border/header)
        is_remote_session = bool(os.environ.get("SSH_CLIENT") or os.environ.get("SSH_CONNECTION"))
        if is_remote_session:
            app_root = self.query_one("#app-root")
            app_root.add_class("remote-session")
        else:
            # If this is a local station TUI starting up freshly and station is not currently locked,
            # clear any stale override events so the operator starts with a clean standby dashboard.
            from sapas.guard.lock_manager import is_locked, clear_override_event
            if not is_locked():
                clear_override_event()
        self.update_info_display()
        self.call_after_refresh(self.focus_serial_input)

    def check_station_lock(self) -> None:
        """Polls lockfile status and override events; locks or unlocks TUI controls during remote maintenance."""
        from sapas.guard.lock_manager import get_lock_data, get_override_event
        lock_data = get_lock_data()
        is_locked_now = lock_data is not None
        override_event = get_override_event()

        # If an emergency on-site override happened, only remote SSH sessions engage emergency brake!
        is_remote_session = bool(os.environ.get("SSH_CLIENT") or os.environ.get("SSH_CONNECTION"))
        if is_remote_session and override_event and not self.is_emergency_brake_active:
            self.enter_emergency_brake_state(override_event)
            return

        # If emergency brake was active:
        if self.is_emergency_brake_active:
            if is_locked_now:
                # Legal resumption: engineer re-engaged lock via 'sapas guard lock'
                self.clear_emergency_brake()
                self.enter_remote_locked_state(lock_data)
                return
            elif not override_event:
                # Override event was removed without re-locking (e.g. unlock was executed)
                # In remote SSH session: self-exit immediately to eliminate ghost sessions!
                if is_remote_session:
                    self.write_terminal_log("=" * 60, "bold cyan")
                    self.write_terminal_log("[SAFETY] Station unlocked on-site. Remote session self-exiting to prevent ghost operations...", "bold bright_cyan")
                    self.write_terminal_log("=" * 60, "bold cyan")
                    self.set_timer(1.2, self.stop_and_exit)
                    return
                else:
                    self.clear_emergency_brake()

        if is_locked_now and not self.is_station_remote_locked:
            self.enter_remote_locked_state(lock_data)
        elif not is_locked_now and self.is_station_remote_locked:
            self.exit_remote_locked_state()
        elif is_locked_now and self.is_station_remote_locked:
            new_msg = f"{lock_data.get('message', '')} ({lock_data.get('ip', '')})"
            if new_msg != self._previous_lock_msg:
                self.enter_remote_locked_state(lock_data)

    def enter_emergency_brake_state(self, event_data: dict) -> None:
        """Triggers full industrial emergency brake when on-site override unlock is detected."""
        self.is_emergency_brake_active = True
        self._override_event_data = event_data
        self.is_station_remote_locked = False
        self._previous_lock_msg = None

        reason = event_data.get("reason", "On-site Supervisor Override")
        event_time = event_data.get("time", "")

        self.sub_title = Text.assemble(
            ("⚠️ [EMERGENCY BRAKE: ON-SITE OVERRIDE DETECTED] ⚠️", "bold white on red")
        )
        self.bell()

        # Hard-lock UI controls immediately to prevent any accidental triggers
        try:
            self.query_one("#start-button", Button).disabled = True
            self.query_one("#serial-input", Input).disabled = True
        except Exception:
            pass

        self.write_terminal_log("!" * 70, "bold red")
        self.write_terminal_log(" [DANGER] STATION WAS FORCEFULLY UNLOCKED ON-SITE! ", "bold white on red")
        self.write_terminal_log(f" Reason: {reason} at {event_time}", "bold yellow")
        self.write_terminal_log(" SAFETY BRAKE ENGAGED: ALL REMOTE HARDWARE ACTIONS ARE NOW FROZEN!", "bold red")
        self.write_terminal_log(" Personnel may be present near the fixture or handling the DUT.", "bold yellow")
        self.write_terminal_log("=" * 70, "bold cyan")
        self.write_terminal_log(" >>> HOW TO RESUME TESTING (SAFETY SOP) <<<", "bold bright_cyan")
        self.write_terminal_log("  1. Contact on-site personnel to verify fixture safety.", "cyan")
        self.write_terminal_log("  2. Re-lock station desktop in another terminal by running:", "cyan")
        self.write_terminal_log("        sapas guard lock", "bold yellow")
        self.write_terminal_log("  3. This TUI will automatically unfreeze and restore normal operations!", "cyan")
        self.write_terminal_log("=" * 70, "bold cyan")
        self.write_terminal_log("!" * 70, "bold red")

        # If a cycle is currently running, emergency-stop it immediately!
        if self.is_testing:
            self.request_test_stop()

    def clear_emergency_brake(self) -> None:
        """Clears the emergency brake state once safety is verified or re-locked."""
        from sapas.guard.lock_manager import clear_override_event
        clear_override_event()
        self.is_emergency_brake_active = False
        self._override_event_data = None
        if not self.is_testing and not self.is_debug_mode:
            try:
                self.query_one("#start-button", Button).disabled = False
                self.query_one("#serial-input", Input).disabled = False
            except Exception:
                pass
            if not self.is_station_remote_locked:
                self.sub_title = "Ready for Test"
        self.write_terminal_log("[SAFETY] Emergency brake reset. Proceed with caution.", "bold green")

    def enter_remote_locked_state(self, lock_data: dict) -> None:
        """Displays remote maintenance status in TUI while keeping testing available for the engineer."""
        if self.is_emergency_brake_active:
            self.clear_emergency_brake()
        else:
            if not self.is_testing and not self.is_debug_mode:
                try:
                    self.query_one("#start-button", Button).disabled = False
                    self.query_one("#serial-input", Input).disabled = False
                except Exception:
                    pass
        self.is_station_remote_locked = True
        self._last_lock_data = lock_data
        msg = lock_data.get("message", "Remote maintenance")
        ip = lock_data.get("ip", "Unknown IP")
        self._previous_lock_msg = f"{msg} ({ip})"

        self.sub_title = Text.assemble(
            ("[! REMOTE MAINTENANCE ACTIVE !] ", "bold red"),
            (f"{msg} (by {ip})", "bold yellow")
        )
        self.write_terminal_log("=" * 60, "bold red")
        self.write_terminal_log(f"[LOCK] Station under remote maintenance by {ip}!", "bold red")
        self.write_terminal_log(f"       Reason: {msg}", "bold yellow")
        self.write_terminal_log("       Notice: Full debug & testing access remains active for this session.", "dim cyan")
        self.write_terminal_log("=" * 60, "bold red")

    def exit_remote_locked_state(self) -> None:
        """Restores normal TUI status when remote maintenance lock is released."""
        self.is_station_remote_locked = False
        self._previous_lock_msg = None
        last_info = self._last_lock_data or {}
        self._last_lock_data = None

        is_remote_session = bool(os.environ.get("SSH_CLIENT") or os.environ.get("SSH_CONNECTION"))

        # Case 1: Local physical station PC
        # Regardless of whether it was unlocked via CLI or on-site key override,
        # the local TUI was locked for maintenance and must now prompt operator to exit & restart cleanly!
        if not is_remote_session:
            self.write_terminal_log("=" * 60, "bold green")
            self.write_terminal_log("[UNLOCK] Remote maintenance lock released. Station ready.", "bold green")
            self.write_terminal_log("=" * 60, "bold green")
            from sapas.tui.screens.remote_restart import RemoteRestartScreen
            self.push_screen(RemoteRestartScreen(last_info))
            return

        # Case 2: Remote SSH session
        from sapas.guard.lock_manager import get_override_event
        override_event = get_override_event()
        if override_event:
            self.enter_emergency_brake_state(override_event)
            return

        if not self.is_testing and not self.is_debug_mode and not self.is_emergency_brake_active:
            self.sub_title = "Ready for Test"

        self.write_terminal_log("=" * 60, "bold green")
        self.write_terminal_log("[UNLOCK] Remote maintenance lock released. Station ready.", "bold green")
        self.write_terminal_log("=" * 60, "bold green")

        # Remote session self-exits to eliminate ghost sessions!
        self.write_terminal_log("=" * 60, "bold cyan")
        self.write_terminal_log("[SAFETY] Maintenance unlocked. Remote session self-exiting to prevent ghost operations...", "bold bright_cyan")
        self.write_terminal_log("=" * 60, "bold cyan")
        # Schedule clean exit so the message renders briefly before closing
        self.set_timer(1.2, self.stop_and_exit)


    def toggle_sf_blink(self) -> None:
        """Toggles the blink class on the app root if Shopfloor is disabled using a 4-second cycle (3s on, 1s off)."""
        is_remote_session = bool(os.environ.get("SSH_CLIENT") or os.environ.get("SSH_CONNECTION"))
        if self.is_debug_mode or is_remote_session:
            return
        app_root = self.query_one("#app-root")
        if not app_root.has_class("sf-disabled"):
            app_root.remove_class("blink")
            self._sf_blink_counter = 2
            return

        # 0: Off (add blink), 1, 2, 3, 4, 5: On (remove blink)
        if self._sf_blink_counter == 0:
            app_root.add_class("blink")
        else:
            app_root.remove_class("blink")

        self._sf_blink_counter = (self._sf_blink_counter + 1) % 6

    def install_signal_handlers(self) -> None:
        """Route terminal Ctrl+C/SIGINT through the same guarded quit dialog."""
        self._previous_sigint_handler = signal.getsignal(signal.SIGINT)

        def handle_sigint(_signum, _frame) -> None:
            self._sigint_pending = True

        signal.signal(signal.SIGINT, handle_sigint)

    def check_signal_quit_request(self) -> None:
        """Open the quit dialog from Textual's normal UI context after SIGINT."""
        if not self._sigint_pending:
            return
        self._sigint_pending = False
        self.action_request_quit()

    def on_unmount(self) -> None:
        """Restore the previous SIGINT handler and stop background IPC servers."""
        if hasattr(self, "_trigger_server") and self._trigger_server:
            with contextlib.suppress(Exception):
                self._trigger_server.stop()
                self._trigger_server = None
        if self._previous_sigint_handler is not None:
            with contextlib.suppress(Exception):
                signal.signal(signal.SIGINT, self._previous_sigint_handler)

    def setup_dashboard_flow(self) -> None:
        """Parses operational context and resolves exact execution metadata for display fields."""
        if self.context is None:
            return

        # Extract and map executable step identifiers
        self.test_steps, self.total_cycles, self.on_fail_steps, self.final_steps, self.post_run_steps = self.load_station_steps()
        self.current_cycle = 1
        
        self.update_info_display()
        self.rebuild_step_indexes()

    def update_info_display(self) -> None:
        """Updates the information box with current session metadata."""
        if self.context is None:
            return

        # 1. Extract context strings
        station_name = self.context.get("STATION_NAME", "Unknown")
        project_name = self.context.get("PROJECT_NAME", "Unknown")
        workspace_root = Path(self.context.get("WORKSPACE_ROOT", Path.cwd()))
        project_dir = Path(self.context.get("PROJECT_DIR") or (workspace_root / project_name))
        
        # 2. Parse version.yaml configuration file dynamically
        from sapas.core.utils import resolve_script_version
        script_version = resolve_script_version(project_dir, fallback=self.context.get("SCRIPT_VERSION"))
        self.context.set("SCRIPT_VERSION", script_version)

        # 3. Calculate target test flow layout descriptor
        requested_flow = self.args.test_flow or self.context.env.get("TEST_FLOW") or f"{station_name}.flow"

        # 4. Check Shopfloor status
        sf_enabled = self.context.get("ENABLE_SHOPFLOOR", False)
        sf_status = "Enabled" if sf_enabled else "Disabled"
        
        # Apply visual indicator to app root
        app_root = self.query_one("#app-root")
        is_remote_session = bool(os.environ.get("SSH_CLIENT") or os.environ.get("SSH_CONNECTION"))
        client_ip = os.environ.get("SSH_CLIENT", "").split()[0] if os.environ.get("SSH_CLIENT") else "Remote"
        
        if not self.is_debug_mode:
            app_root.remove_class("sf-enabled", "sf-disabled")
            if sf_enabled:
                if is_remote_session:
                    app_root.border_subtitle = f" 🌐 REMOTE SSH SESSION ({client_ip}) "
                else:
                    app_root.border_subtitle = ""
                app_root.border_title = ""
            else:
                app_root.add_class("sf-disabled")
                if is_remote_session:
                    app_root.border_subtitle = f" 🌐 REMOTE ({client_ip}) | SHOPFLOOR DISABLED "
                else:
                    app_root.border_subtitle = " SHOPFLOOR DISABLED "
                app_root.border_title = ""

        # 5. Construct metadata text string using left-aligned factory guidelines
        info_text = (
            f"Project: {project_name}\n"
            f"Station: {station_name} ▸ {requested_flow}\n"
            f"Version: {script_version}"
        )
        self.query_one("#info-value", Static).update(info_text)
        
        # 5. Update header title and sub_title with colors and symbols
        self.title = Text.assemble(("Sapas TUI ", "bold cyan"), ("Tester", "bold"))
        if not self.is_debug_mode:
            self.sub_title = Text.assemble(
                ("❱❱ ", "bold yellow"),
                (f"Cycle {self.current_cycle}/{self.total_cycles}", "bold yellow"),
                (" ❰❰", "bold yellow")
            )

    def load_station_steps(self) -> tuple[list[TestStep], int, list[TestStep], list[TestStep]]:
        """Loads and filters valid steps from target flow configurations via FlowLoader."""
        if self.context is None:
            return [], 1, [], []

        workspace_root = Path(self.context.get("WORKSPACE_ROOT", Path.cwd()))
        project_name = self.context.get("PROJECT_NAME")
        station_name = self.context.get("STATION_NAME")
        requested_flow = self.args.test_flow or self.context.env.get("TEST_FLOW") or f"{station_name}.flow"
        flow_dir = workspace_root / project_name / "flows"
        flow_path = flow_dir / requested_flow

        if not flow_path.exists():
            matches = [path for path in flow_dir.glob("*.flow") if path.name.lower() == requested_flow.lower()]
            if matches:
                flow_path = matches[0]

        cycle_count, flow_items, failure_cleanup_items, final_cleanup_items, post_run_items = FlowLoader().load_flow(str(flow_path))
        self.resolved_flow_path = flow_path
        steps = parse_flow_tree(flow_items, is_on_fail=False)
        on_fail_steps = parse_flow_tree(failure_cleanup_items, is_on_fail=True, prefix_code="F")
        final_steps = parse_flow_tree(final_cleanup_items, is_on_fail=False, prefix_code="E")
        post_run_steps = parse_flow_tree(post_run_items, is_on_fail=False, prefix_code="P")
        return steps, cycle_count, on_fail_steps, final_steps, post_run_steps

    def on_resize(self, event: Resize) -> None:
        """Handles screen resizing callbacks dynamically."""
        self.apply_responsive_layout(event.size.width)

    def apply_responsive_layout(self, width: int) -> None:
        """Injects responsive layout classes into screen objects based on cell width metrics."""
        self.screen.set_class(width < 100, "narrow")

    def action_focus_serial(self) -> None:
        """Action handler to focus on the serial number input field."""
        self.focus_serial_input()

    def action_cycle_theme(self) -> None:
        """Cycle through the registered available themes."""
        themes = list(self.available_themes.keys())
        if not themes:
            return
        try:
            current_index = themes.index(self.theme)
        except ValueError:
            current_index = 0
        next_index = (current_index + 1) % len(themes)
        self.theme = themes[next_index]
        self.write_terminal_log(f"[INFO] Theme switched to: {self.theme}")

    def action_request_quit(self) -> None:
        """Ask the operator to confirm before stopping execution and closing the TUI."""
        if any(isinstance(screen, QuitConfirmScreen) for screen in self.screen_stack):
            return
        self.push_screen(QuitConfirmScreen(), self.handle_quit_confirmation)

    def action_toggle_device_manager(self) -> None:
        """Toggle the Device Manager overlay screen."""
        for screen in self.screen_stack:
            if isinstance(screen, DeviceManagerScreen):
                self.pop_screen()
                return
        self.push_screen(DeviceManagerScreen())

    def action_toggle_station_monitor(self) -> None:
        """Toggle the Station Environment Monitor overlay screen."""
        for screen in self.screen_stack:
            if isinstance(screen, StationMonitorScreen):
                self.pop_screen()
                return
        self.push_screen(StationMonitorScreen(context=self.context))

    def action_toggle_debug_mode(self) -> None:
        """Toggle Debug Mode on or off."""
        if self.is_testing:
            self.write_terminal_log("[WARN] Cannot toggle Debug Mode while test is running.", "bold yellow")
            return
        if self.is_retesting:
            self.write_terminal_log("[WARN] Cannot toggle Debug Mode while re-test is in progress.", "bold yellow")
            return

        if not self.is_debug_mode:
            self.enter_debug_mode()
        else:
            self.request_exit_debug_mode()

    def enter_debug_mode(self) -> None:
        """Enables Debug Mode with strong visual warning, locked start/serial, and editor shortcuts."""
        self.is_debug_mode = True
        app_root = self.query_one("#app-root")
        app_root.remove_class("blink")
        app_root.add_class("debug-mode")
        is_remote_session = bool(os.environ.get("SSH_CLIENT") or os.environ.get("SSH_CONNECTION"))
        if is_remote_session:
            client_ip = os.environ.get("SSH_CLIENT", "").split()[0] if os.environ.get("SSH_CLIENT") else "Remote"
            app_root.border_subtitle = f" [!] REMOTE DEBUG MODE ({client_ip}) - PRESS ESC OR F7 TO EXIT [!] "
        else:
            app_root.border_subtitle = " [!] DEBUG MODE - PRESS ESC OR F7 TO EXIT [!] "

        # Lock Start button and Serial input to prevent accidental production runs during debug
        try:
            self.query_one("#start-button", Button).disabled = True
            self.query_one("#serial-input", Input).disabled = True
        except Exception:
            pass

        if self.is_emergency_brake_active:
            self.sub_title = Text.assemble(
                ("⚠️ [EMERGENCY BRAKE ACTIVE: EXECUTION BLOCKED] ⚠️ ", "bold white on red"),
                ("Press Esc/F7 to Exit", "bold yellow")
            )
            self.write_terminal_log("=" * 60, "bold red")
            self.write_terminal_log(">>> ENTERED DEBUG MODE (SAFETY LOCK ENGAGED) <<<", "bold red")
            self.write_terminal_log("[BLOCK] Station unlocked on-site. Step execution is BLOCKED until re-locked.", "bold yellow")
            self.write_terminal_log("=" * 60, "bold red")
        else:
            self.sub_title = Text.assemble(
                ("[! DEBUG MODE !] ", "bold bright_yellow"),
                ("Press 'r' to Run Step, 'e' for Editor, Esc/F7 to Exit", "bold yellow")
            )
            self.write_terminal_log("=" * 60, "bold bright_yellow")
            self.write_terminal_log(">>> ENTERED DEBUG MODE <<<", "bold bright_yellow")
            self.write_terminal_log("Select any step and press 'r' to test / run, 'e' for Editor, or Esc/F7 to exit.", "yellow")
            self.write_terminal_log("(Diagnostic run only - DUT test results and Shopfloor will NOT be modified)", "dim")
            self.write_terminal_log("=" * 60, "bold bright_yellow")

        try:
            self.query_one("#items-table", StepsTable).focus()
        except Exception:
            pass

    def action_handle_escape(self) -> None:
        """Handles Escape key: exits Debug Mode if active, or focuses serial input in normal mode."""
        if self.is_debug_mode:
            if self.is_retesting:
                self.write_terminal_log("[WARN] Cannot exit Debug Mode while re-test is in progress.", "bold yellow")
                return
            self.request_exit_debug_mode()
        else:
            self.focus_serial_input()

    def request_exit_debug_mode(self) -> None:
        """Prompts for rollback / keep decision if any files were modified in this debug session."""
        if self._session_modified_files:
            from sapas.tui.screens.rollback_dialog import RollbackConfirmScreen

            self.push_screen(
                RollbackConfirmScreen(
                    modified_files=list(self._session_modified_files),
                    on_decision=self._handle_rollback_decision,
                )
            )
        else:
            self.exit_debug_mode()

    def _handle_rollback_decision(self, keep_changes: bool) -> None:
        """Handles user choice on keeping or reverting debug session file modifications."""
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        if keep_changes:
            for fpath in list(self._session_modified_files):
                if fpath in self._session_snapshots:
                    orig_content = self._session_snapshots[fpath]
                    bak_path = fpath.with_name(f"{fpath.name}.{timestamp}.bak")
                    try:
                        bak_path.write_text(orig_content, encoding="utf-8")
                        self.write_terminal_log(
                            f"[AUDIT] Changes kept for '{fpath.name}'. Original backed up to '{bak_path.name}'",
                            "bold green",
                        )
                    except Exception as e:
                        self.write_terminal_log(f"[ERROR] Failed to create backup for '{fpath.name}': {e}", "bold red")
            self.write_terminal_log("[AUDIT] Debug session ended. Modifications committed.", "bold green")
        else:
            reloaded_yaml = False
            for fpath in list(self._session_modified_files):
                if fpath in self._session_snapshots:
                    orig_content = self._session_snapshots[fpath]
                    try:
                        fpath.write_text(orig_content, encoding="utf-8")
                        self.write_terminal_log(f"[AUDIT] Reverted '{fpath.name}' to clean original state.", "bold yellow")
                        if fpath.suffix.lower() in (".yaml", ".yml"):
                            reloaded_yaml = True
                    except Exception as e:
                        self.write_terminal_log(f"[ERROR] Failed to restore '{fpath.name}': {e}", "bold red")
            if reloaded_yaml:
                self.reload_context()
            self.write_terminal_log("[AUDIT] Debug session ended. Modifications cleanly reverted.", "bold yellow")

        self._session_modified_files.clear()
        self._session_snapshots.clear()
        self.exit_debug_mode()

    def exit_debug_mode(self, reason: str = "") -> None:
        """Exits Debug Mode and restores standard production layout."""
        self.is_debug_mode = False
        self._sf_blink_counter = 2
        app_root = self.query_one("#app-root")
        app_root.remove_class("debug-mode")
        is_remote_session = bool(os.environ.get("SSH_CLIENT") or os.environ.get("SSH_CONNECTION"))
        if is_remote_session:
            client_ip = os.environ.get("SSH_CLIENT", "").split()[0] if os.environ.get("SSH_CLIENT") else "Remote"
            app_root.border_subtitle = f" 🌐 REMOTE SSH SESSION ({client_ip}) "
        else:
            app_root.border_subtitle = ""

        # Unlock Start button and Serial input only if emergency brake is not active
        if not self.is_emergency_brake_active:
            try:
                self.query_one("#start-button", Button).disabled = False
                self.query_one("#serial-input", Input).disabled = False
            except Exception:
                pass

        # Reload flow and context to guarantee left table and runtime match disk
        self.reload_context()
        self.reload_flow()

        self.update_info_display()

        if reason:
            self.write_terminal_log(f"[INFO] Exited Debug Mode ({reason}).", "bold cyan")
        else:
            self.write_terminal_log("[INFO] Exited Debug Mode.", "bold cyan")

        if not self.is_emergency_brake_active:
            self.call_after_refresh(self.focus_serial_input)

    def action_debug_retest_step(self) -> None:
        """Triggered by pressing 'r' in Debug Mode to re-test any selected step (including PENDING)."""
        if not self.is_debug_mode:
            return
        if self.is_retesting or self.is_testing:
            self.write_terminal_log("[WARN] A test or re-test is already running.", "bold yellow")
            return

        if self.is_emergency_brake_active:
            self.bell()
            self.write_terminal_log("[BLOCK] EMERGENCY BRAKE ACTIVE! Station was unlocked on-site. Re-test blocked.", "bold red")
            self.write_terminal_log("        Run 'sapas guard lock' in another terminal to verify safety & resume.", "bold yellow")
            return

        from sapas.guard.lock_manager import ensure_remote_guard_lock
        auto_locked = ensure_remote_guard_lock()
        if auto_locked:
            self.write_terminal_log("[AUTO-GUARD] Remote execution detected without lock. Station Guard engaged on desktop!", "bold yellow")
        elif self.is_station_remote_locked:
            is_remote_session = bool(os.environ.get("SSH_CLIENT") or os.environ.get("SSH_CONNECTION"))
            if not is_remote_session:
                self.write_terminal_log("[BLOCK] Station is locked for remote maintenance! Local re-test blocked.", "bold red")
                return

        table = self.query_one("#items-table", StepsTable)
        cursor_row = table.cursor_row
        if cursor_row is None or not (0 <= cursor_row < len(table.ordered_rows)):
            self.write_terminal_log("[WARN] Please select a step from the list first.", "bold yellow")
            return

        row_key = table.ordered_rows[cursor_row].key.value
        all_steps = self.test_steps + self.on_fail_steps + self.final_steps + self.post_run_steps
        step = next((s for s in all_steps if s.row_key == row_key), None)
        if not step:
            if row_key in ("on_fail_separator", "final_separator", "post_run_separator"):
                self.write_terminal_log("[WARN] Section separator headers cannot be run.", "bold yellow")
            else:
                self.write_terminal_log(f"[WARN] Step not found for row {row_key}.", "bold yellow")
            return

        if step.is_condition:
            self.write_terminal_log("[WARN] Condition headers cannot be re-tested.", "bold yellow")
            return

        status = self.step_status.get(row_key, "PENDING")
        if status not in ("PASS", "FAIL", "PENDING"):
            self.write_terminal_log(
                f"[WARN] Step [{step.item_id}] status is '{status}'. Cannot be re-tested.",
                "bold yellow"
            )
            return

        if status == "PENDING":
            self.write_terminal_log(
                f"[INFO] Running PENDING step [{step.item_id}]. Ensure prior hardware prerequisites are ready.",
                "bold cyan"
            )

        asyncio.create_task(self.run_debug_single_step(step))

    def action_open_micro_editor(self) -> None:
        """Opens In-App Micro Editor for live inspection and modification in Debug Mode."""
        if not self.is_debug_mode:
            return

        from sapas.tui.screens.micro_editor import MicroEditorScreen

        table = self.query_one("#items-table", StepsTable)
        cursor_row = table.cursor_row
        selected_step = None
        selected_section = None
        all_steps = self.test_steps + self.on_fail_steps + self.final_steps + self.post_run_steps
        if cursor_row is not None and 0 <= cursor_row < len(table.ordered_rows):
            row_key = table.ordered_rows[cursor_row].key.value
            selected_step = next((s for s in all_steps if s.row_key == row_key), None)
            if not selected_step:
                if row_key == "on_fail_separator":
                    selected_section = "on_fail"
                elif row_key == "final_separator":
                    selected_section = "final"
                elif row_key == "post_run_separator":
                    selected_section = "post_run"

        self.push_screen(
            MicroEditorScreen(
                context=self.context,
                selected_step=selected_step,
                selected_section=selected_section,
                test_steps=all_steps,
                flow_path=self.resolved_flow_path,
                session_snapshots=self._session_snapshots,
                session_modified_files=self._session_modified_files,
                on_save_yaml=self.reload_context,
                on_save_flow=self.reload_flow,
            )
        )

    def reload_context(self) -> None:
        """Re-reads YAML configuration files and live hot-reloads them into self.context."""
        if not self.context:
            return
        try:
            from sapas.cli import find_site_infra, load_yaml

            workspace_root = Path(self.context.get("WORKSPACE_ROOT", Path.cwd()))
            project_name = self.context.get("PROJECT_NAME")
            station_name = self.context.get("STATION_NAME")

            infra_root, env = find_site_infra(workspace_root)
            project_dir = workspace_root / project_name
            station_path = project_dir / "stations" / station_name / "station.yaml"
            project_config_path = project_dir / "configs" / "project.yaml"

            station_var = load_yaml(station_path) if station_path.exists() else {}
            project_var = load_yaml(project_config_path) if project_config_path.exists() else {}

            self.context.reload_config(station_cfg=station_var, project_cfg=project_var, env_cfg=env)

            # Remote safety: enforce ENABLE_SHOPFLOOR = False even after hot-reloading YAML
            is_remote_session = bool(os.environ.get("SSH_CLIENT") or os.environ.get("SSH_CONNECTION"))
            from sapas.guard.lock_manager import is_locked
            if is_remote_session or is_locked():
                if self.context.get("ENABLE_SHOPFLOOR", False):
                    self.context.set("ENABLE_SHOPFLOOR", False)
                    self.write_terminal_log("[SECURITY] Remote session active: ENABLE_SHOPFLOOR forced to FALSE after config reload.", "bold yellow")

            self.update_info_display()
            self.write_terminal_log("[CONFIG] Live Hot-Reload: Updated configurations merged into context.", "bold cyan")
        except Exception as e:
            self.write_terminal_log(f"[CONFIG] Hot-reload error: {e}", "bold red")

    def reload_flow(self) -> str | None:
        """Re-parses the active flow file from disk and live hot-reloads the test items table."""
        try:
            # 1. Reload flow steps from disk
            steps, cycle_count, on_fail_steps, final_steps, post_run_steps = self.load_station_steps()
            self.test_steps = steps
            self.total_cycles = cycle_count
            self.on_fail_steps = on_fail_steps
            self.final_steps = final_steps
            self.post_run_steps = post_run_steps
            self.rebuild_step_indexes()

            # 2. Synchronize step_status: preserve status for matching row_keys, initialize new ones
            new_step_status = {}
            for step in self.test_steps + self.on_fail_steps + self.final_steps + self.post_run_steps:
                new_step_status[step.row_key] = self.step_status.get(step.row_key, get_default_step_status(step))
            self.step_status = new_step_status

            # 3. Re-render table on left panel
            table = self.query_one("#items-table", StepsTable)
            table.render_steps(
                self.test_steps,
                self.step_status,
                on_fail_steps=self.on_fail_steps,
                final_steps=self.final_steps,
                post_run_steps=self.post_run_steps,
                is_fail_active=self.is_in_fail_block,
            )

            # 4. Refresh info display
            self.update_info_display()
            self.write_terminal_log("[FLOW] Live Hot-Reload: Test flow steps reloaded and table refreshed.", "bold cyan")
            return None
        except Exception as e:
            err_msg = str(e)
            self.write_terminal_log(f"[FLOW] Error reloading flow: {err_msg}", "bold red")
            return err_msg

    async def run_debug_single_step(self, step: TestStep) -> None:
        """Executes a single test step in background for diagnosis without altering DUT status."""
        self.is_retesting = True
        self.write_terminal_log("=" * 60, "bold cyan")
        self.write_terminal_log(f"[DEBUG RUN] Step [{step.item_id}] {step.item_label}", "bold cyan")
        self.write_terminal_log("(Diagnostic run only - DUT test results and state will NOT be modified)", "dim cyan")
        self.write_terminal_log("=" * 60, "bold cyan")

        return_code = -1
        try:
            return_code = await run_single_step_in_daemon_thread(
                context=self.context,
                cli_args=self.args,
                step=step,
                emit_line_cb=self.emit_from_worker,
                call_from_thread_fn=self.call_from_thread,
            )
        except Exception as e:
            self.write_terminal_log(f"[ERROR] Exception during debug re-test: {e}", "bold red")
            return_code = -1
        finally:
            self.is_retesting = False

        status_str = "PASS" if return_code == 0 else f"FAIL (code={return_code})"
        style_str = "bold green" if return_code == 0 else "bold red"
        self.write_terminal_log("=" * 60, style_str)
        self.write_terminal_log(f"[DEBUG FINISHED] Step [{step.item_id}] Result: {status_str}", style_str)
        self.write_terminal_log("=" * 60, style_str)

    def handle_quit_confirmation(self, confirmed: bool) -> None:
        """Handle operator confirmation result from the quit dialog."""
        if confirmed:
            self.stop_and_exit()
        else:
            self.call_after_refresh(self.focus_serial_input)

    def stop_and_exit(self) -> None:
        """Exit after raising a cooperative stop request for any active runner."""
        self._abort_ui = True
        self._request_runner_stop()
        self.exit()

    def _request_runner_stop(self) -> None:
        """Signal the in-process runner to stop without creating external stop files."""
        if self.context is not None:
            self.context.set("STOP_REQUESTED", True)

    def focus_serial_input(self) -> None:
        """Sets cursor focus directly onto the primary interactive text entry component."""
        serial_input = self.query_one("#serial-input", Input)
        if not serial_input.disabled:
            serial_input.focus()

    def reset_station_view(self, *, clear_log: bool) -> None:
        """Wipes terminal panels to bring the view back to a clean standby state."""
        self.started_at = None
        self.running_step_key = None
        self.stop_requested = False
        self.is_in_fail_block = False
        self.is_in_final_block = False
        self.is_in_post_run_block = False
        self.has_failed_in_cycle = False
        self.rebuild_step_indexes()
        self.step_status = {
            step.row_key: get_default_step_status(step)
            for step in self.test_steps + self.on_fail_steps + self.final_steps + self.post_run_steps
        }
        try:
            table = self.query_one("#items-table", StepsTable)
            table.clear_skip_reasons()
            table.reset_on_fail_separator()
            self.query_one("#step-detail-bar", Static).update("Select a step to view details")
        except Exception:
            pass
        self.render_items_list()

        if clear_log:
            self.query_one("#live-log", LogView).clear()
            self.write_log("Station ready. Awaiting Serial Number input.", "dim")

        self.query_one("#error-code", Static).remove_class("fail", "running", "pass", "check")
        self.query_one("#error-code", Static).update("")
        self.query_one("#elapsed-time", Digits).update("00:00:00")
        self.set_result_banner("")

    def set_error_code(self, value: str, state: str = "") -> None:
        """Updates display contents and shifts background styles on the error status indicator."""
        error_widget = self.query_one("#error-code", Static)
        error_widget.remove_class("fail", "running", "pass", "check")
        if state:
            error_widget.add_class(state)
        
        # Convert ASCII alphanumeric characters to full-width (2-cell width) for wider visual presence
        val_str = str(value or "")
        if val_str:
            fullwidth_chars = []
            for ch in val_str:
                code = ord(ch)
                if 0x21 <= code <= 0x7E:
                    fullwidth_chars.append(chr(code + 0xFEE0))
                else:
                    fullwidth_chars.append(ch)
            display_val = "".join(fullwidth_chars)
        else:
            display_val = ""

        error_widget.update(Text(display_val, style="bold"))

    def render_items_list(self) -> None:
        """Renders out clean alphanumeric step identifiers within the diagnostic item view panel."""
        self.query_one("#items-table", StepsTable).render_steps(
            self.test_steps,
            self.step_status,
            on_fail_steps=self.on_fail_steps,
            final_steps=self.final_steps,
            post_run_steps=self.post_run_steps,
            is_fail_active=self.is_in_fail_block,
        )

    def set_step_status(self, row_key: str, status: str) -> None:
        """Updates internal dictionary keys and triggers state re-renders for test list cells."""
        self.query_one("#items-table", StepsTable).update_step_status(
            row_key,
            status,
            self.test_steps,
            self.step_status,
            on_fail_steps=self.on_fail_steps,
            final_steps=self.final_steps,
            post_run_steps=self.post_run_steps,
        )
        if getattr(self, "currently_highlighted_row_key", None) == row_key:
            self._update_step_detail_bar(row_key)

    def item_lookup_keys(self, item: str) -> list[str]:
        """Returns stable lookup aliases for flow items whose log text may be normalized."""
        keys = [item]
        with contextlib.suppress(ValueError):
            value = float(item)
            for key in (str(value), str(int(value)) if value.is_integer() else None):
                if key is not None and key not in keys:
                    keys.append(key)
        return keys

    def rebuild_step_indexes(self) -> None:
        """Build repeat-safe lookup maps for the current flow display rows."""
        self.step_index_by_runner_index = {}
        self.pending_step_ids_by_item = {}
        for step in self.test_steps:
            if step.is_condition:
                continue
            self.step_index_by_runner_index[step.runner_index] = step.item_id
            for key in self.item_lookup_keys(step.flow_item):
                self.pending_step_ids_by_item.setdefault(key, []).append(step.item_id)
        self.rebuild_on_fail_indexes()
        self.rebuild_final_indexes()
        self.rebuild_post_run_indexes()

    def rebuild_on_fail_indexes(self) -> None:
        """Build lookup maps for the on_fail cleanup steps."""
        self.pending_on_fail_ids_by_item = {}
        for step in self.on_fail_steps:
            if step.is_condition:
                continue
            for key in self.item_lookup_keys(step.flow_item):
                self.pending_on_fail_ids_by_item.setdefault(key, []).append(step.item_id)

    def rebuild_final_indexes(self) -> None:
        """Build lookup maps for the final cleanup steps."""
        self.pending_final_ids_by_item = {}
        for step in self.final_steps:
            if step.is_condition:
                continue
            for key in self.item_lookup_keys(step.flow_item):
                self.pending_final_ids_by_item.setdefault(key, []).append(step.item_id)

    def rebuild_post_run_indexes(self) -> None:
        """Build lookup maps for the post_run archival/cleanup steps."""
        self.pending_post_run_ids_by_item = {}
        for step in self.post_run_steps:
            if step.is_condition:
                continue
            for key in self.item_lookup_keys(step.flow_item):
                self.pending_post_run_ids_by_item.setdefault(key, []).append(step.item_id)

    def pop_next_pending_step(self, item: str) -> str | None:
        """Returns the next pending row for repeated flow items while preserving execution order."""
        for key in self.item_lookup_keys(item):
            candidates = self.pending_step_ids_by_item.get(key, [])
            while candidates:
                row_key = candidates.pop(0)
                if self.step_status.get(row_key) == "PENDING":
                    return row_key
        return None

    def pop_next_pending_on_fail_step(self, item: str) -> str | None:
        """Returns the next pending row for on_fail cleanup steps while preserving execution order."""
        for key in self.item_lookup_keys(item):
            candidates = self.pending_on_fail_ids_by_item.get(key, [])
            while candidates:
                row_key = candidates.pop(0)
                if self.step_status.get(row_key) == "PENDING":
                    return row_key
        return None

    def pop_next_pending_final_step(self, item: str) -> str | None:
        """Returns the next pending row for final cleanup steps while preserving execution order."""
        for key in self.item_lookup_keys(item):
            candidates = self.pending_final_ids_by_item.get(key, [])
            while candidates:
                row_key = candidates.pop(0)
                if self.step_status.get(row_key) == "PENDING":
                    return row_key
        return None

    def pop_next_pending_post_run_step(self, item: str) -> str | None:
        """Returns the next pending row for post_run archival steps while preserving execution order."""
        for key in self.item_lookup_keys(item):
            candidates = self.pending_post_run_ids_by_item.get(key, [])
            while candidates:
                row_key = candidates.pop(0)
                if self.step_status.get(row_key) == "PENDING":
                    return row_key
        return None

    def update_elapsed(self) -> None:
        """Periodic clock callback displaying accurate test execution time deltas."""
        if self.started_at is None or not self.is_testing:
            return
        elapsed = (datetime.now() - self.started_at).total_seconds()
        hours, remainder = divmod(elapsed, 3600)
        minutes, seconds = divmod(remainder, 60)
        self.query_one("#elapsed-time", Digits).update(f"{int(hours):02d}:{int(minutes):02d}:{int(seconds):02d}")

    def write_log(self, message: str, style: str = "") -> None:
        """Applies advanced regular expression highlight parsing to live engine output lines."""
        self.query_one("#live-log", LogView).write_log(message, style)

    def write_terminal_log(self, message: str, style: str = "") -> None:
        """Writes message logs and updates item metrics simultaneously."""
        if self._abort_ui:
            return
        if not self.is_debug_mode:
            self.log_interceptor.feed_line(message)
        self.write_log(message, style)

    def emit_from_worker(self, message: str, style: str = "") -> None:
        """Safely passes incoming background worker thread messages into the TUI main loop thread."""
        if self._abort_ui:
            return
        self.call_from_thread(self.write_terminal_log, message, style)

    def reset_cycle_view(self) -> None:
        """Resets the UI state for a new cycle within the same test session."""
        self.running_step_key = None
        self.is_in_fail_block = False
        self.is_in_final_block = False
        self.is_in_post_run_block = False
        self.has_failed_in_cycle = False
        self.rebuild_step_indexes()
        self.step_status = {
            step.row_key: get_default_step_status(step)
            for step in self.test_steps + self.on_fail_steps + self.final_steps + self.post_run_steps
        }
        try:
            table = self.query_one("#items-table", StepsTable)
            table.clear_skip_reasons()
            table.reset_on_fail_separator()
            self.query_one("#step-detail-bar", Static).update("Select a step to view details")
        except Exception:
            pass
        self.render_items_list()

        # Reset error code and banner for the new cycle
        self.set_error_code("RUNNING", "running")
        self.set_result_banner("")

    def set_result_banner(self, result: str) -> None:
        """Toggles layout classes and maps visibility flags for overlay pass/fail result banners."""
        banner = self.query_one("#result-banner", Static)
        banner.remove_class("active", "pass", "fail", "check")
        if not result:
            box = banner
            box.update("")
            return
        banner.add_class("active")
        if result == "PASS":
            banner.add_class("pass")
        elif result == "CHECK":
            banner.add_class("check")
        else:
            banner.add_class("fail")
        banner.update(self.make_result_banner(result))

    def make_result_banner(self, result: str) -> Text:
        """Formats the textual payload string displayed inside overlay banners using Rich Text."""
        sn = getattr(self.args, "serialNumber", "N/A") or "N/A"
        
        if result == "PASS":
            color = "bold green"
            symbol = PASS_SYMBOL
            status_text = "UNIT ACCEPTED"
        elif result == "CHECK":
            color = "bold yellow"
            symbol = "\u26a0"
            status_text = "MANUAL CHECK REQUIRED"
        else:
            color = "bold red"
            symbol = FAIL_SYMBOL
            status_text = "UNIT REJECTED"
        
        res = Text()
        res.append(f"{result}  ", style=color)
        res.append(f"[{sn}]  ", style="bold")
        res.append(f"{symbol}  {status_text}", style=color)
        return res

    @on(Input.Submitted, "#serial-input")
    def on_serial_submitted(self, event: Input.Submitted) -> None:
        """Listens for enter key submissions inside input boxes."""
        self.start_cycle(event.value.strip())

    @on(Button.Pressed, "#start-button")
    def on_start_pressed(self) -> None:
        """Listens for active clicks targeting the primary cycle action button."""
        if self.is_testing:
            self.request_test_stop()
            return
        sn = self.query_one("#serial-input", Input).value.strip()
        if not sn:
            self.focus_serial_input()
            return
        self.start_cycle(sn)

    @on(events.Enter, "#start-button")
    def on_start_button_enter(self) -> None:
        """Focus the start/stop button when mouse hovers over it in standby mode."""
        if self.is_testing:
            return
        start_button = self.query_one("#start-button", Button)
        if not start_button.disabled:
            start_button.can_focus = True
            start_button.focus()

    @on(events.Leave, "#start-button")
    def on_start_button_leave(self) -> None:
        """Remove focus and restore safety when mouse leaves the button."""
        start_button = self.query_one("#start-button", Button)
        if self.is_testing:
            start_button.can_focus = False
            if self.focused is start_button:
                try:
                    self.query_one("#items-table", StepsTable).focus()
                except Exception:
                    self.set_focus(None)
        else:
            if self.focused is start_button:
                self.focus_serial_input()

    def request_test_stop(self) -> None:
        """Raise a cooperative stop request while keeping the dashboard open."""
        if self.stop_requested:
            return
        self.stop_requested = True
        if self.context is not None:
            self.context.set("STOP_REQUESTED", True)
        self.set_error_code("STOPPING", "running")
        start_button = self.query_one("#start-button", Button)
        start_button.label = "Stopping"
        start_button.can_focus = False
        self.write_terminal_log("Stop requested by operator. Waiting for current item to complete.", "bold yellow")
        try:
            self.query_one("#items-table", StepsTable).focus()
        except Exception:
            self.set_focus(None)

    def _handle_trigger_action(self, action: str, payload: dict) -> dict:
        """Dispatches external IPC commands (start, stop, status)."""
        if action == ACTION_STATUS:
            state = "TESTING" if self.is_testing else ("EMERGENCY_BRAKE" if self.is_emergency_brake_active else ("LOCKED" if self.is_station_remote_locked else ("DEBUG" if self.is_debug_mode else "IDLE")))
            elapsed_str = f"{(datetime.now() - self.started_at).total_seconds():.1f}s" if self.is_testing and self.started_at else ""
            return {
                "status": STATUS_OK,
                "state": state,
                "sn": getattr(self.args, "serialNumber", "") or "",
                "elapsed": elapsed_str,
                "is_testing": self.is_testing,
                "is_locked": self.is_station_remote_locked,
                "is_emergency": self.is_emergency_brake_active,
                "is_debug": self.is_debug_mode,
            }
        elif action == ACTION_STOP:
            if not self.is_testing:
                return {"status": STATUS_OK, "message": "No test running to stop."}
            self.call_from_thread(self.request_test_stop)
            return {"status": STATUS_OK, "message": "Stop requested."}
        elif action == ACTION_START:
            caller = payload.get("caller", {}) if isinstance(payload, dict) else {}
            caller_is_ssh = caller.get("is_ssh", False)
            caller_ip = caller.get("ip", "Unknown IP")

            if self.is_emergency_brake_active:
                return {"status": STATUS_BLOCKED, "error": "EMERGENCY BRAKE ACTIVE! Station is unlocked on-site."}

            # Industrial Safety Interlock:
            # Remote trigger via SSH while station is in local production mode (not locked) is strictly forbidden!
            if caller_is_ssh and not self.is_station_remote_locked:
                self.bell()
                self.write_terminal_log("!" * 70, "bold red")
                self.write_terminal_log(f" [SAFETY ALERT] Blocked unlocked remote SSH trigger attempt from {caller_ip}!", "bold white on red")
                self.write_terminal_log("                Remote actuation without Station Guard lock is strictly forbidden.", "bold yellow")
                self.write_terminal_log("!" * 70, "bold red")

                active_sn = getattr(self.args, "serialNumber", "") or ""
                elapsed_str = f"{(datetime.now() - self.started_at).total_seconds():.1f}s" if self.is_testing and self.started_at else ""

                if self.is_testing:
                    error_msg = (
                        f"\n  [bold white on red] [!] ON-SITE TEST IN PROGRESS - FIXTURE OCCUPIED [/]\n\n"
                        f"  * Current Status : [bold white on red] RUNNING TEST [/] (Local operator actively testing)\n"
                        f"  * Active Serial  : [bold bright_cyan]{active_sn}[/]\n"
                        f"  * Elapsed Time   : [bold bright_yellow]{elapsed_str}[/]\n\n"
                        f"  [bold yellow]SAFETY INTERLOCK:[/] Remote trigger via SSH (from {caller_ip}) is strictly forbidden\n"
                        f"  while station is in local production mode without Station Guard lock.\n\n"
                        f"  [bold white on red] ATTENTION [/] [bold bright_yellow]DO NOT INTERFERE:[/] An on-site operator is currently working at this fixture.\n"
                        f"  Please do [bold red]NOT[/] interrupt or run 'sapas guard lock' until the ongoing test finishes!"
                    )
                else:
                    error_msg = (
                        f"SAFETY HAZARD: Remote trigger via SSH (from {caller_ip}) is strictly forbidden "
                        f"while station is in local production mode without Station Guard lock!\n\n"
                        f"  * Station Status : [dim]IDLE (Standby for local operator)[/]\n"
                        f"  [bold yellow]=> Action Required:[/] Please run [bold green]'sapas guard lock'[/] first to alert on-site personnel before remote actuation."
                    )

                return {
                    "status": STATUS_BLOCKED,
                    "error": error_msg,
                    "is_testing": self.is_testing,
                    "sn": active_sn,
                    "elapsed": elapsed_str,
                }

            if self.is_station_remote_locked:
                is_remote_session = bool(os.environ.get("SSH_CLIENT") or os.environ.get("SSH_CONNECTION"))
                if not is_remote_session and not caller_is_ssh:
                    return {"status": STATUS_BLOCKED, "error": "Station is locked for remote maintenance."}
            if self.is_debug_mode:
                return {"status": STATUS_BLOCKED, "error": "Station is in Debug Mode."}
            if self.is_testing:
                active_sn = getattr(self.args, "serialNumber", "") or ""
                elapsed_str = f"{(datetime.now() - self.started_at).total_seconds():.1f}s" if self.is_testing and self.started_at else ""
                details = []
                if active_sn:
                    details.append(f"SN: {active_sn}")
                if elapsed_str:
                    details.append(f"elapsed {elapsed_str}")
                detail_str = f" ({', '.join(details)})" if details else ""
                return {
                    "status": STATUS_BUSY,
                    "error": f"A test is already running{detail_str}.",
                    "sn": active_sn,
                    "elapsed": elapsed_str,
                }

            sn = payload.get("sn", "")
            self.call_from_thread(self.start_cycle, sn, True)
            return {
                "status": STATUS_OK,
                "message": f"Test cycle started with SN='{sn}'" if sn else "Test cycle started in Lazy SN mode"
            }
        else:
            return {"status": STATUS_ERROR, "error": f"Unknown trigger action: {action}"}

    def start_cycle(self, serial_number: str = "", allow_lazy: bool = False) -> None:
        """Validates current state constraints before spawning execution cycles."""
        clean_sn = serial_number.strip() if serial_number else ""
        if self.is_emergency_brake_active:
            self.bell()
            self.write_terminal_log("[BLOCK] EMERGENCY BRAKE ACTIVE! Station was unlocked on-site. Test execution blocked.", "bold red")
            self.write_terminal_log("        Run 'sapas guard lock' in another terminal to verify safety & resume.", "bold yellow")
            self.focus_serial_input()
            return

        from sapas.guard.lock_manager import ensure_remote_guard_lock
        auto_locked = ensure_remote_guard_lock()
        if auto_locked:
            self.write_terminal_log("[AUTO-GUARD] Remote execution detected without lock. Station Guard engaged on desktop!", "bold yellow")
        elif self.is_station_remote_locked:
            is_remote_session = bool(os.environ.get("SSH_CLIENT") or os.environ.get("SSH_CONNECTION"))
            if not is_remote_session:
                self.write_terminal_log("[BLOCK] Station is locked for remote maintenance! Local test execution blocked.", "bold red")
                self.focus_serial_input()
                return
        if self.is_testing:
            self.focus_serial_input()
            return
        if not clean_sn and not allow_lazy:
            self.focus_serial_input()
            return
        if self.is_debug_mode:
            self.write_terminal_log("[WARN] Production test is locked in Debug Mode. Press F7 to exit first.", "bold yellow")
            self.focus_serial_input()
            return
        self._abort_ui = False
        # Move focus immediately away from input/buttons to prevent accidental double-Enter triggers
        try:
            self.query_one("#items-table", StepsTable).focus()
        except Exception:
            self.set_focus(None)
        target_sn = clean_sn if clean_sn else "[SCANNING...]"
        self.is_lazy_sn = not clean_sn
        self._cycle_task = asyncio.create_task(self.run_station_cycle(target_sn))

    async def run_station_cycle(self, serial_number: str) -> None:
        """Core Orchestrator Loop: Executes a full automated production-line cycle flow safely."""
        self.is_testing = True
        self.stop_requested = False
        serial_input = self.query_one("#serial-input", Input)
        start_button = self.query_one("#start-button", Button)
        start_button.can_focus = False
        serial_input.disabled = True
        start_button.disabled = False
        start_button.label = "Stop"

        # Explicitly move focus to #items-table so Enter/Space keys cannot trigger Stop button
        try:
            self.query_one("#items-table", StepsTable).focus()
        except Exception:
            self.set_focus(None)

        self.reset_station_view(clear_log=True)
        self.args.serialNumber = serial_number
        self.update_info_display()

        serial_input.value = serial_number
        self.started_at = datetime.now()
        self.set_error_code("RUNNING", "running")
        if serial_number == "[SCANNING...]":
            self.write_terminal_log("External trigger received: Lazy SN mode active (waiting for barcode scan)...", "bold cyan")
        else:
            self.write_terminal_log(f"Serial Number accepted: {serial_number}", "bold")
        self.write_terminal_log("Station interlock engaged. Real Sapas flow started.", "yellow")

        # Offload synchronous execution without blocking Textual's message pump or app shutdown.
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        try:
            final_status, context = await run_flow_in_daemon_thread(
                args=self.args,
                context=self.context,
                serial_number=serial_number,
                timestamp=timestamp,
                emit_line_cb=self.emit_from_worker,
                stop_requested=self.stop_requested,
                abort_requested_cb=lambda: self._abort_ui,
                call_from_thread_fn=self.call_from_thread,
                on_context_created=self._handle_context_created
            )
        except Exception as e:
            import traceback
            self.write_terminal_log(f"[ERROR] Exception in runner thread: {e}", "bold red")
            self.write_terminal_log(traceback.format_exc(), "bold red")
            final_status = "FAIL"
            context = self.context

        end_time = datetime.now()
        exact_elapsed = (end_time - self.started_at).total_seconds()
        
        # Guarantee precision updates for terminal clock views upon completion
        hours, remainder = divmod(exact_elapsed, 3600)
        minutes, seconds = divmod(remainder, 60)
        self.query_one("#elapsed-time", Digits).update(f"{int(hours):02d}:{int(minutes):02d}:{int(seconds):02d}")

        self.context = context
        if context:
            final_sn = str(context.get("SERIAL_NUMBER") or "").strip()
            current_ui_sn = str(getattr(self.args, "serialNumber", "") or "").strip()
            if final_sn and final_sn not in ("[SCANNING...]", "WAITING_SN") and current_ui_sn in ("", "[SCANNING...]", "WAITING_SN"):
                self.args.serialNumber = final_sn
                serial_input.value = final_sn
                self.update_info_display()

        # Process final evaluation results and trigger appropriate TUI styling
        error_code = context.get("ERROR_CODE", final_status) if context else final_status
        if final_status == "PASS":
            self.set_error_code(str(error_code or "PASS"), "pass")
            self.set_result_banner("PASS")
            if not self.has_failed_in_cycle and not self.stop_requested:
                try:
                    table = self.query_one("#items-table", StepsTable)
                except Exception:
                    table = None
                for step in self.on_fail_steps:
                    if self.step_status.get(step.row_key) == "PENDING":
                        self.set_step_status(step.row_key, "SKIP")
                        if table:
                            table.set_skip_reason(step.row_key, "All tests passed (no failure occurred in main flow)")
        elif final_status == "STOP":
            self.set_error_code(str(error_code or "STOP"), "fail")
            self.set_result_banner("FAIL")
            for step in self.test_steps + self.on_fail_steps + self.final_steps + self.post_run_steps:
                if self.step_status.get(step.row_key) == "RUNNING":
                    self.set_step_status(step.row_key, "STOP")
        elif final_status == "CHECK":
            self.set_error_code(str(error_code or "CHECK"), "check")
            self.set_result_banner("CHECK")
        else:
            error_code = str(error_code or "UNKNOWN")
            self.set_error_code(error_code, "fail")
            self.set_result_banner("FAIL")

        # Keep the final status banner visible and UI locked before unlocking input for the next scan
        await asyncio.sleep(1.8)

        serial_input.value = ""
        start_button.label = "Start"
        self.is_testing = False

        if not self.is_emergency_brake_active:
            serial_input.disabled = False
            start_button.disabled = False
            start_button.can_focus = True
            self.call_after_refresh(self.focus_serial_input)
        else:
            serial_input.disabled = True
            start_button.disabled = True
            start_button.can_focus = False


if __name__ == "__main__":
    SapasDashboard().run()
