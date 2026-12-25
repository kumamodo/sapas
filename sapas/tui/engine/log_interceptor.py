import re


class LogInterceptor:
    """Parses incoming log lines and translates them into structured state change events."""

    def __init__(
        self,
        on_cycle_start=None,
        on_step_start=None,
        on_delay_start=None,
        on_step_result=None,
        on_delay_finish=None,
        on_block_skip=None,
        on_step_skip=None,
        on_prompt_start=None,
        on_prompt_finish=None,
        on_fail_start=None,
        on_fail_finish=None,
        on_final_start=None,
        on_final_finish=None,
        on_post_run_start=None,
        on_post_run_finish=None,
        on_post_run_skip=None,
    ) -> None:
        self.on_cycle_start = on_cycle_start
        self.on_step_start = on_step_start
        self.on_delay_start = on_delay_start
        self.on_step_result = on_step_result
        self.on_delay_finish = on_delay_finish
        self.on_block_skip = on_block_skip
        self.on_step_skip = on_step_skip
        self.on_prompt_start = on_prompt_start
        self.on_prompt_finish = on_prompt_finish
        self.on_fail_start = on_fail_start
        self.on_fail_finish = on_fail_finish
        self.on_final_start = on_final_start
        self.on_final_finish = on_final_finish
        self.on_post_run_start = on_post_run_start
        self.on_post_run_finish = on_post_run_finish
        self.on_post_run_skip = on_post_run_skip

    def feed_line(self, message: str) -> None:
        """Parses a log line and fires appropriate callbacks if matches are found."""
        # Detect failure cleanup block start
        if "Execute items in the FAIL block." in message or "Going to FAIL block!" in message:
            if self.on_fail_start:
                self.on_fail_start()
            return

        # Detect failure cleanup block end / continue testing
        if "continue testing" in message or "FAIL block finished" in message:
            if self.on_fail_finish:
                self.on_fail_finish()
            return

        # Detect final block start
        if "Execute items in the FINAL block." in message:
            if self.on_final_start:
                self.on_final_start()
            return

        # Detect final block finish
        if "FINAL block finished" in message:
            if self.on_final_finish:
                self.on_final_finish()
            return

        # Detect post_run block start
        if "Execute items in the POST_RUN block." in message:
            if self.on_post_run_start:
                self.on_post_run_start()
            return

        # Detect post_run block finish
        if "POST_RUN block finished" in message:
            if self.on_post_run_finish:
                self.on_post_run_finish()
            return

        # Detect post_run block skip
        post_skip_match = re.search(r"Skipping POST_RUN block\s*\((.+?)\)", message)
        if post_skip_match:
            if self.on_post_run_skip:
                self.on_post_run_skip(post_skip_match.group(1).strip())
            return

        # Detect starting test cycle to reset item status
        cycle_match = re.search(r"Starting Test Cycle (\d+) / (\d+)", message)
        if cycle_match:
            if self.on_cycle_start:
                self.on_cycle_start(int(cycle_match.group(1)), int(cycle_match.group(2)))
            return

        # Match standard test item start signatures
        start_match = re.search(r"sapas\s+([^\s=]+.*?)\s*={0,2}$", message)
        if start_match:
            if self.on_step_start:
                self.on_step_start(start_match.group(1).strip())
            return

        # Match structural dynamic delay triggers
        delay_match = re.search(r"Start delay:\s+(.+?)\s+seconds", message)
        if delay_match:
            if self.on_delay_start:
                self.on_delay_start(delay_match.group(1).strip())
            return

        # Match prompt start
        prompt_match = re.search(r"Start prompt:\s+(.+)$", message)
        if prompt_match:
            if self.on_prompt_start:
                self.on_prompt_start(prompt_match.group(1).strip())
            return

        # Match termination tracking outputs
        result_match = re.search(r"\[Item\]:\s+(.+?)\s+\|\s+code=([-\d]+)", message)
        if result_match:
            if self.on_step_result:
                self.on_step_result(result_match.group(1).strip(), int(result_match.group(2)))
            return

        # Catch delay end confirmations
        if "Delay finished." in message:
            if self.on_delay_finish:
                self.on_delay_finish()
            return

        # Catch prompt end confirmations
        if "Prompt finished." in message:
            if self.on_prompt_finish:
                self.on_prompt_finish()
            return

        # Intercept condition failures for conditionally skipped block sequences
        if "Skipping block..." in message:
            if self.on_block_skip:
                self.on_block_skip()
            return

        # Match granular skipped test items within conditional blocks
        skip_match = re.search(r"\[Item Skip\]:\s+(.+?)(?:\s+\|\s+condition:\s+(.+))?$", message)
        if skip_match:
            if self.on_step_skip:
                item_name = skip_match.group(1).strip()
                condition = (skip_match.group(2) or "").strip()
                self.on_step_skip(item_name, condition)
            return
