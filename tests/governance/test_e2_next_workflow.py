#!/usr/bin/env python3
"""Offline governance tests; real local Git, mocked network push/GitHub calls."""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
GIT = shutil.which("git")
URL = "https://github.com/iamqthanq/Seminar_RapidFlow"
ZERO = "0" * 40
BRANCH = "feature/rf79-e2-next-governance"
passed = 0

def run(args, cwd, env=None, data=None, ok=True):
    p = subprocess.run(args, cwd=cwd, env=env, input=data, text=True, capture_output=True)
    if (p.returncode == 0) != ok:
        raise AssertionError(f"{args}: rc={p.returncode}\n{p.stdout}\n{p.stderr}")
    return p

def check(name, args, cwd, env=None, data=None, ok=True, contains=None):
    global passed
    p = run(args, cwd, env, data, ok)
    if contains and contains not in p.stdout + p.stderr:
        raise AssertionError(f"{name}: missing {contains!r}\n{p.stdout}\n{p.stderr}")
    passed += 1
    print("PASS", name)
    return p

with tempfile.TemporaryDirectory(prefix="rf79-governance-test-") as tmp:
    root = pathlib.Path(tmp)
    repo = root / "repo"
    repo.mkdir()
    def git(*args):
        return run([GIT, *args], repo).stdout.strip()
    git("init", "-q", "-b", "E2-Next")
    git("config", "user.name", "Offline Test")
    git("config", "user.email", "offline@example.invalid")
    git("config", "core.hooksPath", ".githooks")
    git("config", "push.default", "nothing")
    git("remote", "add", "origin", URL)
    git("commit", "-q", "--allow-empty", "-m", "base")
    base = git("rev-parse", "HEAD")
    git("update-ref", "refs/remotes/origin/E2-Next", base)
    git("switch", "-q", "-c", BRANCH)
    git("commit", "-q", "--allow-empty", "-m", "feature")
    head = git("rev-parse", "HEAD")
    git("switch", "-q", "-c", "other", base)
    git("commit", "-q", "--allow-empty", "-m", "divergent")
    divergent = git("rev-parse", "HEAD")
    git("switch", "-q", BRANCH)
    (repo / ".githooks").mkdir()
    (repo / "scripts").mkdir()
    for f in [".githooks/pre-push", "scripts/e2_next_policy_common.sh", "scripts/push_issue_branch.sh", "scripts/open_issue_pr.sh"]:
        shutil.copy2(ROOT / f, repo / f)

    def ref(branch=BRANCH, remote=None, localsha=head, remotesha=ZERO):
        return f"refs/heads/{branch} {localsha} refs/heads/{remote or branch} {remotesha}\n"
    hook = [str(repo / ".githooks/pre-push"), "origin", URL]
    check("hook allows fresh RF79 same-name feature", hook, repo, data=ref())
    check("hook allows feature fast-forward", hook, repo, data=ref(remotesha=base))
    for protected in ["E2-Next", "main", "QuangThang"]:
        check("hook blocks " + protected + " target", hook, repo, data=ref(remote=protected), ok=False)
    check("hook blocks other feature", hook, repo, data=ref(remote="feature/rf80-other"), ok=False)
    check("hook blocks delete", hook, repo, data=ref(localsha=ZERO), ok=False)
    check("hook blocks mismatched SHA", hook, repo, data=ref(localsha=base), ok=False)
    check("hook blocks non-fast-forward", hook, repo, data=ref(remotesha=divergent), ok=False)
    check("hook blocks multi-ref", hook, repo, data=ref()+ref(), ok=False)
    check("hook blocks empty ref stream", hook, repo, data="", ok=False)
    check("hook blocks alternate remote name", [hook[0], "other", URL], repo, data=ref(), ok=False)
    check("hook blocks alternate remote URL", [hook[0], "origin", URL+"-other"], repo, data=ref(), ok=False)
    for name in ["E2-Next", "feature/rf78-old", "feature/rf100-future"]:
        if name != "E2-Next":
            git("branch", name, head)
        git("switch", "-q", name)
        check("hook current branch " + name, hook, repo, data=ref(branch=name, localsha=git("rev-parse","HEAD")), ok=name.startswith("feature/rf100"))
    git("switch", "-q", BRANCH)
    git("update-ref", "refs/remotes/origin/E2-Next", divergent)
    check("hook blocks disconnected feature ancestry", hook, repo, data=ref(), ok=False)
    git("update-ref", "refs/remotes/origin/E2-Next", base)

    fake = root / "bin"
    fake.mkdir()
    log = root / "network.jsonl"
    git_stub = """import os, sys, json
args = sys.argv[1:]
if args and args[0] == 'ls-remote':
    target = args[-1]
    sha=os.environ['LIVE_BASE'] if target.endswith('/E2-Next') else os.environ.get('LIVE_FEATURE','')
    if not sha: sys.exit(2)
    print(sha+'\\t'+target)
elif args and args[0]=='push':
    with open(os.environ['NETWORK_LOG'],'a') as f: f.write(json.dumps(['git']+args)+'\\n')
else:
    os.execv(os.environ['REAL_GIT'], [os.environ['REAL_GIT']]+args)
"""
    gh_stub = """import os, sys, json
args=sys.argv[1:]
if args[:2]==['issue','view']:
    print(os.environ.get('ISSUE_STATE','OPEN') if '.state' in args else 'Governance test')
elif args[:2]==['pr','list']:
    print(os.environ.get('MOCK_PR',''))
elif args[:2]==['pr','create']:
    with open(os.environ['NETWORK_LOG'],'a') as f: f.write(json.dumps(['gh']+args)+'\\n')
    print('https://example.invalid/pull/1')
else:
    sys.exit(2)
"""
    for name, body in [("git",git_stub),("gh",gh_stub)]:
        dest=fake/name
        dest.write_text("#!"+sys.executable+"\n"+body)
        dest.chmod(0o755)
    env = dict(os.environ, PATH=str(fake)+os.pathsep+os.environ["PATH"], REAL_GIT=GIT, LIVE_BASE=base, LIVE_FEATURE=head, NETWORK_LOG=str(log))
    def script(name, *args):
        return ["bash", str(repo/"scripts"/name), *args]
    def actions():
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
    push=script("push_issue_branch.sh")
    pr=script("open_issue_pr.sh","79")
    check("push script uses fresh E2-Next and one same-name feature ref", push, repo, env)
    assert actions()[-1] == ["git","push","--no-follow-tags","--recurse-submodules=no","origin",f"refs/heads/{BRANCH}:refs/heads/{BRANCH}"]
    n=len(actions())
    check("push blocks stale E2-Next tracking", push, repo, dict(env,LIVE_BASE=divergent), ok=False)
    git("config","core.hooksPath",".invalid-hooks")
    check("push blocks missing required hook", push, repo, env, ok=False)
    git("config","core.hooksPath",".githooks")
    git("remote","set-url","--push","origin",URL+"-other")
    check("push blocks wrong push URL", push, repo, env, ok=False)
    git("remote","set-url","--push","origin",URL)
    git("switch","-q","E2-Next")
    check("push blocks integration branch", push, repo, env, ok=False)
    git("switch","-q",BRANCH)
    assert len(actions()) == n

    check("PR script creates a Draft targeting E2-Next", pr, repo, env)
    a=actions()[-1]
    assert a[:3]==["gh","pr","create"] and "--draft" in a and a[a.index("--base")+1]=="E2-Next" and a[a.index("--head")+1]==BRANCH
    n=len(actions())
    check("PR script returns existing open E2-Next PR", pr, repo, dict(env,MOCK_PR="1\thttps://example.invalid/1\tE2-Next\tOPEN"), contains="Existing PR")
    check("PR script blocks existing QuangThang PR", pr, repo, dict(env,MOCK_PR="1\thttps://example.invalid/1\tQuangThang\tOPEN"), ok=False)
    check("PR script blocks existing main PR", pr, repo, dict(env,MOCK_PR="1\thttps://example.invalid/1\tmain\tOPEN"), ok=False)
    check("PR script blocks merged prior PR", pr, repo, dict(env,MOCK_PR="1\thttps://example.invalid/1\tE2-Next\tMERGED"), ok=False)
    check("PR script blocks duplicate prior PRs", pr, repo, dict(env,MOCK_PR="1\turl\tE2-Next\tOPEN\n2\turl\tE2-Next\tOPEN"), ok=False)
    check("PR script blocks stale live base", pr, repo, dict(env,LIVE_BASE=divergent), ok=False)
    check("PR script blocks unpushed/mismatching HEAD", pr, repo, dict(env,LIVE_FEATURE=base), ok=False)
    check("PR script blocks closed Issue", pr, repo, dict(env,ISSUE_STATE="CLOSED"), ok=False)
    assert len(actions()) == n
print(f"PASS {passed} offline workflow cases; no network writes in test.")
