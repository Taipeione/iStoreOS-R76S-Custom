#!/usr/bin/env python3
"""Regression tests for the R76S scheduled reboot package."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "feeds/luci-app-r76s-scheduled-reboot"
HELPER = PKG / "files/root/usr/libexec/r76s/r76s-scheduled-reboot"
CONFIG = PKG / "files/root/etc/config/r76s_reboot"
INIT = PKG / "files/root/etc/init.d/r76s-scheduled-reboot"
CONTROLLER = PKG / "files/controller/r76s_scheduled_reboot.lua"
VIEW = PKG / "files/view/r76s_scheduled_reboot/index.htm"
ACL = PKG / "files/root/usr/share/rpcd/acl.d/luci-app-r76s-scheduled-reboot.json"


class ScheduledRebootTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.crontab = self.root / "crontabs/root"
        self.cron_log = self.root / "cron-restarts"
        self.logger_log = self.root / "logger"
        self.uci = self.bin / "uci"
        self.uci.write_text(
            """#!/bin/sh
case "$3" in
  r76s_reboot.main.date) echo "${TEST_DATE}" ;;
  r76s_reboot.main.monthday) echo "${TEST_MONTHDAY}" ;;
  r76s_reboot.plan2.enabled) echo "${TEST_PLAN2}" ;;
  r76s_reboot.plan2.mode) echo weekly ;;
  r76s_reboot.plan2.hour) echo 17 ;;
  r76s_reboot.plan2.minute) echo 55 ;;
  r76s_reboot.plan2.weekdays) echo 2,6 ;;
  r76s_reboot.main.enabled) printf '%s\\n' "${TEST_ENABLED}" ;;
  r76s_reboot.main.mode) printf '%s\\n' "${TEST_MODE}" ;;
  r76s_reboot.main.hour) printf '%s\\n' "${TEST_HOUR}" ;;
  r76s_reboot.main.minute) printf '%s\\n' "${TEST_MINUTE}" ;;
  r76s_reboot.main.weekdays) printf '%s\\n' "${TEST_WEEKDAYS}" ;;
  *) exit 1 ;;
esac
"""
        )
        self.uci.chmod(0o755)
        cron = self.bin / "cron"
        cron.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$*\" >> {self.cron_log}\n")
        cron.chmod(0o755)
        logger = self.bin / "logger"
        logger.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$*\" >> {self.logger_log}\n")
        logger.chmod(0o755)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def sync(self, *, enabled="0", mode="daily", hour="3", minute="0", weekdays="1", monthday="1", plan2="", date=""):
        env = os.environ.copy()
        env.update({
            "PATH": f"{self.bin}:{env['PATH']}",
            "TEST_ENABLED": enabled,
            "TEST_MODE": mode,
            "TEST_DATE": date,
            "TEST_MONTHDAY": monthday,
            "TEST_PLAN2": plan2,
            "TEST_HOUR": hour,
            "TEST_MINUTE": minute,
            "TEST_WEEKDAYS": weekdays,
            "R76S_REBOOT_CRONTAB": str(self.crontab),
            "R76S_REBOOT_CRON_INIT": str(self.bin / "cron"),
            "R76S_REBOOT_LOGGER": str(self.bin / "logger"),
        })
        return subprocess.run(["sh", str(HELPER), "sync"], env=env, text=True, capture_output=True, check=False)

    def cron_text(self) -> str:
        return self.crontab.read_text() if self.crontab.exists() else ""

    def test_01_default_install_is_disabled(self):
        self.assertIn("option enabled '0'", CONFIG.read_text())
        result = self.sync()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("BEGIN R76S-SCHEDULED-REBOOT", self.cron_text())

    def test_02_daily_schedule(self):
        result = self.sync(enabled="1", mode="daily", hour="3", minute="0")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("0 3 * * * /usr/libexec/r76s/r76s-scheduled-reboot run", self.cron_text())

    def test_03_weekly_schedule(self):
        result = self.sync(enabled="1", mode="weekly", hour="22", minute="15", weekdays="1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("15 22 * * 1 /usr/libexec/r76s/r76s-scheduled-reboot run", self.cron_text())

    def test_04_multiple_weekdays_are_preserved(self):
        result = self.sync(enabled="1", mode="weekly", weekdays="5,1,5,3")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("0 3 * * 1,3,5 /usr/libexec/r76s/r76s-scheduled-reboot run", self.cron_text())

    def test_05_modifying_schedule_removes_old_line(self):
        self.sync(enabled="1", mode="daily", hour="3")
        result = self.sync(enabled="1", mode="weekly", hour="7", weekdays="0,6")
        self.assertEqual(result.returncode, 0, result.stderr)
        text = self.cron_text()
        self.assertNotIn("0 3 * * *", text)
        self.assertEqual(text.count("BEGIN R76S-SCHEDULED-REBOOT"), 1)

    def test_06_disabling_removes_existing_task(self):
        self.sync(enabled="1")
        result = self.sync(enabled="0")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("R76S-SCHEDULED-REBOOT", self.cron_text())

    def test_07_service_restart_has_no_duplicate_tasks(self):
        self.crontab.parent.mkdir(parents=True, exist_ok=True)
        self.crontab.write_text(
            "MAILTO=root\n# BEGIN R76S-SCHEDULED-REBOOT\nold\n# END R76S-SCHEDULED-REBOOT\n"
            "# BEGIN R76S-SCHEDULED-REBOOT\nduplicate\n# END R76S-SCHEDULED-REBOOT\n"
        )
        result = self.sync(enabled="1", mode="daily", hour="9", minute="5")
        self.assertEqual(result.returncode, 0, result.stderr)
        text = self.cron_text()
        self.assertEqual(text.count("BEGIN R76S-SCHEDULED-REBOOT"), 1)
        self.assertIn("MAILTO=root", text)

    def test_08_invalid_time_leaves_cron_unchanged(self):
        self.sync(enabled="1", hour="3")
        before = self.cron_text()
        result = self.sync(enabled="1", hour="24")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(before, self.cron_text())

    def test_09_config_is_an_upgrade_preserved_conffile(self):
        makefile = (PKG / "Makefile").read_text()
        self.assertIn("/etc/config/r76s_reboot", makefile)
        self.assertIn("conffiles", makefile)
        self.assertIn("option enabled '0'", CONFIG.read_text())

    def test_10_manual_reboot_is_post_only_and_token_checked(self):
        text = CONTROLLER.read_text()
        self.assertIn('entry({"admin", "system", "r76s_scheduled_reboot", "reboot"}, post("action_reboot"))', text)
        self.assertIn('token ~= dispatcher.context.authtoken', text)
        self.assertIn('http.formvalue("confirm") ~= "1"', text)

    def test_11_system_clock_uses_router_timezone(self):
        text = CONTROLLER.read_text()
        self.assertIn('os.date("*t", now)', text)
        self.assertIn('os.date("%Z")', text)
        self.assertIn('os.date("%Y-%m-%d %H:%M:%S %Z", candidate)', text)

    def test_12_ui_has_daily_weekly_and_multiple_day_controls(self):
        text = VIEW.read_text()
        for marker in ('value="daily"', 'value="weekly"', 'name="weekday"', 'name="hour"', 'name="minute"'):
            self.assertIn(marker, text)
        self.assertIn("设备将立即重启并暂时断开网络", text)

    def test_13_acl_has_no_reboot_ubus_method_and_package_is_selected(self):
        acl = json.loads(ACL.read_text())
        self.assertNotIn('"reboot":', json.dumps(acl))
        config = (ROOT / "config/R76S-V2.config").read_text()
        self.assertIn("CONFIG_PACKAGE_luci-app-r76s-scheduled-reboot=y", config)
        self.assertTrue(INIT.exists())


    def test_14_monthly_and_weekly(self):
        result = self.sync(enabled="1",mode="monthly",monthday="31",plan2="1")
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn("0 3 31 * * /usr/libexec/r76s/r76s-scheduled-reboot run main",self.cron_text())
        self.assertIn("55 17 * * 2,6 /usr/libexec/r76s/r76s-scheduled-reboot run plan2",self.cron_text())
        self.assertEqual(self.sync(plan2="1").returncode,0)
        self.assertNotIn("run main",self.cron_text())
        self.assertIn("run plan2",self.cron_text())

    def test_15_reject_cron_injection(self):
        self.sync(enabled="1")
        before=self.cron_text()
        for day in ["0","32","1;echo X","*","2,3"]:
            self.assertNotEqual(self.sync(enabled="1",mode="monthly",monthday=day).returncode,0)
            self.assertEqual(self.cron_text(),before)

    def test_16_unclosed_marker_preserves_other_tasks(self):
        self.sync()
        before="# BEGIN R76S-SCHEDULED-REBOOT\n0 * * * * /usr/bin/example\n"
        self.crontab.write_text(before)
        self.assertNotEqual(self.sync(enabled="1").returncode,0)
        self.assertEqual(self.cron_text(),before)


    def test_17_exact_date_validates_calendar(self):
        r=self.sync(enabled="1",mode="once",date="2028-02-29")
        self.assertEqual(r.returncode,0,r.stderr)
        previous=self.cron_text()
        self.assertIn("0 3 29 2 * /usr/libexec/r76s/r76s-scheduled-reboot run main",previous)
        for invalid in ("", "2027-02-29", "2028-02-30", "2029-04-31", "2029-00-03",
                        "2029-10-00", "2027-10-07; echo x", "2030-1-2"):
            self.assertNotEqual(self.sync(enabled="1",mode="once",date=invalid).returncode,0)
            self.assertEqual(self.cron_text(),previous)

    def helper_functions(self, test):
        # Extract only the journal and date helpers. There is no reboot
        # executable, process detection or host service call in this fixture.
        source=HELPER.read_text()
        functions=source[source.index("remember() {"):source.index("record() {")]
        command="set -efu\numask 077\nhistory=./history\nboot_id=./boot-id\n"+functions+test
        r=subprocess.run(["sh","-c",command],cwd=self.root,text=True,capture_output=True)
        self.assertEqual(r.returncode,0,r.stderr)

    def test_18_due_checks_full_date_and_slot(self):
        self.helper_functions("""
            date() { echo '2028-02-29 08 09 2'; }
            mode=once; hour=8; minute=9; once_date=2028-02-29
            due
            once_date=2032-02-29
            if due; then exit 1; fi
            mode=weekly; weekdays=2,5; due
            weekdays=1,3
            if due; then exit 1; fi
            mode=monthly; monthday=29; due
            monthday=28
            if due; then exit 1; fi
            mode=daily; hour=9
            if due; then exit 1; fi
        """)

    def test_19_journal_handles_boot_change_and_failed_commands(self):
        self.helper_functions("""
            slot=plan2; echo abc > boot-id; remember requested; observe_boot
            echo def > boot-id; observe_boot; observe_boot
            slot=manual; remember requested; remember failed
            echo 123 > boot-id; observe_boot
        """)
        journal=self.root/"history"
        self.assertEqual([line.split()[1:] for line in journal.read_text().splitlines()],
            [["requested","plan2","abc"],["observed","plan2","def"],
             ["requested","manual","def"],["failed","manual","def"]])
        self.assertEqual(journal.stat().st_mode&0o777,0o600)

    def test_20_journal_is_bounded(self):
        journal=self.root/"history"
        journal.write_text("1 requested manual abc\n"*40)
        self.helper_functions("slot=main; echo abc > boot-id; remember failed")
        self.assertEqual(len(journal.read_text().splitlines()),32)
        self.assertIn("failed main abc",journal.read_text().splitlines()[-1])


if __name__ == "__main__":
    unittest.main(verbosity=2)
