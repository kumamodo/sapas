import os
import csv
import sys
import time
import math
import yaml
import shlex
import shutil
import logging
import argparse
import contextlib
import subprocess

from argparse import Namespace
from datetime import datetime, timedelta
from pathlib import Path
from sapas.core.flow_loader import FlowLoader
from sapas.modules.message import Message
from sapas.engine.script_executor import ScriptExecutor
from sapas.modules.log import _log, log_banner, info, warn, error
from sapas.core.utils import resolve_user_script
from sapas.core.prompt import show_operator_prompt


class PromptParser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


class Runner():
    def __init__(self, context):
        self.ctx = context
        self.executor = ScriptExecutor()
        self.step_timings: list[dict] = []

        raw_root = self.ctx.get('WORKSPACE_ROOT')
        self.workspace_root = Path(raw_root) if raw_root else Path.cwd()

        self.project_name = self.ctx.get("PROJECT_NAME")
        self.station_name = self.ctx.get("STATION_NAME")

        self.station_start_time = 0.0
        self.station_timeout = 0.0
        self._timeout_logged = False
        self._if_branch_stack: list[dict] = []
        self.cycle = 1
        self.post_run_list: list = []

    def _is_timeout(self) -> bool:
        if self.station_timeout > 0 and self.station_start_time > 0:
            elapsed = time.time() - self.station_start_time
            if elapsed > self.station_timeout:
                if not self._timeout_logged:
                    error(
                        f"Station execution timeout detected! Spent {elapsed:.1f}s (Limit: {self.station_timeout:.1f}s), stopping test.",
                        tag='RUNNER'
                    )
                    self._timeout_logged = True
                self.ctx.set('ERROR_CODE', 'STATION_TIMEOUT')
                self.ctx.set('ERROR_DESCRIPTION', f'Station timeout exceeded ({self.station_timeout}s)')
                return True
        return False

    def _is_stop_requested(self) -> bool:
        if self._is_timeout():
            return True
        if self.ctx.get('STOP_REQUESTED', False):
            info("STOP_REQUESTED detected, stopping test.", tag='RUNNER')
            return True
        from sapas.guard.lock_manager import get_override_event
        override_evt = get_override_event()
        if override_evt:
            error(
                f"[EMERGENCY BRAKE] Station forcefully unlocked on-site ({override_evt.get('reason')}). Stopping test immediately!",
                tag='RUNNER'
            )
            self.critical_error = True
            self.ctx.set('ERROR_CODE', 'EMERGENCY_STOP')
            self.ctx.set('ERROR_DESCRIPTION', f"On-site override: {override_evt.get('reason')}")
            return True
        if self.stop_test_file_path.is_file():
            info("stop.test detected, stopping test.", tag='RUNNER')
            return True
        return False

    def _should_abort_critical(self) -> bool:
        if not self.critical_error:
            return False
        return self.ctx.get('IS_EXCEPTION_STOP', True)

    def _execute_script_item(self, item_str: str):
        parts = shlex.split(item_str)
        if not parts:
            return None
        script_name = parts[0]
        script_args = parts[1:]

        script_path = resolve_user_script(script_name, self.project_name, workspace_root=self.workspace_root)
        if script_path is None:
            error(f"Script not found: {item_str}", tag='RUNNER')
            self.critical_error = True
            return None

        # create a proper Namespace for user script
        framework_args = Namespace(
            serialNumber=self.serialNumber,
            timeStamp=self.timeStamp
        )

        result = self.executor.run_python_script(
            str(script_path),
            framework_args=framework_args,
            script_args=script_args,
            logger=self.logger
        )

        _log('RUNNER', 
            f"[Item]: {item_str} | "
            f"code={result.return_code} | "
            f"time={result.duration:.2f} sec"
        )
        return result

    def _record_step_timing(self, block: str, step_type: str, target: str, status: str, duration_sec: float):
        """Appends a step execution timing record for cycle_time.csv export."""
        dur = round(max(0.0, float(duration_sec)), 3)
        self.step_timings.append({
            "step": len(self.step_timings) + 1,
            "block": block,
            "type": step_type,
            "target": target,
            "status": status,
            "duration_sec": dur,
        })

    def _export_cycle_time_csv(self):
        """Exports per-step execution durations to cycle_time.csv for Cycle Time analysis."""
        if not self.step_timings:
            return
        csv_path = self.time_stamp_folder / "cycle_time.csv"
        try:
            self.time_stamp_folder.mkdir(parents=True, exist_ok=True)
            fieldnames = ["step", "block", "type", "target", "status", "duration_sec"]
            with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=fieldnames)
                writer.writeheader()
                writer.writerows(self.step_timings)
            info(f"Cycle time breakdown saved: {csv_path.name} ({len(self.step_timings)} steps)", tag='RUNNER')
        except Exception as err:
            error(f"Failed to export cycle_time.csv: {err}", tag='RUNNER')

    def _run_test_script(self, item_str: str, block: str = "main", step_type: str = "verify"):
        prev_measurements = list(self.ctx.get('_ALL_MEASUREMENTS') or [])
        prev_len = len(prev_measurements)

        result = self._execute_script_item(item_str)
        if result is None:
            self._record_step_timing(block, step_type, item_str, "CRITICAL", 0.0)
            measurements = list(self.ctx.get('_ALL_MEASUREMENTS') or [])
            measurements.append({
                "script": item_str.split()[0] if item_str.split() else item_str,
                "script_run_id": prev_len + 1,
                "script_duration": "0.0s",
                "item": "SCRIPT_NOT_FOUND",
                "lsl": "N/A",
                "usl": "N/A",
                "measured": "MISSING",
                "status": "CRITICAL",
                "desc": f"Script not found: {item_str}",
                "err_code": "CRITICAL",
            })
            self.ctx.set('_ALL_MEASUREMENTS', measurements)
            return -1

        return_code = result.return_code
        dur_str = f"{result.duration:.1f}s" if result.duration is not None else ""

        measurements = list(self.ctx.get('_ALL_MEASUREMENTS') or [])
        if len(measurements) > prev_len and dur_str:
            for m in measurements[prev_len:]:
                m["script_duration"] = dur_str
            self.ctx.set('_ALL_MEASUREMENTS', measurements)

        # if not result.success:
        if return_code != 0 and return_code != 80:
            self.critical_error = True
            error_msg = f"{item_str} got exception!"
            if result.stderr:
                error_msg += f"\nError message: {result.stderr}"
            error(error_msg, tag='RUNNER')

            if len(measurements) == prev_len:
                err_desc = self.ctx.get('ERROR_DESCRIPTION')
                if not err_desc and result.stderr:
                    non_empty = [line.strip() for line in result.stderr.splitlines() if line.strip()]
                    err_desc = non_empty[-1] if non_empty else f"{item_str} got exception!"
                measurements.append({
                    "script": item_str.split()[0] if item_str.split() else item_str,
                    "script_run_id": prev_len + 1,
                    "script_duration": dur_str or "0.0s",
                    "item": "SCRIPT_EXCEPTION",
                    "lsl": "N/A",
                    "usl": "N/A",
                    "measured": "EXCEPTION",
                    "status": "CRITICAL",
                    "desc": str(err_desc or f"{item_str} got exception!"),
                    "err_code": "CRITICAL",
                })
                self.ctx.set('_ALL_MEASUREMENTS', measurements)

        step_status = "PASS" if return_code == 0 else ("FAIL" if return_code == 80 else "CRITICAL")
        self._record_step_timing(block, step_type, item_str, step_status, float(result.duration or 0.0))

        return return_code

    def _export_execution_snapshot(self):
        """
        Exports the current execution context to a YAML file for post-test analysis.
        This captures the final state of all variables after the flow completes.
        """
        snapshot_name = "runtime_snapshot.yaml"
        snapshot_path = self.time_stamp_folder / snapshot_name
        info(f"Exporting execution snapshot to: {self.time_stamp_folder}", tag='RUNNER')

        try:
            self.time_stamp_folder.mkdir(parents=True, exist_ok=True)
            execution_snapshot = self.ctx.to_dict()
            rt_ctx = execution_snapshot.get("runtime_context")
            if isinstance(rt_ctx, dict):
                for internal_key in ("_ALL_MEASUREMENTS", "CURRENT_SCRIPT_NAME", "CURRENT_SCRIPT_START_TIME"):
                    rt_ctx.pop(internal_key, None)
            with open(snapshot_path, 'w', encoding='utf-8') as yaml_file:
                yaml.dump(
                    execution_snapshot,
                    yaml_file,
                    allow_unicode=True,
                    default_flow_style=False,
                    sort_keys=True
                )
            info(f"Execution snapshot successfully saved: {snapshot_name}", tag='RUNNER')
        except (IOError, yaml.YAMLError) as err:
            error(f"Failed to save runtime context snapshot: {err}", tag='RUNNER')

    def _generate_html_report_artifact(self, final_status: str):
        """
        Generates a standalone, single-file HTML test report in output/<serialNumber>/.
        Filename format: {SN}_{timestamp}_{status}.html
        """
        elapsed_sec = time.time() - self.station_start_time if self.station_start_time > 0 else 0.0
        if elapsed_sec < 60:
            elapsed_str = f"{elapsed_sec:.1f}s"
        else:
            elapsed_str = f"{int(elapsed_sec // 60)}m {elapsed_sec % 60:.1f}s"

        measurements = self.ctx.get('_ALL_MEASUREMENTS') or []
        fixture_id = str(self.ctx.get('FIXTURE_ID', 'N/A'))
        project_name = str(getattr(self, 'project_name', None) or self.ctx.get('PROJECT_NAME', ''))
        station_name = str(getattr(self, 'station_name', None) or self.ctx.get('STATION_NAME', ''))
        first_err_code = str(self.ctx.get('ERROR_CODE', ''))
        first_err_desc = str(self.ctx.get('ERROR_DESCRIPTION', ''))

        report_relpath = ""
        try:
            from sapas.reports.html_reporter import generate_html_report

            raw_log = ""
            log_file = self.main_log_path / f"{self.serialNumber}.log"
            if log_file.exists():
                try:
                    raw_log = log_file.read_text(encoding="utf-8", errors="ignore")
                except Exception:
                    pass

            report_file = generate_html_report(
                output_dir=self.main_log_path,
                serial_number=self.serialNumber,
                timestamp=self.timeStamp,
                status=final_status,
                project_name=project_name,
                station_name=station_name,
                fixture_id=fixture_id,
                elapsed_time_str=elapsed_str,
                first_error_code=first_err_code,
                first_error_desc=first_err_desc,
                measurements=measurements,
                raw_console_log=raw_log,
            )
            report_relpath = f"{self.serialNumber}/{report_file.name}"
            info(f"HTML test report generated: {report_file.name}", tag='REPORT')
        except Exception as e:
            error(f"Failed to generate HTML test report: {e}", tag='REPORT')

        try:
            from sapas.database.local_db import LocalDBManager, resolve_db_filename

            db_filename = resolve_db_filename(station_name, fixture_id)
            db_path = self.output_root / db_filename
            db_mgr = LocalDBManager(db_path)

            fail_py = ""
            if final_status.upper() != "PASS":
                for m in measurements:
                    if str(m.get("status", "")).upper() not in ("PASS", "NA", "SKIP"):
                        if m.get("script"):
                            fail_py = str(m.get("script")).split()[0]
                            break
                if not fail_py and getattr(self, "current_item", None):
                    fail_py = str(self.current_item).split()[0]

            _, write_ms = db_mgr.insert_test_record(
                serial_number=self.serialNumber,
                raw_timestamp=self.timeStamp,
                status=final_status,
                project_name=project_name,
                station_name=station_name,
                fixture_id=fixture_id,
                elapsed_sec=elapsed_sec,
                first_error_code=first_err_code,
                first_error_desc=first_err_desc,
                fail_on_py=fail_py,
                html_report_relpath=report_relpath,
                measurements=measurements,
            )
            info(f"Local SQLite record saved to {db_filename} ({write_ms:.1f}ms)", tag='REPORT')
        except Exception as db_err:
            error(f"Failed to save record to local SQLite DB: {db_err}", tag='REPORT')

    def _cmd_delay(self, seconds_str: str, block: str = "main"):
        """
        Handle the delay command natively, supporting floating-point countdown.
        """
        if self._is_stop_requested():
            return

        try:
            sec = float(seconds_str)
        except ValueError:
            error(f"Invalid delay time: {seconds_str}", tag='RUNNER')
            return

        info(f"Start delay: {sec} seconds", tag='RUNNER')
        t0 = time.perf_counter()
        delay_status = "PASS"
        try:
            fraction = round(sec - math.floor(sec), 4)
            if fraction > 0:
                if self._is_stop_requested():
                    warn("Delay interrupted by stop request.", tag='RUNNER')
                    delay_status = "STOP"
                    return
                info(f"Countdown {sec:g} sec...", tag='RUNNER')
                time.sleep(fraction)
                remaining = float(math.floor(sec))
            else:
                remaining = sec

            while remaining >= 1.0:
                if self._is_stop_requested():
                    warn("Delay interrupted by stop request.", tag='RUNNER')
                    delay_status = "STOP"
                    return

                info(f"Countdown {int(remaining)} sec...", tag='RUNNER')
                time.sleep(1.0)
                remaining -= 1.0

            info("Delay finished.", tag='RUNNER')
        finally:
            self._record_step_timing(block, "delay", f"delay {seconds_str}", delay_status, time.perf_counter() - t0)

    def _cmd_prompt(self, arg_str: str, block: str = "main"):
        """
        Handle the prompt command natively, displaying a custom dark-themed GUI dialog.
        """
        if self._is_stop_requested():
            return

        info(f"Start prompt: {arg_str}", tag='RUNNER')
        try:
            parser = PromptParser(add_help=False)
            parser.add_argument('--show', type=str, default=None)
            parser.add_argument('--text', type=str, default=None)
            parser.add_argument('--pin', type=str, default=None)

            image_name = None
            text_content = None
            pin_code = None

            try:
                tokens = shlex.split(arg_str)
                parsed_args, remaining = parser.parse_known_args(tokens)
                image_name = parsed_args.show
                text_content = parsed_args.text
                pin_code = parsed_args.pin

                # Handle positional/legacy fallback (e.g. prompt plug-in-USB-disk.png "text")
                if not image_name and not text_content and remaining:
                    first_arg = remaining[0]
                    if first_arg.lower().endswith(('.png', '.jpg', '.jpeg', '.gif', '.bmp')):
                        image_name = first_arg
                        if len(remaining) > 1:
                            text_content = remaining[1]
                    else:
                        text_content = arg_str
            except Exception as e:
                warn(f"Failed parsing prompt args '{arg_str}': {e}. Treating as text.", tag='RUNNER')
                image_name = None
                text_content = arg_str
                pin_code = None

            # Resolve image path relative to the active project folder if specified
            image_path = None
            if image_name:
                image_path = self.workspace_root / self.project_name / "prompt_pictures" / image_name

            lock_note = ", PIN Locked: True" if pin_code else ""
            info(f"Operator Prompt triggered. Text: '{text_content or ''}', Image: '{image_name or ''}'{lock_note}", tag='RUNNER')
            
            p_start = time.time()
            # Display the prompt (this will block until closed)
            show_operator_prompt(image_path=image_path, text_content=text_content, logger=self.logger, pin=pin_code)
            p_duration = time.time() - p_start
            self._record_step_timing(block, "prompt", f"prompt {arg_str}", "PASS", p_duration)

            if self.station_start_time > 0:
                self.station_start_time += p_duration
                info(f"Operator prompt duration ({p_duration:.1f}s) excluded from station timeout calculation.", tag='RUNNER')
        finally:
            info("Prompt finished.", tag='RUNNER')

    def _step_branch(self, item_list: list[list[str]], current_idx: int) -> tuple[int, bool]:
        """
        Handles IF / ELSE / END_IF branching logic.
        Returns:
            (next_idx, is_branch_command):
            - If current command is 'if', 'else', or 'end_if', returns (new_index, True).
            - Otherwise returns (current_idx, False).
        """
        item = item_list[current_idx]
        prefix = item[0].strip().lower()
        content = item[1].strip()

        if prefix == 'if':
            try:
                var_key, expected_val = [p.strip() for p in content.split('==')]
                actual_val = str(self.ctx.get(var_key))

                info(f"[Condition]: Checking {var_key} IF ('{actual_val}' == '{expected_val}')", tag='RUNNER')

                # Find matching ELSE and END_IF for this IF block
                skip_depth = 1
                curr = current_idx
                matching_else = None
                while skip_depth > 0:
                    curr += 1
                    if curr >= len(item_list):
                        error("[Error]: Missing END_IF for IF condition!", tag='RUNNER')
                        self.critical_error = True
                        return curr, True
                    cmd_upper = item_list[curr][0].strip().upper()
                    if cmd_upper == 'IF':
                        skip_depth += 1
                    elif cmd_upper == 'END_IF':
                        skip_depth -= 1
                    elif cmd_upper == 'ELSE' and skip_depth == 1:
                        matching_else = curr
                matching_end_if = curr

                if actual_val == expected_val:
                    # Condition met: enter the IF block and record branch context
                    self._if_branch_stack.append({
                        "if_idx": current_idx,
                        "matching_else": matching_else,
                        "matching_end_if": matching_end_if,
                        "cond_expr": f"{var_key} == {expected_val}",
                        "actual_val": actual_val,
                    })
                    return current_idx + 1, True
                else:
                    # Condition not met: skip IF block to matching ELSE or END_IF.
                    cond_desc = f"{var_key} == {expected_val} (Actual: '{actual_val}')"
                    info(f"[Condition]: Not match. Skipping block...", tag='RUNNER')

                    target_idx = matching_else if matching_else is not None else matching_end_if
                    for skip_i in range(current_idx + 1, target_idx):
                        cmd_upper = item_list[skip_i][0].strip().upper()
                        it_name = item_list[skip_i][1].strip()
                        if cmd_upper not in ('CYCLE', 'ELSE', 'IF', 'END_IF') and it_name:
                            info(f"[Item Skip]: {it_name} | condition: {cond_desc}", tag='RUNNER')

                    # If skipping to matching ELSE, enter the ELSE block directly (target_idx + 1)
                    # If skipping to END_IF, proceed past END_IF (target_idx + 1)
                    return target_idx + 1, True

            except Exception as e:
                error(f"[Error]: IF syntax error: {content} | {e}", tag='RUNNER')
                self.critical_error = True
                return current_idx + 1, True

        elif prefix == 'else':
            # Reached ELSE after executing IF block: find its context and skip the entire ELSE block to matching END_IF
            matched_entry = None
            if self._if_branch_stack and self._if_branch_stack[-1].get("matching_else") == current_idx:
                matched_entry = self._if_branch_stack.pop()

            if matched_entry:
                matching_end_if = matched_entry["matching_end_if"]
                cond_desc = f"ELSE (IF {matched_entry['cond_expr']} is True)"
            else:
                skip_depth = 1
                curr = current_idx
                while skip_depth > 0:
                    curr += 1
                    if curr >= len(item_list):
                        error("[Error]: Missing END_IF for ELSE block!", tag='RUNNER')
                        self.critical_error = True
                        return curr, True
                    cmd_upper = item_list[curr][0].strip().upper()
                    if cmd_upper == 'IF':
                        skip_depth += 1
                    elif cmd_upper == 'END_IF':
                        skip_depth -= 1
                matching_end_if = curr
                cond_desc = "ELSE branch skipped"

            for skip_i in range(current_idx + 1, matching_end_if):
                cmd_upper = item_list[skip_i][0].strip().upper()
                it_name = item_list[skip_i][1].strip()
                if cmd_upper not in ('CYCLE', 'ELSE', 'IF', 'END_IF') and it_name:
                    info(f"[Item Skip]: {it_name} | condition: {cond_desc}", tag='RUNNER')

            return matching_end_if + 1, True

        elif prefix == 'end_if':
            # Reached END_IF naturally: clean up branch stack if this END_IF belongs to top IF
            if self._if_branch_stack and self._if_branch_stack[-1].get("matching_end_if") == current_idx:
                self._if_branch_stack.pop()
            return current_idx + 1, True

        return current_idx, False

    def _handle_serial_number_update(self, new_sn: str):
        if not getattr(self, 'is_lazy_sn', False):
            clean_new = str(new_sn).strip() if new_sn else ""
            if clean_new and clean_new != self.serialNumber and clean_new not in ("[SCANNING...]", "WAITING_SN"):
                warn(f"SERIAL_NUMBER is locked to '{self.serialNumber}' (upfront specified). Ignoring in-flow override attempt '{clean_new}'.", tag='RUNNER')
            return
        if not new_sn or not isinstance(new_sn, str):
            return
        clean_sn = new_sn.strip()
        if not clean_sn or clean_sn in ("[SCANNING...]", "WAITING_SN", self.serialNumber):
            return

        info(f"Lazy SN resolved: '{clean_sn}'. Rebinding output directory and logger...", tag='RUNNER')

        # 1. Close current logger handlers to release file lock on Windows
        if hasattr(self, 'savelog') and self.savelog:
            self.savelog.close()

        if hasattr(self, 'logger') and self.logger:
            for h in list(self.logger.handlers):
                if isinstance(h, logging.FileHandler):
                    with contextlib.suppress(Exception):
                        h.flush()
                        h.close()
                    self.logger.removeHandler(h)

        # Also release file lock on active TestItem if running
        active_item = self.ctx.get("ACTIVE_ITEM")
        if active_item and hasattr(active_item, "savelog") and active_item.savelog:
            with contextlib.suppress(Exception):
                active_item.savelog.close()
            if hasattr(active_item, "logger") and active_item.logger:
                for h in list(active_item.logger.handlers):
                    if isinstance(h, logging.FileHandler):
                        with contextlib.suppress(Exception):
                            h.flush()
                            h.close()
                        active_item.logger.removeHandler(h)

        old_main_path = self.main_log_path
        old_time_stamp_folder = self.time_stamp_folder
        old_log_file = old_main_path / f"{self.serialNumber}.log"

        new_main_path = self.output_root / clean_sn
        new_time_stamp_folder = new_main_path / self.timeStamp
        new_log_file = new_main_path / f"{clean_sn}.log"

        new_main_path.mkdir(parents=True, exist_ok=True)

        # Move timestamp folder if it exists
        if old_time_stamp_folder.exists():
            if new_time_stamp_folder.exists():
                for item in old_time_stamp_folder.iterdir():
                    dest_file = new_time_stamp_folder / item.name
                    if dest_file.exists():
                        if dest_file.is_file():
                            dest_file.unlink(missing_ok=True)
                        else:
                            shutil.rmtree(dest_file, ignore_errors=True)
                    shutil.move(str(item), str(dest_file))
                shutil.rmtree(old_time_stamp_folder, ignore_errors=True)
            else:
                shutil.move(str(old_time_stamp_folder), str(new_time_stamp_folder))

        # Handle log file
        if old_log_file.exists():
            if new_log_file.exists():
                with (
                    open(old_log_file, "r", encoding="utf-8", errors="ignore") as f_in,
                    open(new_log_file, "a", encoding="utf-8") as f_out,
                ):
                    f_out.write(f_in.read())
                with contextlib.suppress(Exception):
                    old_log_file.unlink(missing_ok=True)
            else:
                shutil.move(str(old_log_file), str(new_log_file))

        # Handle any remaining files in old_main_path
        if old_main_path.exists():
            for item in list(old_main_path.iterdir()):
                dest = new_main_path / item.name
                if not dest.exists():
                    shutil.move(str(item), str(dest))
            with contextlib.suppress(Exception):
                shutil.rmtree(old_main_path, ignore_errors=True)

        # Update Runner pointers
        self.serialNumber = clean_sn
        self.main_log_path = new_main_path
        self.time_stamp_folder = new_time_stamp_folder
        self.stop_test_file_path = self.main_log_path / "stop.test"
        self.is_lazy_sn = False
        self.ctx.set('_SERIAL_NUMBER_LOCKED', True)

        # Re-attach new Message logger for Runner
        self.savelog = Message(str(new_log_file), 'Runner')
        self.logger = self.savelog.logger
        self.ctx.set('RUNNER_LOGGER', self.logger)

        # Re-align active TestItem paths & logger if running
        if active_item:
            if hasattr(active_item, 'args') and hasattr(active_item.args, 'serialNumber'):
                active_item.args.serialNumber = clean_sn
            if hasattr(active_item, 'logs_folder'):
                active_item.outputFolder = str(new_time_stamp_folder / active_item.logs_folder)
                if hasattr(active_item, 'pResult') and active_item.pResult:
                    active_item.pResult.output_path = Path(active_item.outputFolder)
                if hasattr(active_item, 'logs_name') and active_item.logs_name:
                    new_item_log = os.path.join(active_item.outputFolder, active_item.logs_name)
                    active_item.savelog = Message(new_item_log, active_item.logs_folder, self.logger)
                    active_item.logger = active_item.savelog.logger
                    self.ctx.set("ACTIVE_LOGGER", active_item.logger)

        info(f"Output directory rebound successfully to: {new_main_path}", tag='RUNNER')

    def execute_flows(self, args):
        self.critical_error = False
        self.error_code = None
        self.item_index = 0

        raw_sn = getattr(args, 'serialNumber', None)
        is_placeholder = not raw_sn or str(raw_sn).strip() in ("", "[SCANNING...]", "WAITING_SN")
        self.timeStamp = args.timeStamp
        if is_placeholder:
            self.is_lazy_sn = True
            self.serialNumber = f"_SAPAS_NOSN_{self.timeStamp}"
            self.ctx.set('_SERIAL_NUMBER_LOCKED', False)
        else:
            self.is_lazy_sn = False
            self.serialNumber = str(raw_sn).strip()
            self.ctx.set('_SERIAL_NUMBER_LOCKED', True)

        self.output_root = self.workspace_root / "output"
        self.main_log_path = self.output_root / self.serialNumber
        self.time_stamp_folder = self.main_log_path / self.timeStamp
        self.time_stamp_folder.mkdir(parents=True, exist_ok=True)

        self.savelog = Message(str(self.main_log_path / f"{self.serialNumber}.log"), 'Runner')
        try:
            self.logger = self.savelog.logger
            self.ctx.set('RUNNER_LOGGER', self.logger)
            self.ctx.set('SERIAL_NUMBER', self.serialNumber)
            self.ctx.set('TIME_STAMP', self.timeStamp)

            self.ctx.add_listener('SERIAL_NUMBER', self._handle_serial_number_update)

            # Log deferred deprecation warnings
            deprecation_warnings = self.ctx.get('_DEPRECATION_WARNINGS')
            if deprecation_warnings:
                for warning in deprecation_warnings:
                    warn(f"[DEPRECATION] {warning}", tag='RUNNER')

            if args and getattr(args, 'test_flow', None):
                station_flow_file = args.test_flow
                info(f"Using user specified flow: {station_flow_file}", tag='RUNNER')
            elif self.ctx.get('TEST_FLOW'):
                station_flow_file = self.ctx.get('TEST_FLOW')
                info(f"Using configured TEST_FLOW: {station_flow_file}", tag='RUNNER')
            else:
                station_flow_file = f"{self.station_name}.flow"
                info(f"Using default station flow: {station_flow_file}", tag='RUNNER')

            self.station_flow = station_flow_file

            self.station_start_time = time.time()
            self._timeout_logged = False
            try:
                self.station_timeout = float(self.ctx.get('STATION_TIMEOUT', 0))
            except (ValueError, TypeError):
                self.station_timeout = 0.0

            if self.station_timeout > 0:
                info(f"[STATION_TIMEOUT]: {self.station_timeout:.1f}s limit configured", tag='RUNNER')

            self.is_fail_stop = self.ctx.get('IS_FAIL_STOP', True)
            if self.is_fail_stop is False:
                # Remind the operator: fail-stop is disabled, so proceed with caution.
                warn("Warning: [IS_FAIL_STOP] is set to False. Sequence will continue on failure.", tag='RUNNER')

            station_flow_file_path = self.workspace_root / self.project_name / "flows" / station_flow_file
            self.stop_test_file_path = self.workspace_root / "output" / self.serialNumber / "stop.test"

            info(f'[PROJECT_NAME]: {self.project_name}', tag='RUNNER')
            info(f'[STATION_NAME]: {self.station_name}', tag='RUNNER')
            info(f'[STATION_FLOW]: {station_flow_file}', tag='RUNNER')

            current_cycle = 1
            is_cycle_fail = False
            has_item_fail = False
            stop_test_flag = False
            session_has_fail = False
            self.item_index = 0
            flow = FlowLoader()
            self.cycle, self.test_item_list, self.on_fail_list, self.final_list, self.post_run_list = flow.load_flow(flow_file_path=station_flow_file_path)
            
            if not self.test_item_list:
                error('NO test items assigned, stopping...', tag='RUNNER')
                return

            self.current_item = self.test_item_list[self.item_index]

            log_banner(f'[Session Start] {self.timeStamp}')
            info('[Main Flow:]:', tag='RUNNER')
            for idx, item in enumerate(self.test_item_list, 1):
                info(f'  {idx:02d}. {item}', tag='RUNNER')

            info('[Fail Flow:]:', tag='RUNNER')
            for idx, item in enumerate(self.on_fail_list, 1):
                info(f'  {idx:02d}. {item}', tag='RUNNER')

            if self.final_list:
                info('[Final Flow:]:', tag='RUNNER')
                for idx, item in enumerate(self.final_list, 1):
                    info(f'  {idx:02d}. {item}', tag='RUNNER')

            if self.post_run_list:
                info('[Post-Run Flow:]:', tag='RUNNER')
                for idx, item in enumerate(self.post_run_list, 1):
                    info(f'  {idx:02d}. {item}', tag='RUNNER')

            while current_cycle <= self.cycle and not self._should_abort_critical() and not is_cycle_fail and not stop_test_flag:
                if self._is_stop_requested():
                    break

                # At the start of each new iteration, reset the state for the current cycle.
                info(f"Starting Test Cycle {current_cycle} / {self.cycle}", tag='RUNNER')
                self.critical_error = False
                self.step_timings = []

                # Reset the context to clear all per-cycle runtime variables.
                self.ctx.reset()
                
                # Re-initialize cycle status to RUNNING state.
                self.ctx.set('ERROR_CODE', 'RUNNING')
                self.ctx.set('ERROR_DESCRIPTION', 'Test initialized and running')
                self.ctx.set('SERIAL_NUMBER', self.serialNumber)
                self.ctx.set('_ALL_MEASUREMENTS', [])
                
                stop_test_flag = False
                if current_cycle >= 2:
                    self.timeStamp = datetime.now().strftime('%Y%m%d_%H%M%S')
                    self.time_stamp_folder = self.main_log_path / self.timeStamp
                self.ctx.set('TIME_STAMP', self.timeStamp)
                self.item_index = 0
                self._if_branch_stack.clear()
                
                while self.item_index < len(self.test_item_list):
                    stop_test_flag = False
                    has_item_fail = False
                    self.critical_error = False
                    item = self.test_item_list[self.item_index]
                    prefix = item[0].strip()
                    self.current_item = item[1].strip()

                    if prefix == "delay":
                        self._cmd_delay(item[1].strip(), block="main")
                        self.item_index += 1
                        continue

                    if prefix == "prompt":
                        self._cmd_prompt(item[1].strip(), block="main")
                        self.item_index += 1
                        continue

                    # Handle IF / ELSE / END_IF branching.
                    next_idx, handled = self._step_branch(self.test_item_list, self.item_index)
                    if handled:
                        self.item_index = next_idx
                        continue

                    if self._is_stop_requested():
                        if self._is_timeout():
                            self.critical_error = True
                            has_item_fail = True
                        break

                    if prefix == 'cycle':
                        self.item_index += 1
                        continue

                    log_banner(f'sapas {self.current_item}')
                    return_code = self._run_test_script(self.current_item, block="main", step_type=prefix.lower())

                    if self._is_timeout():
                        self.critical_error = True
                        has_item_fail = True

                    # Any value other than 0 (PASS) indicates an issue
                    # (e.g., a 80 failure condition or a script crash).
                    if return_code == 80:
                        warn(f"Item failure detected. Aborting...", tag='RUNNER')
                        has_item_fail = True
                        current_err = self.ctx.get('ERROR_CODE')
                        if not current_err or current_err == 'PASS':
                            self.ctx.set('ERROR_CODE', 'FAIL')

                    elif return_code != 0:
                        # Any return_code != 0 and != 80 represents an unhandled script crash / exception.
                        self.ctx.set('ERROR_CODE', 'CRITICAL')
                        err_code = self.ctx.get('ERROR_CODE') or 'CRITICAL'
                        err_desc = self.ctx.get('ERROR_DESCRIPTION') or 'No description provided'
                        
                        error(f"[FAILED] {self.current_item} Failed!", tag='RUNNER')
                        error(f"Error Code: {err_code} | Description: {err_desc}", tag='RUNNER')
                        error(f"Critical failure detected. Aborting...", tag='RUNNER')
                        
                        has_item_fail = True
                        self.critical_error = True

                    if has_item_fail or self.critical_error:
                        session_has_fail = True
                        warn(f'Got test item fail, Going to FAIL block!', tag='RUNNER')
                        if self.is_fail_stop:
                            is_cycle_fail = True
                            stop_test_flag = True
                        log_banner('Execute items in the FAIL block.')
                        self._if_branch_stack.clear()
                        on_fail_idx = 0
                        while on_fail_idx < len(self.on_fail_list):
                            if self._is_stop_requested():
                                break
                            next_idx, handled = self._step_branch(self.on_fail_list, on_fail_idx)
                            if handled:
                                on_fail_idx = next_idx
                                continue

                            on_fail_item = self.on_fail_list[on_fail_idx]
                            fail_prefix = on_fail_item[0].strip().lower()
                            fail_content = on_fail_item[1].strip()

                            if fail_prefix == "delay":
                                self._cmd_delay(fail_content, block="on_fail")
                            elif fail_prefix == "prompt":
                                self._cmd_prompt(fail_content, block="on_fail")
                            else:
                                return_code = self._run_test_script(fail_content, block="on_fail", step_type=fail_prefix)

                            on_fail_idx += 1

                        info('FAIL block finished.', tag='RUNNER')

                        if self.critical_error:
                            error('Got a critical error!', tag='RUNNER')
                            if self._should_abort_critical():
                                break
                            else:
                                warn('IS_EXCEPTION_STOP is False, continuing despite critical error...', tag='RUNNER')

                        if stop_test_flag:
                            warn('stop testing', tag='RUNNER')
                            break
                        else:
                            warn('continue testing', tag='RUNNER')
                    # Done cruuent test item, go to next
                    self.item_index += 1

                # Execute items in the FINAL block if defined (runs on both PASS and FAIL, but not if stop was requested)
                if self.final_list and not self._is_stop_requested():
                    log_banner('Execute items in the FINAL block.')
                    self._if_branch_stack.clear()
                    final_idx = 0
                    while final_idx < len(self.final_list):
                        if self._is_stop_requested():
                            warn('Stop requested, aborting FINAL block.', tag='RUNNER')
                            break
                        next_idx, handled = self._step_branch(self.final_list, final_idx)
                        if handled:
                            final_idx = next_idx
                            continue

                        final_item = self.final_list[final_idx]
                        final_prefix = final_item[0].strip().lower()
                        final_content = final_item[1].strip()

                        if final_prefix == "delay":
                            self._cmd_delay(final_content, block="final")
                        elif final_prefix == "prompt":
                            self._cmd_prompt(final_content, block="final")
                        else:
                            return_code = self._run_test_script(final_content, block="final", step_type=final_prefix)
                            if return_code != 0:
                                session_has_fail = True
                                current_err = self.ctx.get('ERROR_CODE')
                                if not current_err or current_err == 'PASS':
                                    self.ctx.set('ERROR_CODE', 'FAIL')

                        final_idx += 1

                    info('FINAL block finished.', tag='RUNNER')

                # End of one cycle
                current_cycle += 1
                self._export_execution_snapshot()
                self._export_cycle_time_csv()
                if current_cycle <= self.cycle and not self._should_abort_critical() and not is_cycle_fail and not stop_test_flag:
                    # Small delay between cycles for visual feedback and system stabilization
                    time.sleep(1.0)

            if self._is_timeout():
                pass
            elif self._is_stop_requested():
                warn('User stop test!', tag='RUNNER')
                self.ctx.set('ERROR_CODE', 'STOP')
            elif not session_has_fail and not self.critical_error:
                self.ctx.set('ERROR_CODE', 'PASS')
                self.ctx.set('ERROR_DESCRIPTION', '')
            elif not self.is_fail_stop:
                self.ctx.set('ERROR_CODE', 'CHECK')

            log_banner(f"[Summary] Final status = {self.ctx.get('ERROR_CODE')}")

        finally:
            # Final Cleanup
            info("Cleaning up resources...", tag='RUNNER')
            try:
                # Assume that ConnectionManager implements a method to close all connections.
                if hasattr(self.ctx, 'link'):
                    self.ctx.link.close_all()
                info("All connections closed.", tag='RUNNER')
            except Exception as cleanup_err:
                error(f"Cleanup encountered an issue: {cleanup_err}", tag='RUNNER')

            if hasattr(self, '_handle_serial_number_update'):
                self.ctx.remove_listener('SERIAL_NUMBER', self._handle_serial_number_update)

            if hasattr(self, 'savelog') and self.savelog:
                self.savelog.close()

            # Generate Standalone HTML Report for this test session
            final_status = self.ctx.get('ERROR_CODE') or "UNKNOWN"
            self._generate_html_report_artifact(final_status)

            # Execute Post-Run archival/cleanup hooks strictly after all file handles are closed
            self._execute_post_run_block(final_status)

    def _cleanup_old_post_run_logs(self, post_run_dir: Path, keep_days: int = 3) -> None:
        """Deletes daily post-run audit logs older than the latest `keep_days` calendar days."""
        cutoff_date = datetime.now().date() - timedelta(days=max(keep_days - 1, 0))
        for log_file in post_run_dir.glob("*.log"):
            try:
                file_date = datetime.strptime(log_file.stem, "%Y%m%d").date()
            except ValueError:
                continue
            if file_date < cutoff_date:
                try:
                    log_file.unlink()
                except OSError:
                    pass

    def _execute_post_run_block(self, final_status: str) -> None:
        """
        Runs optional `post_run` scripts in isolated subprocesses after Runner has closed
        all DUT log handles and generated the HTML report.

        Guards:
        - Dormant when `.flow` defines no `post_run` items (creates no files/folders).
        - Skipped when `cycle > 1` (stress/stability runs keep local logs intact).
        - Skipped when final status is STOP, CHECK, or UNKNOWN.
        - Never mutates the finalized unit status (`ERROR_CODE`).
        """
        post_run_list = getattr(self, 'post_run_list', None)
        if not post_run_list:
            return

        if getattr(self, 'cycle', 1) > 1:
            info('Skipping POST_RUN block (cycle > 1).', tag='RUNNER')
            return

        status_upper = str(final_status or "").strip().upper()
        if status_upper in ("STOP", "CHECK", "UNKNOWN", "") or self._is_stop_requested():
            info(f'Skipping POST_RUN block (status={status_upper or "UNKNOWN"}).', tag='RUNNER')
            return

        post_run_log_dir = self.output_root / "_post_run"
        post_run_log_dir.mkdir(parents=True, exist_ok=True)
        self._cleanup_old_post_run_logs(post_run_log_dir, keep_days=3)

        audit_log_path = post_run_log_dir / f"{datetime.now().strftime('%Y%m%d')}.log"

        def write_audit(fh, msg: str) -> None:
            ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            fh.write(f"{ts} [{self.serialNumber}] {msg}\n")
            fh.flush()

        log_banner('Execute items in the POST_RUN block.')

        with audit_log_path.open("a", encoding="utf-8") as audit_fh:
            write_audit(
                audit_fh,
                f"=== POST_RUN START (status={final_status}, project={self.project_name}, station={self.station_name}) ===",
            )

            for _, raw_content in post_run_list:
                item_content = raw_content.strip()
                if not item_content:
                    continue

                log_banner(f'sapas {item_content}')
                write_audit(audit_fh, f"--- Running: {item_content} ---")
                start_ts = time.time()

                parts = shlex.split(item_content)
                script_name = parts[0]
                script_args = parts[1:]

                script_path = resolve_user_script(
                    script_name, self.project_name, workspace_root=self.workspace_root
                )
                if script_path is None:
                    err_msg = f"Post-run script not found: {item_content}"
                    error(err_msg, tag='RUNNER')
                    write_audit(audit_fh, f"[ERROR] {err_msg}")
                    _log('RUNNER', f"[Item]: {item_content} | code=-1 | time=0.00 sec")
                    continue

                child_env = os.environ.copy()
                child_env.update({
                    "PYTHONUNBUFFERED": "1",
                    "PYTHONIOENCODING": "utf-8",
                    "SAPAS_SN": str(self.serialNumber),
                    "SAPAS_TIMESTAMP": str(self.timeStamp),
                    "SAPAS_OUTPUT_DIR": str(self.main_log_path),
                    "SAPAS_SESSION_DIR": str(self.time_stamp_folder),
                    "SAPAS_STATUS": str(final_status),
                    "SAPAS_RESULT": "PASS" if status_upper == "PASS" else "FAIL",
                    "SAPAS_PROJECT": str(self.project_name or ""),
                    "SAPAS_STATION": str(self.station_name or ""),
                    "SAPAS_WORKSPACE": str(self.workspace_root),
                })

                return_code = -1
                try:
                    proc = subprocess.Popen(
                        [sys.executable, str(script_path), *script_args],
                        cwd=str(self.workspace_root),
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        env=child_env,
                    )
                    if proc.stdout is not None:
                        for raw_line in proc.stdout:
                            line_clean = raw_line.rstrip("\r\n")
                            if line_clean:
                                info(line_clean, tag='POST')
                                write_audit(audit_fh, line_clean)
                    return_code = proc.wait()
                except Exception as exc:
                    err_msg = f"Post-run execution failed ({item_content}): {exc}"
                    error(err_msg, tag='RUNNER')
                    write_audit(audit_fh, f"[ERROR] {err_msg}")
                    return_code = -1

                elapsed = time.time() - start_ts
                summary_line = f"[Item]: {item_content} | code={return_code} | time={elapsed:.2f} sec"
                _log('RUNNER', summary_line)
                write_audit(audit_fh, summary_line)

            write_audit(audit_fh, "=== POST_RUN FINISHED ===")

        info('POST_RUN block finished.', tag='RUNNER')
