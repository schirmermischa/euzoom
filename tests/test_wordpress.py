"""The WordPress plugin's PHP against WordPress stubs (tests/wp_harness.php), and its query filter against the shared vectors."""
import pathlib
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).parent.parent
PHP = shutil.which("php")
pytestmark = pytest.mark.skipif(PHP is None, reason="php not installed")


def run(*args):
    r = subprocess.run([PHP, *map(str, args)], capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout + r.stderr


def test_plugin_php_behaviour():
    code, out = run(ROOT / "tests" / "wp_harness.php", ROOT / "wordpress" / "euzoom")
    assert code == 0, out
    assert "FAIL" not in out and out.strip().endswith("all ok")


def test_php_query_filter_matches_shared_vectors(tmp_path):
    t = tmp_path / "t.php"
    t.write_text("""<?php define('ABSPATH','/'); require $argv[1];
$v = json_decode(file_get_contents($argv[2]), true); $bad = 0;
foreach ($v as $i => $x) { if ((euzoom_check_adql($x['service'], $x['query']) === null) !== $x['ok']) { $bad++; echo "MISMATCH $i {$x['why']}\\n"; } }
echo count($v) . " vectors, $bad mismatches\\n"; exit($bad ? 1 : 0);""")
    code, out = run(t, ROOT / "wordpress" / "euzoom" / "tapguard.php", ROOT / "tests" / "tap_vectors.json")
    assert code == 0, out


def test_php_files_lint():
    for f in ("euzoom.php", "tapguard.php", "uninstall.php"):
        code, out = run("-l", ROOT / "wordpress" / "euzoom" / f)
        assert code == 0, out
