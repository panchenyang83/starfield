#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""starfield-runtime-doctor - 这台机器上的运行时有没有踩到已知漏洞。

为什么要有它：仓库能钉住的只有 requirements.txt 里的 Django/gunicorn/redis。
Python 本体、node、PHP、Tomcat、Go、Rust、Java、.NET 都来自发行版或第三方安装包，
"打完补丁没有"只有这台机器自己知道。deploy/runtime-baselines.tsv 记录 2026-10
这批上游修复线，本脚本逐项探测、比较，并给出公告编号与升级建议。

设计原则（与 starfield-nginx-doctor 一致）：脚本不假设自己能判断发行版是否
已经 backport，版本低于基线默认只 WARN，--strict 才判 FAIL，--patched 表示
已经人工确认过补丁、不再因版本提醒。只有"配置本身构成暴露面"的检查才直接
FAIL；本脚本做的都是版本探测，所以默认不会硬失败。

生产栈只有 Python/Django/gunicorn/redis/SQLite + nginx（基线表 role=used），
node 只用于 tests/*.test.mjs 与 CI（role=dev）；其余运行时 role=unused：装了
就显示版本并标 NOTE，不参与退出码——"这台机器上有没有别人装的 PHP/Tomcat"
是运维该知道的事实，但不是本项目的缺陷。没装一律 SKIP。

用法：
  sudo starfield-runtime-doctor            # 体检
  sudo starfield-runtime-doctor --strict   # 审计：低于基线即失败
  sudo starfield-runtime-doctor --json     # 给监控或 CI 消费
退出码：0 没问题；1 有警告；2 必须处理（仅 --strict 时出现）。
CHECK 表示"需要人工核对"（Java/.NET/Cargo 的发行版 backport 版本号与上游不同，
脚本判断不了），它只出现在输出里，不影响退出码。NOTE 表示该运行时 role=unused
（本项目不用），只报告机器上的版本，同样不影响退出码。
只读：不升级、不改配置、不重启任何东西。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Tuple

VERSION_RE = re.compile(r"(\d+(?:\.\d+)+)")

# 分支取前几段：python 3.13.17 -> 3.13；node 24.22.1 -> 24。其余运行时用 any。
BRANCH_WIDTH = {
    "python": 2,
    "django": 2,
    "php": 2,
    "tomcat": 2,
    "go": 2,
    "node": 1,
    "nginx": 2,
}

ORDER = (
    "python",
    "django",
    "pip",
    "node",
    "php",
    "tomcat",
    "java",
    "go",
    "rustup",
    "cargo",
    "dotnet",
    "litellm",
    "nginx",
)

STATUS_ORDER = ("pass", "warn", "fail", "check", "skip", "note")

# 基线表第 6 列：这个运行时在本项目里的角色。unused 的行只报告机器上的版本，
# 从不让"这台机器上恰好装着 PHP 8.1"变成项目的告警。
ROLES = ("used", "dev", "unused")
ROLE_TITLES = {
    "used": "本项目使用",
    "dev": "开发/CI 工具",
    "unused": "未使用（仅供参考，不参与退出码）",
}

# 这两个是项目自身的运行时：读不到版本说明检出或 venv 有问题，不能当作"没安装"。
REQUIRED = frozenset({"python"})


@dataclass(frozen=True)
class Baseline:
    product: str
    branch: str
    minimum: str
    cves: str
    note: str
    # used = 生产运行时；dev = 开发/CI 工具；unused = 本项目不用，只报告机器上装了什么
    role: str = "dev"


@dataclass
class Result:
    product: str
    branch: str
    version: Optional[str]
    minimum: str
    status: str
    cves: str
    note: str
    role: str = "dev"
    where: str = ""


# --- 基线表 ---------------------------------------------------------------

def baselines_path() -> Path:
    """脚本同目录（仓库检出）优先，其次安装位置。"""
    override = os.environ.get("STARFIELD_BASELINES")
    if override:
        return Path(override)
    here = Path(__file__).resolve().parent / "runtime-baselines.tsv"
    if here.is_file():
        return here
    return Path("/usr/local/share/starfield/runtime-baselines.tsv")


def load_baselines(path) -> Dict[Tuple[str, str], Baseline]:
    rows: Dict[Tuple[str, str], Baseline] = {}
    with Path(path).open(encoding="utf-8") as handle:
        for number, line in enumerate(handle, 1):
            line = line.rstrip("\n")
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            fields = line.split("\t")
            if len(fields) != 6:
                raise ValueError(
                    "%s:%d 需要 6 个制表符分隔的字段"
                    "（product/branch/minimum/cves/note/role），读到 %d 个"
                    % (path, number, len(fields))
                )
            fields = [field.strip() for field in fields]
            product, branch, minimum, cves, note, role = fields
            if role not in ROLES:
                raise ValueError(
                    "%s:%d 未知的 role %r（只能是 %s）"
                    % (path, number, role, "/".join(ROLES))
                )
            key = (product, branch)
            if key in rows:
                raise ValueError("%s:%d 重复的基线行 %s/%s" % (path, number, product, branch))
            rows[key] = Baseline(product, branch, minimum, cves, note, role)
    return rows


def branch_of(product: str, version: Optional[str]) -> str:
    if product not in BRANCH_WIDTH or not version:
        return "any"
    parts = [part for part in version.split(".") if part.isdigit()]
    width = BRANCH_WIDTH[product]
    return ".".join(parts[:width]) if len(parts) >= width else "any"


def version_ge(left: str, right: str) -> bool:
    def numbers(text: str) -> List[int]:
        return [int(part) for part in text.split(".") if part.isdigit()]

    a, b = numbers(left), numbers(right)
    width = max(len(a), len(b))
    a += [0] * (width - len(a))
    b += [0] * (width - len(b))
    return a >= b


def role_for(rows, product: str) -> str:
    """角色按产品定，不受分支影响：没装时 branch=any，查不到行也得说对角色。"""
    for (name, _branch), baseline in rows.items():
        if name == product:
            return baseline.role
    return "dev"


def baseline_for(rows, product: str, branch: str) -> Optional[Baseline]:
    return rows.get((product, branch)) or rows.get((product, "any"))


def judge(version: Optional[str], baseline: Optional[Baseline], mode: str) -> str:
    if version is None:
        return "SKIP"
    if baseline is None:
        return "WARN"
    if baseline.minimum == "manual":
        return "CHECK"
    if mode == "patched":
        return "PASS"
    if version_ge(version, baseline.minimum):
        return "PASS"
    return "FAIL" if mode == "strict" else "WARN"


# --- 探测 -----------------------------------------------------------------

def _run(command, timeout: float = 5.0) -> Optional[str]:
    try:
        completed = subprocess.run(
            command, capture_output=True, text=True, timeout=timeout
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return (completed.stdout or "") + (completed.stderr or "")


def _first_version(text: Optional[str]) -> Optional[str]:
    if not text:
        return None
    match = VERSION_RE.search(text)
    return match.group(1) if match else None


def _python_candidates() -> List[str]:
    """部署时 Django 跑在 venv 里；体检优先看这个解释器，其次当前解释器。"""
    candidates: List[str] = []
    for candidate in (
        os.environ.get("STARFIELD_PYTHON"),
        "/opt/starfield/venv/bin/python",
        "/opt/starfield/venv/bin/python3",
        shutil.which("python3"),
        shutil.which("python"),
        sys.executable,
    ):
        if candidate and candidate not in candidates and Path(candidate).exists():
            candidates.append(candidate)
    return candidates


def resolve_python():
    """返回 (解释器, 版本)。跑不起来的候选会被跳过：Windows 上 python3.exe
    常常只是应用商店的别名（退出码 9009、没有版本输出）。"""
    for candidate in _python_candidates():
        text = _run([candidate, "-c", "import sys;print('%d.%d.%d' % sys.version_info[:3])"])
        version = _first_version(text)
        if version:
            return candidate, version
    return sys.executable, None


def target_python() -> str:
    return resolve_python()[0]


def _binary(executable: str, arguments: List[str]) -> Tuple[Optional[str], str]:
    found = shutil.which(executable)
    if not found:
        return None, ""
    return _first_version(_run([found] + arguments)), found


def detect_python() -> Tuple[Optional[str], str]:
    exe, version = resolve_python()
    return version, exe


def detect_django() -> Tuple[Optional[str], str]:
    exe = target_python()
    text = _run([exe, "-c", "import django;print(django.get_version())"])
    return _first_version(text), exe


def detect_pip() -> Tuple[Optional[str], str]:
    exe = target_python()
    text = _run([exe, "-m", "pip", "--version"])
    return _first_version(text), exe


def detect_node() -> Tuple[Optional[str], str]:
    return _binary("node", ["--version"])


def detect_php() -> Tuple[Optional[str], str]:
    return _binary("php", ["-v"])


def detect_go() -> Tuple[Optional[str], str]:
    return _binary("go", ["version"])


def detect_rustup() -> Tuple[Optional[str], str]:
    return _binary("rustup", ["--version"])


def detect_cargo() -> Tuple[Optional[str], str]:
    return _binary("cargo", ["--version"])


def detect_java() -> Tuple[Optional[str], str]:
    return _binary("java", ["-version"])


def detect_dotnet() -> Tuple[Optional[str], str]:
    return _binary("dotnet", ["--version"])


def detect_litellm() -> Tuple[Optional[str], str]:
    exe = target_python()
    text = _run(
        [exe, "-c", "import importlib.metadata as m;print(m.version('litellm'))"]
    )
    return _first_version(text), exe


def detect_tomcat() -> Tuple[Optional[str], str]:
    candidates = []
    home = os.environ.get("CATALINA_HOME")
    if home:
        candidates.append(Path(home) / "bin" / "version.sh")
        candidates.append(Path(home) / "bin" / "catalina.sh")
    found = shutil.which("catalina.sh")
    if found:
        candidates.append(Path(found))
    for pattern in ("usr/share/tomcat*/bin/version.sh", "opt/tomcat/bin/version.sh"):
        candidates.extend(sorted(Path("/").glob(pattern)))
    for candidate in candidates:
        if not candidate.is_file():
            continue
        text = _run([str(candidate), "version"]) or _run([str(candidate)])
        if not text:
            continue
        match = re.search(r"Tomcat/(\d+(?:\.\d+)+)", text)
        if match:
            return match.group(1), str(candidate)
        match = re.search(r"Server number:\s*(\d+(?:\.\d+)+)", text)
        if match:
            return match.group(1), str(candidate)
    return None, ""


def detect_nginx() -> Tuple[Optional[str], str]:
    return _binary("nginx", ["-v"])


DETECTORS: Dict[str, Callable[[], Tuple[Optional[str], str]]] = {
    "python": detect_python,
    "django": detect_django,
    "pip": detect_pip,
    "node": detect_node,
    "php": detect_php,
    "tomcat": detect_tomcat,
    "java": detect_java,
    "go": detect_go,
    "rustup": detect_rustup,
    "cargo": detect_cargo,
    "dotnet": detect_dotnet,
    "litellm": detect_litellm,
    "nginx": detect_nginx,
}


# --- 汇总 -----------------------------------------------------------------

def inspect(rows, detections=None, mode: str = "report") -> List[Result]:
    """按探测结果逐项判定。detections 可替换，测试用它注入假版本。"""
    table = detections if detections is not None else DETECTORS
    results: List[Result] = []
    for product in table:
        detector = table[product]
        try:
            version, where = detector()
        except Exception as error:  # 探测失败不能把体检本身弄挂
            version, where = None, "探测出错：%s" % type(error).__name__
        branch = branch_of(product, version)
        baseline = baseline_for(rows, product, branch)
        status = judge(version, baseline, mode)
        if version is None:
            if product in REQUIRED:
                status = "WARN"
                note = "读不到 %s 版本（本项目必需）；确认部署目录与 venv 是否完整" % product
            else:
                note = "未安装或读不到版本"
        elif baseline is None:
            note = "基线表里没有 %s/%s，请更新 deploy/runtime-baselines.tsv" % (product, branch)
        else:
            note = baseline.note
        role = role_for(rows, product)
        if role == "unused" and version is not None:
            # 项目不用这个运行时：机器上装没装、装多旧都不该影响结论，
            # 但版本本身仍要显示出来，方便判断"这台机器上到底跑着什么"。
            status = "NOTE"
            note = "本项目未使用（仅报告机器上的版本，不参与退出码）"
        results.append(
            Result(
                product=product,
                branch=branch,
                version=version,
                minimum=baseline.minimum if baseline else "",
                status=status,
                cves=baseline.cves if baseline else "",
                note=note,
                role=role,
                where=where,
            )
        )
    return results


def delegate_nginx(results: List[Result]) -> None:
    """nginx 的配置暴露面检查已经在 starfield-nginx-doctor 里，直接复用。"""
    exe = shutil.which("starfield-nginx-doctor")
    if not exe:
        return
    try:
        completed = subprocess.run([exe], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return
    code = completed.returncode
    for result in results:
        if result.product != "nginx":
            continue
        if code == 0:
            result.status = "PASS"
            result.note = "starfield-nginx-doctor：没有发现问题"
        elif code == 2:
            result.status = "FAIL"
            result.note = "starfield-nginx-doctor 判定必须处理，见该脚本输出与 RUNBOOK"
        else:
            result.status = "WARN"
            result.note = "starfield-nginx-doctor 有需人工确认的项，见该脚本输出与 RUNBOOK"


def summarize(results: Iterable[Result]) -> Dict[str, int]:
    summary = {name: 0 for name in STATUS_ORDER}
    for result in results:
        summary[result.status.lower()] = summary.get(result.status.lower(), 0) + 1
    return summary


def exit_code(results: Iterable[Result]) -> int:
    """CHECK 是"人工核对"项（Java/.NET/Cargo 的发行版 backport 版本号不同），
    它不改变退出码：机器上装了 Java 不等于这台机器有问题。"""
    summary = summarize(results)
    if summary["fail"]:
        return 2
    if summary["warn"]:
        return 1
    return 0


def stamp() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def render(results: List[Result], mode: str, path, stream=sys.stdout) -> None:
    print("starfield runtime doctor — %s" % stamp(), file=stream)
    print("基线表: %s   模式: %s" % (path, mode), file=stream)
    print(
        "说明: 低于基线默认只 WARN（发行版可能已 backport）；"
        "--strict 判 FAIL，--patched 表示已确认补丁。",
        file=stream,
    )
    for role in ROLES:
        members = [result.product for result in results if result.role == role]
        if members:
            print("%s: %s" % (ROLE_TITLES[role], "、".join(members)), file=stream)
    print("", file=stream)
    for result in results:
        version = result.version or "-"
        if result.status in ("SKIP", "NOTE"):
            print(
                "%-9s %-11s %-5s %s"
                % (result.product, version, result.status, result.note),
                file=stream,
            )
        else:
            print(
                "%-9s %-11s %-5s 需要 >= %-11s %s"
                % (result.product, version, result.status, result.minimum or "-", result.note),
                file=stream,
            )
        # 没装的运行时不必列 CVE（unused 但装了的仍然列，那才是机器上的事实）。
        if result.cves and result.status != "SKIP":
            print("%-9s %-11s %-5s %s" % ("", "", "", result.cves), file=stream)
    summary = summarize(results)
    print("", file=stream)
    print(
        "SUMMARY: %d pass / %d warn / %d fail / %d check / %d note / %d skip"
        % (
            summary["pass"],
            summary["warn"],
            summary["fail"],
            summary["check"],
            summary["note"],
            summary["skip"],
        ),
        file=stream,
    )


def as_json(results: List[Result], mode: str, path) -> Dict[str, object]:
    return {
        "generated_at": stamp(),
        "baselines": str(path),
        "mode": mode,
        "rows": [asdict(result) for result in results],
        "summary": summarize(results),
        "exit": exit_code(results),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="starfield-runtime-doctor",
        description="检查本机运行时版本是否落在 2026-10 的上游修复线下。",
    )
    parser.add_argument("--strict", action="store_true", help="版本低于基线判为 FAIL（默认只 WARN）")
    parser.add_argument("--patched", action="store_true", help="已确认发行版 backport，不再因版本提醒")
    parser.add_argument("--json", action="store_true", help="输出 JSON，便于监控与 CI 消费")
    parser.add_argument("--baselines", help="基线表路径（默认脚本同目录，其次 /usr/local/share/starfield/）")
    arguments = parser.parse_args(argv)

    mode = "strict" if arguments.strict else ("patched" if arguments.patched else "report")
    path = Path(arguments.baselines) if arguments.baselines else baselines_path()
    try:
        rows = load_baselines(path)
    except (OSError, ValueError) as error:
        print("starfield runtime doctor: 读不到基线表 %s：%s" % (path, error), file=sys.stderr)
        return 2

    results = inspect(rows, mode=mode)
    delegate_nginx(results)
    if arguments.json:
        json.dump(as_json(results, mode, path), sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
    else:
        render(results, mode, path)
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
