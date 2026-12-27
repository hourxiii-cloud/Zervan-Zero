# Zervan v42.5.2 — Null-Space Collapse increment 03

Install on development/v42.5.2 after the two existing Box/World increments.
This package adds the qualified availability adapter, native analytical call
profile, contract, full 31-section final candidate, supplied promotion record,
T1–T16 executable mapping, example, and local validation receipt.

It includes no version-pointer rewrite, external execution, or automatic merge.
The source's Human approval and conversational qualification remain archived as
provided. Repository integration is performed with the included installer.

## Codespaces

From the repository root, after uploading this ZIP:

```bash
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
git fetch origin
git switch development/v42.5.2
git pull --ff-only origin development/v42.5.2
git merge --ff-only origin/main
collapse_package=$(mktemp -d)
unzip -q Zervan_v42.5.2_Null_Space_Collapse_Increment.zip -d "$collapse_package"
bash "$collapse_package/apply_to_development_branch.sh" "$PWD"
while IFS= read -r path; do git add -- "$path"; done < "$collapse_package/FILES"
git commit -F "$collapse_package/COMMIT_MESSAGE.txt"
git push -u origin development/v42.5.2
```

The installer verifies dependency hashes, package hashes, branch, ancestor and
conflicting destination files before copying. Tests fail closed. It does not
stage unrelated user files. Reapplying identical payload is permitted; an
already-committed application naturally has nothing new to commit.

The exact same tests run in the package fixture passed locally. See the receipt
for the bounded evidence claim: supplied qualification judgments are enforced;
this is not proof of automatic semantic qualification by a language model.
