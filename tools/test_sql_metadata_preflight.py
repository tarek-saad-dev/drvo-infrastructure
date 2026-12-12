"""Exercise the actual embedded remote shell with fake SQL and host commands."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/sql-metadata.yml"


class SqlMetadataPreflightTests(unittest.TestCase):
    def setUp(self):
        source = WORKFLOW.read_text(encoding="utf-8")
        job = source.split("\n  verify:\n", 1)[1]
        runner = "\n".join(line[10:] for line in job.split("        run: |\n", 1)[1].splitlines()) + "\n"
        self.remote = runner.split("<<'REMOTE'\n", 1)[1].split("\nREMOTE\n", 1)[0] + "\n"
        subprocess.run(["bash", "-n"], input=runner, text=True, check=True)
        subprocess.run(["bash", "-n"], input=self.remote, text=True, check=True)
        self.temp = tempfile.TemporaryDirectory(prefix="drvo-preflight-")
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.data = root / "data"
        self.data.mkdir()
        self.bin = root / "bin"
        self.bin.mkdir()
        self.env = {
            "PATH": str(self.bin) + ":/usr/bin:/bin",
            "FIXTURE_DATA": str(self.data),
            "FIXTURE_FREE": str(4096 * 1048576),
            "FIXTURE_NAME_COUNT": "0",
            "FIXTURE_FILE_COUNT": "0",
            "FIXTURE_ACCESS": "yes",
        }
        self.stub("sqlcmd", """
import os, sys
q = sys.argv[sys.argv.index('-Q') + 1]
if any(word in q.upper() for word in ('CREATE DATABASE ', 'DROP DATABASE ', 'ALTER DATABASE ', 'CREATE LOGIN ', 'GRANT ', 'INSERT INTO ', 'DELETE FROM ')):
    sys.exit(99)
if 'InstanceDefaultDataPath' in q or 'InstanceDefaultLogPath' in q:
    print(os.environ['FIXTURE_DATA'])
elif 'LOWER(name)' in q:
    print(os.environ['FIXTURE_NAME_COUNT'])
elif 'sys.master_files' in q:
    print(os.environ['FIXTURE_FILE_COUNT'])
elif "name=N'DRVO_ERP_STAGING' AND state=0" in q:
    print(1)
else:
    print('FIXTURE_METADATA')
""")
        self.stub("df", """
import os
print('Filesystem 1-blocks Used Available Capacity Mounted')
print('fixture 99999999999 1 ' + os.environ['FIXTURE_FREE'] + ' 1% /fixture')
""")
        self.stub("runuser", """
import os, sys
assert sys.argv[1:5] in (['-u','mssql','--','test'],)
assert sys.argv[5] in ('-w','-x')
sys.exit(0 if os.environ['FIXTURE_ACCESS'] == 'yes' else 1)
""")

    def stub(self, name, content):
        path = self.bin / name
        path.write_text("#!" + sys.executable + "\n" + content, encoding="utf-8")
        path.chmod(0o700)

    def run_probe(self, candidate="yes", **changes):
        return subprocess.run(["bash", "-c", self.remote], input="fixture-only\n" + candidate + "\n",
                              text=True, capture_output=True, timeout=10,
                              env={**self.env, **changes})

    def test_ordinary_metadata_does_not_check_candidate(self):
        p = self.run_probe("no", FIXTURE_NAME_COUNT="1")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("SQLSERVER_INSTANCE_PREFLIGHT=COMPLETE_NO_CREATION", p.stdout)
        self.assertNotIn("CANDIDATE_PREFLIGHT=", p.stdout)

    def test_candidate_success(self):
        p = self.run_probe()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("CANDIDATE_PREFLIGHT=COMPLETE_NO_CREATION", p.stdout)
        self.assertIn("CANDIDATE_FILE_ABSENCE=PASS", p.stdout)
        self.assertNotIn(str(self.data), p.stdout)

    def test_candidate_rejects_collisions_and_insufficient_capacity(self):
        for changes in ({"FIXTURE_NAME_COUNT": "1"}, {"FIXTURE_FILE_COUNT": "1"},
                        {"FIXTURE_FREE": str(2048 * 1048576)}, {"FIXTURE_ACCESS": "no"}):
            with self.subTest(changes=changes):
                p = self.run_probe(**changes)
                self.assertNotEqual(p.returncode, 0)
                self.assertNotIn("CANDIDATE_PREFLIGHT=", p.stdout)

    def test_physical_file_and_symlink_collision(self):
        path = self.data / "drvo_stg_erp_create_probe.mdf"
        path.write_text("fixture", encoding="utf-8")
        p = self.run_probe()
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(path.read_text(), "fixture")
        path.unlink()
        path.symlink_to(self.data / "missing")
        p = self.run_probe()
        self.assertNotEqual(p.returncode, 0)
        self.assertTrue(path.is_symlink())

    def test_invalid_mode_and_path(self):
        self.assertNotEqual(self.run_probe("other").returncode, 0)
        self.assertNotEqual(self.run_probe(FIXTURE_DATA=str(self.data) + "/..").returncode, 0)


if __name__ == "__main__":
    unittest.main()
