#!/usr/bin/env python3
"""No two names may be one name on another computer (Human Gate, 2026-12-29).

    python3 -I -B kit/tools/check_names.py <folder> [<folder> ...]

macOS and Windows ignore letter case by default, and macOS also treats two spellings of one accented letter as the same. Two
paths of one folder tree that differ only in that way would become one file there. This check fails on such a pair, files and
folders alike. It never follows a link and changes nothing. It first proves itself on made-up lists."""
import os
import sys
import unicodedata


def clashes(paths) -> list[list[str]]:
    """Groups of different paths, or of folders on the way to them, that are one path when letter case is ignored."""
    seen: dict[str, set[str]] = {}
    for path in paths:
        parts = path.split("/")
        for n in range(1, len(parts) + 1):
            name = "/".join(parts[:n])
            seen.setdefault(unicodedata.normalize("NFC", unicodedata.normalize("NFC", name).casefold()), set()).add(name)
    return sorted(sorted(group) for group in seen.values() if len(group) > 1)


def paths_of(folder: str) -> list[str]:
    found = []
    for here, folders, files in os.walk(folder):
        if here == folder and ".git" in folders:
            folders.remove(".git")
        found += [os.path.relpath(os.path.join(here, n), folder).replace(os.sep, "/") for n in (*folders, *files)]
    return found


CASES = (
    ("different names", ["a/b", "a/c", "d"], []),
    ("two files", ["a/README.md", "a/readme.md"], [["a/README.md", "a/readme.md"]]),
    ("two folders", ["Chunking/x", "chunking/y"], [["Chunking", "chunking"]]),
    ("a folder deeper down", ["a/B/x", "a/b/y"], [["a/B", "a/b"]]),
    ("a file and a folder", ["Docs", "docs/x"], [["Docs", "docs"]]),
    ("one letter written two ways", ["caf\u00e9", "cafe\u0301"], [["cafe\u0301", "caf\u00e9"]]),
    ("the same file name in two folders", ["a/README.md", "b/README.md"], []),
)


def main() -> int:
    for name, paths, want in CASES:
        if clashes(paths) != want:
            print(f"FAIL  self-test: {name}: {clashes(paths)}")
            return 1
    total = 0
    for folder in sys.argv[1:]:
        paths = paths_of(folder)
        found = clashes(paths)
        if not paths or found:
            print(f"FAIL  {folder}: " + (" and ".join(map(ascii, found[0])) + " are one name where letter case is ignored" if found else "empty"))
            return 1
        total += len(paths)
    print(f"{total} names in {len(sys.argv) - 1} folder(s), none alike but for letter case; {len(CASES)}/{len(CASES)} self-tests")
    return 0 if sys.argv[1:] else 1


if __name__ == "__main__":
    raise SystemExit(main())
