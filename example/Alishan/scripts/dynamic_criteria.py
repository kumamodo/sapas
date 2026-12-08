import sapas
from sapas import TestItem


@sapas.param(
    "--profile",
    type=str,
    default="basic",
    choices=["basic", "full"],
    help="Criteria profile to load ('basic' or 'full').",
)
class DynamicCriteria(TestItem):
    """
    [Example] Dynamically switching criteria_file and configuring TestItem attributes via sapas_config().

    Usage:
        sapas dynamic_criteria.py --profile basic
        sapas dynamic_criteria.py --profile full
    """

    def sapas_config(self):
        """
        Runs after `sapas.args` and `sapas.tag` are ready, and BEFORE folders, loggers,
        and ResultManager are initialized.

        Ideal for:
          1. Defining the 5 required file/folder attributes cleanly in one place.
          2. Dynamically selecting `self.criteria_file` using `if / elif` logic.
          3. Pre-computing shared instance variables (e.g. `self.active_profile`) for `run_test()`.

        Note: Avoid calling `sapas.info()` or hardware I/O here because the item logger
        is not created yet.
        """
        profile = sapas.args.profile
        self.active_profile = profile.upper()

        self.measure_file = f"dynamic_{profile}.txt"
        self.result_file = f"dynamic_{profile}_result.csv"
        self.logs_folder = f"DYNAMIC_{self.active_profile}"
        self.logs_name = f"dynamic_{profile}.log"

        if profile == "full":
            self.criteria_file = "dynamic_full_criteria.csv"
        else:
            self.criteria_file = "dynamic_basic_criteria.csv"

    def run_test(self):
        sapas.info(f"Running DynamicCriteria with profile: {self.active_profile}")
        sapas.measure.CHECK_BASIC = "PASS"

        if self.active_profile == "FULL":
            sapas.measure.CHECK_EXTRA = "PASS"
