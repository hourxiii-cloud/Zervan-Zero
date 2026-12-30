"""Break list for kit/deploy (inversion testing). Each entry: (name, exact text in the target, replacement).
V targets kit/deploy/validate_deployment.py and must be caught by kit/deploy/test_deployment.py;
S targets kit/deploy/check_repository_settings.py and must be caught by kit/deploy/test_settings.py.
Run by kit/deploy/inversions/run_inversions.py: every entry must match its target exactly once and every mutant
must be caught. A change to the checkers that a break no longer matches fails the run; update the entry in the
same change, never delete it to make the run pass."""
V=[("unmatched files ignored","    if unmatched:\n","    if False and unmatched:\n"),
   ("dead rules ignored","    if dead:\n","    if False and dead:\n"),
   ("sentinel reclassification ignored","    if wrong:\n","    if False and wrong:\n"),
   ("wildcard rules allowed",'and valid_pattern(x["pattern"])',"and True"),
   ("label_only not required",' or hg.get("label_only") is not True',''),
   ("principal not required",'or not isinstance(basis.get("principal"), dict) or basis["principal"].get("platform") != "github"','or False'),
   ("principal id type unchecked",'or type(basis["principal"].get("account_id")) is not int or basis["principal"]["account_id"] <= 0','or False'),
   ("repository mismatch passes","    elif here.lower() != want.lower():","    elif False:"),
   ("carried fingerprint in baseline passes","        if fp:\n","        if False:\n"),
   ("provisioned without fingerprint passes","        if not has_fp:","        if False:"),
   ("rollback mislabelled as activation",'"rolled_back": "ROLLED BACK','"rolled_back": "PROVISIONED'),
   ("indeterminate becomes PASS",'            return "UNVERIFIED", f"lifecycle state cannot','            return "STATE", f"lifecycle state cannot'),
   ("missing crypto becomes PASS",'            return "UNVERIFIED", ("this environment','            return "STATE", ("this environment'),
   ("other refusal becomes UNVERIFIED",'    return "FAIL", f"the envelope policy refuses this tree','    return "UNVERIFIED", f"the envelope policy refuses this tree'),
   ("unknown state passes",'    return "FAIL", f"the envelope policy returned an unknown state','    return "STATE", f"the envelope policy returned an unknown state'),
   ("originating label mismatch passes",'        if reg.get("human_gate") != label:','        if False:'),
   ("exit 0 on failure","    return 1 if r.failed else 0","    return 0")]
S=[("missing binding entry passes","if entries.get(c) != [ACTIONS_APP_ID]]","if c in entries and ACTIONS_APP_ID not in entries[c]]"),
   ("no checks array passes",'        elif not isinstance(rsc.get("checks"), list):\n            put("UNVERIFIED"','        elif not isinstance(rsc.get("checks"), list):\n            put("PASS"'),
   ("strict unchecked",'put("PASS" if rsc.get("strict") is True else "FAIL", 3','put("PASS", 3'),
   ("admins unchecked",'        if not (p.get("enforce_admins") or {}).get("enabled"):','        if False:'),
   ("other writers allowed","            if others:","            if False:"),
   ("principal without write passes",'            elif not any(c.get("id") == pid for c in writers):','            elif False:'),
   ("foreign merger passes","            if wrong:","            if False:"),
   ("unreadable becomes PASS",'        put("UNVERIFIED", n, f"{what}: not readable','        put("PASS", n, f"{what}: not readable'),
   ("immutability unchecked",'put("PASS" if im.get("enabled") is True else "FAIL", 5','put("PASS", 5')]
S+=[("collaborator pagination ignored","            if len(cbody) < 100 or pages >= 50:","            if True:"),
    ("merge order taken from the listing",'            merged = sorted((x for x in fetched if x.get("merged_at")), key=lambda x: x["merged_at"], reverse=True)[:10]','            merged = [x for x in fetched if x.get("merged_at")][:10]'),
    ("completeness assumed","            complete = len(fetched) < 50 or","            complete = True or")]
V+=[("authority file outside the repository accepted",'    if not os.path.realpath(path).startswith(os.path.realpath(repo) + os.sep):','    if False:'),
    ("authority file class unchecked",'    if cls is not None and os.path.lexists(path) and cls.get(rel) != want:','    if False:'),
    ("K3 not compared with the authenticated build","        if build_fp != fp:","        if False:"),
    ("carried cutover build accepted as unprovisioned","        if carried:","        if False:"),
    ("mandatory gates not required","        if missing:\n            problems.append(f\"required_checks must include","        if False:\n            problems.append(f\"required_checks must include"),
    ("frozen core sentinel removed",'                     "core/": "originating_provenance"}','                     }'),
    ("deleted tracked files counted","                          if p and os.path.lexists(os.path.join(repo, p)))","                          if p)")]
S+=[("any 404 treated as unprotected",'    if code == 404 and isinstance(p, dict) and "not protected" in str(p.get("message", "")).lower():','    if code == 404:'),
    ("bypass allowances ignored","        if holders:","        if False:"),
    ("ruleset bypass actors ignored","        if bypassing:","        if False:"),
    ("local-only actions pass",'            put("FAIL", 6, f"only local actions allowed','            put("PASS", 6, f"only local actions allowed'),
    ("role_name ignored",'str(c.get("role_name", "")).lower() in WRITE_ROLES or ','False or '),
    ("branch not URL-encoded",'    qb = urllib.parse.quote(branch, safe="")','    qb = branch'),
    ("unprotected branch hides checks 2-4",'        for n, what in ((2, "required checks"), (3, "strict"), (4, "PR / admins / force push"), (9, "bypass allowances")):','        for n, what in ():')]
# rev 7 (Seat B B-PR08-R6-01, R6-02; Sourcery 7, 8)
V+=[("build authentication skipped in signed states","    auth = authenticate_build(repo, mod, st) if","    auth = None if"),
    ("V0 not run on the cutover build",'        mod._check_package(repo, os.path.join(repo, *mod.PACKAGE.split("/")), a)','        pass'),
    ("unauthenticated build passes","        if build_auth is not None:","        if False:"),
    ("default treats the build as authenticated","build_fp=None, carried=(), build_auth=NOT_CHECKED):","build_fp=None, carried=(), build_auth=None):"),
    ("abort read from the cutover section",'        sec = p["abort"] if state == "aborted" else p["cutover"]','        sec = p["cutover"]'),
    ("--require-lifecycle ignored",'    if outcome == "UNVERIFIED" and require:','    if False:')]
S+=[("rulesets: only the first page read","        if len(last) < 100:\n            break\n","        break\n"),
    ("malformed ruleset entries skipped","                unread.append(repr(x)[:40])","                pass"),
    ("incomplete ruleset enumeration passes",'        put("UNVERIFIED", 10, f"more than','        put("PASS", 10, f"more than'),
    ("action patterns matched without the version","fnmatch.fnmatchcase(ref, pt)",'fnmatch.fnmatchcase(ref.split("@")[0], pt.split("@")[0])'),
    ("third-party workflow references ignored",'refs.update(r for r in USES.findall(body) if not r.startswith("./"))','refs.update(r for r in USES.findall(body) if r.startswith("actions/"))'),
    ("verified-creator rule taken as allowed",'    return None if sel.get("verified_allowed") is True else False','    return True if sel.get("verified_allowed") is True else False'),
    ("no workflow to check against passes",'            put("UNVERIFIED", 6, f"Actions policy {allowed!r}, but no workflow','            put("PASS", 6, f"Actions policy {allowed!r}, but no workflow')]
# rev 8 (Sourcery #1)
V+=[("authority references not pinned to the designated files","    if what in DESIGNATED and rel != DESIGNATED[what]:","    if False:")]
# PR-09 independent review: 18 breaks designed by the fresh reviewer that survived the PR-08 self-tests;
# each now has a self-test case that catches it.
V += [('N1 DIR/** matches sibling prefix (PR-09 review)', '        return path.startswith(pattern[:-2])', '        return path.startswith(pattern[:-3])'), ('N3 required_checks element type unchecked (PR-09 review)', '            or not all(isinstance(c, str) and c for c in basis["required_checks"]) \\\n', ''), ('N4 repository name pattern loosened (PR-09 review)', 'REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")', 'REPO_RE = re.compile(r"^.+/.+$")'), ('N5 parent repository listing used for a subdirectory (PR-09 review)', '    if top.returncode == 0 and os.path.realpath(top.stdout.strip()) == os.path.realpath(repo):', '    if top.returncode == 0:'), ('N8 fingerprint not lower-cased (PR-09 review)', '    fp = open(fp_path, encoding="utf-8").read().strip().lower() if', '    fp = open(fp_path, encoding="utf-8").read().strip() if'), ('N9 dotdot rule patterns allowed (PR-09 review)', ' and not body.startswith("/") and ".." not in body.split("/")', ' and not body.startswith("/")'), ('N10 blank deployment_id allowed (PR-09 review)', ' or not a["deployment_id"].strip():', ':'), ('N11 is_originating_deployment type unchecked (PR-09 review)', '    if not isinstance(a.get("is_originating_deployment"), bool):', '    if False:'), ('N12 pqc-r8-cutover sentinel prefix removed (PR-09 review)', ' "candidates/pqc-r8-cutover/": "deployment_evidence",', ''), ('N13 binding compared case-sensitively off: substring (PR-09 review)', '    elif here.lower() != want.lower():', '    elif want.lower() not in here.lower():')]
S += [('N2 branch deletion allowed (PR-09 review)', '        if (p.get("allow_deletions") or {}).get("enabled"):', '        if False:'), ('N4 mandatory gates not added (PR-09 review)', '    required = list(dict.fromkeys(list(MANDATORY_CHECKS) + required))', '    required = list(required)'), ('N5 Actions disabled passes (PR-09 review)', '        if ap.get("enabled") is not True:', '        if False:'), ('N6 merger compared by login (PR-09 review)', '                elif mb.get("id") != pid:', '                elif mb.get("login") != plogin:'), ('N7 50-page collaborator limit ignored (PR-09 review)', '        if code == 200 and isinstance(cbody, list) and pages < 50:', '        if code == 200 and isinstance(cbody, list):'), ('N9 GitHub-owned by prefix (PR-09 review)', '    if sel.get("github_owned_allowed") is True and owner in GITHUB_OWNED:', '    if sel.get("github_owned_allowed") is True and owner.startswith(GITHUB_OWNED):'), ('N10 .yaml workflows not read (PR-09 review)', ' +\n                   glob.glob(os.path.join(repo_dir, ".github", "workflows", "*.yaml")))', ')'), ('N11 evaluate-mode rulesets skipped (PR-09 review)', '            if x.get("enforcement") not in ("active", "evaluate"):', '            if x.get("enforcement") != "active":')]
# PR-17 (Seat B finding on PR-16): package-fire is mandatory (Human Gate ruling HG-2026-12-25-F1).
V += [('package-fire not mandatory (PR-17)', '"deploy-inversions", "package-fire")', '"deploy-inversions")')]
S += [('package-fire not mandatory (PR-17)', '"deploy-inversions", "package-fire")', '"deploy-inversions")')]
# PR-40 (Human Gate decision 2026-12-30, option C, after the red gate of PR #76): gate is mandatory.
V += [('gate not mandatory (PR-40)', '("gate", "trusted-gate",', '("trusted-gate",')]
S += [('gate not mandatory (PR-40)', '("gate", "trusted-gate",', '("trusted-gate",')]
