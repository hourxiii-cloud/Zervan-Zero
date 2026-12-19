"""PMC admission records are never overwritten or shared (defect found by Seat B on 51a03782).

Before the fix, two admissions in the same second against the same commit wrote the same file:
run one after the other, the second overwrote the first; run together, both wrote into one file.
"""
import os
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADMIT = ROOT / "tools" / "pmc_admit.sh"
SEAL = ROOT / "tools" / "pmc_seal.sh"


class PmcAdmitRecordUniquenessTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.logs = base / "logs"
        self.env = dict(os.environ, SEAL_DIR=str(base / "seal"), LOG_DIR=str(self.logs))
        subprocess.run(["bash", str(SEAL)], env=self.env, check=True, capture_output=True, text=True)
        self.datasets = []
        for i in range(10):
            p = base / f"dataset_{i}.csv"
            p.write_text(f"row,{i}\n", encoding="utf-8")
            self.datasets.append(p)

    def tearDown(self):
        self.tmp.cleanup()

    def admit(self, dataset):
        r = subprocess.run(["bash", str(ADMIT), "--dataset", str(dataset)],
                           env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout.strip().splitlines()[-1].removeprefix("Record: ")

    def records(self):
        out = {}
        for f in sorted(self.logs.glob("pmc_admit_*.txt")):
            text = f.read_text(encoding="utf-8")
            out[f.name] = [l.removeprefix("DATASET_PATH: ") for l in text.splitlines() if l.startswith("DATASET_PATH: ")]
            self.assertEqual(text.count("PMC ADMIT RECORD"), 1, f.name)
            self.assertEqual(text.count("RESULT: ADMIT"), 1, f.name)
        return out

    def test_sequential_admissions_keep_every_record(self):
        names = [self.admit(d) for d in self.datasets[:3]]
        self.assertEqual(len(set(names)), 3)
        recs = self.records()
        self.assertEqual(len(recs), 3)
        self.assertEqual(sorted(p for v in recs.values() for p in v),
                         sorted(str(d) for d in self.datasets[:3]))

    def test_concurrent_admissions_never_share_a_record(self):
        with ThreadPoolExecutor(max_workers=10) as pool:
            names = list(pool.map(self.admit, self.datasets))
        self.assertEqual(len(set(names)), 10)
        recs = self.records()
        self.assertEqual(len(recs), 10)
        for name, paths in recs.items():
            self.assertEqual(len(paths), 1, name)
        self.assertEqual(sorted(p for v in recs.values() for p in v),
                         sorted(str(d) for d in self.datasets))

    def test_record_names_its_own_id(self):
        name = self.admit(self.datasets[0])
        text = Path(name).read_text(encoding="utf-8")
        admit_id = Path(name).name.removeprefix("pmc_admit_").removesuffix(".txt")
        self.assertIn(f"ADMIT_ID: {admit_id}", text)


if __name__ == "__main__":
    unittest.main()
