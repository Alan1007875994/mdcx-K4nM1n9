"""交付前自我检查（入库版）：从 GitHub 读仓库状态，抓引用了不存在分支/旧版本这类遗漏。

用法：
  python scripts/selfcheck.py [repo] [--strict]
  --strict : 集成分支落后 master 也算失败（出包门禁用）；默认只告警（日常巡检用）
检查项：
  1. 所有 workflow 里 default 的分支名远端存在
  2. 所有 workflow 里 default 的版本号 == 仓库版本
  3. 每个 open PR 的 head 分支存在（跨仓库 PR 跳过）
  4. 集成分支存在且 behind master = 0
  5. fork 标记齐全
"""

import base64
import json
import re
import subprocess
import sys

STRICT = "--strict" in sys.argv
args = [a for a in sys.argv[1:] if not a.startswith("--")]
REPO = args[0] if args else "Alan1007875994/mdcx-K4nM1n9"
errs, warns = [], []


def api(path):
    r = subprocess.run(["gh", "api", f"repos/{REPO}/{path}"], capture_output=True)
    if r.returncode != 0:
        return None
    return json.loads(r.stdout) if r.stdout.strip() else None


consts = api("contents/mdcx/consts.py?ref=master")
if not consts:
    print("❌ 无法读取仓库版本")
    raise SystemExit(1)
repo_ver = re.search(r'LOCAL_VERSION\s*=\s*"([^"]+)"', base64.b64decode(consts["content"]).decode()).group(1)
print(f"仓库版本: {repo_ver}")

tree = api("git/trees/master?recursive=1")
wfs = [
    x["path"]
    for x in tree["tree"]
    if x["path"].startswith(".github/workflows/") and x["path"].endswith((".yml", ".yaml"))
]
n_refs = 0
for wf in wfs:
    f = api(f"contents/{wf}?ref=master")
    if not f:
        errs.append(f"workflow 读取失败: {wf}")
        continue
    txt = base64.b64decode(f["content"]).decode("utf-8", "replace")
    for m in re.finditer(r"default:\s*['\"]?([^'\"\n]+)", txt):
        val = m.group(1).strip().strip("'\"")
        n_refs += 1
        if re.match(r"v\d+\.\d+\.\d+", val):
            if val != repo_ver:
                errs.append(f"{wf}: default 版本 {val} != 仓库版本 {repo_ver}")
        elif "/" in val or val.startswith(("port/", "test/", "fix/", "hotfix/", "release/")):
            if api(f"branches/{val}") is None:
                errs.append(f"{wf}: default 分支 '{val}' 不存在（已删？）")

# 1b) workflow 里 pull_request.branches / push.branches 引用的分支必须存在
for wf in wfs:
    f = api(f"contents/{wf}?ref=master")
    txt = base64.b64decode(f["content"]).decode("utf-8", "replace")
    in_branches = False
    for line in txt.splitlines():
        if re.match(r"\s*(pull_request|push):", line):
            in_branches = True
            continue
        if in_branches and re.match(r"\s*branches:", line):
            continue
        if in_branches and re.match(r"\s*-\s+\S", line):
            br = re.sub(r"^\s*-\s*", "", line).strip()
            if br and br not in ("*",) and api(f"branches/{br}") is None:
                errs.append(f"{wf}: 触发分支 '{br}' 不存在")
            continue
        if line.strip() and not line.startswith(" ") and not line.startswith("#"):
            in_branches = False

prs = api("pulls?state=open&per_page=100") or []
n_cross = 0
for pr in prs:
    if pr["head"]["repo"]["full_name"] != REPO:
        n_cross += 1
        continue
    if api(f"branches/{pr['head']['ref']}") is None:
        errs.append(f"PR#{pr['number']} head 分支 '{pr['head']['ref']}' 不存在")

integ = api("branches/test/integration-all")
if integ is None:
    (errs if STRICT else warns).append("test/integration-all 集成分支不存在")
else:
    cmp = api("compare/master...test/integration-all")
    behind = cmp.get("behind_by", 0)
    if behind > 0:
        msg = f"集成分支落后 master {behind} 个提交，需先 merge master"
        (errs if STRICT else warns).append(msg)

models = api("contents/mdcx/config/models.py?ref=master")
mtxt = base64.b64decode(models["content"]).decode("utf-8", "replace")
for kw in ["local_model_port", "local_model_autostart"]:
    if kw not in mtxt:
        errs.append(f"fork 标记缺失: {kw}")
consts_txt = base64.b64decode(consts["content"]).decode("utf-8", "replace")
if "Alan1007875994/mdcx-K4nM1n9" not in consts_txt:
    errs.append("GITHUB_REPO 未指向 fork")
if "GITHUB_RESOURCES" in consts_txt or "Marcus515J" in consts_txt:
    errs.append("consts.py 仍引用上游资源仓库")

readme = api("contents/README.md?ref=master")
if readme and readme.get("content"):
    readme_txt = base64.b64decode(readme["content"]).decode("utf-8", "replace")
    if "mdcx-resources" in readme_txt or "Marcus515J/mdcx/releases" in readme_txt:
        errs.append("README 仍指向上游资源仓库或上游下载入口")

print(
    f"检查 workflow {len(wfs)} 个、default 引用 {n_refs} 处、open PR {len(prs)} 个（跨仓 {n_cross}）、集成分支 behind={cmp.get('behind_by', '?') if integ else 'N/A'}"
)
for w in warns:
    print("  ⚠️", w)
if errs:
    print("❌ 发现问题:")
    for e in errs:
        print("  -", e)
    raise SystemExit(1)
print("✅ 全部通过")
