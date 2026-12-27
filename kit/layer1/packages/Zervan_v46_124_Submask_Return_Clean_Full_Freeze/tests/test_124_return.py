import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "implementation"))
from tools.submask_candidate import remask

def test_frozen_124_return():
    r = remask(124, 16, list(range(8)), list(range(4)), list(range(8, 16)),
               "frozen-fixture:raw-124")
    assert r["baseline_units"] == 124
    assert r["old_selected"] == 124
    assert r["new_selected"] == 7
    assert r["removed_value"] == 12
    assert r["exposed_value"] == 0
    assert r["created_raw_bits"] == 0
    assert (r["new_selected"] << 4) | r["removed_value"] == 124

if __name__ == "__main__":
    test_frozen_124_return()
    print("PASS: X=7; removed=12; exposed=0; reconstruction=124")
