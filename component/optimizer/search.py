"""限时构造与修复，以及原生位板分支定界入口。

< Last Update @ 2026-12-03 19:50:00 >

CHANGELOG
    - 2026-12-02 按最小扩格数搜索全装解。
    - 2026-11-29 支持填格优先启发式和分支定界的可复核结果。
"""

from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile
from threading import Event, Timer
import os
import platform
import subprocess
import sys
import time

from .scoring import SCORE_SCALE, Scoring, evaluate

PACK_ITEM_RESONANCE_WEIGHT = 6
PACKING_MODE = 4


@dataclass(frozen=True)
class SearchResult:
    """保存摆放索引、终止原因和已知上界。"""

    choices: tuple
    status: str
    trials: int = 0
    nodes: int = 0
    upper_score: int | None = None


def native_binary():
    """按源码内容缓存 C++ 位板求解器，并原子发布编译结果。

    < Last Update @ 2026-11-29 17:49:00 >

    CHANGELOG
        - 2026-11-29 在首次调用优化时使用本地 C++20 编译器。
    """
    source = Path(__file__).with_name("bitboard.cpp")
    identity = sha256(source.read_bytes()).hexdigest()[:16]
    cache = source.parents[1] / ".local" / "optimizer" / f"{sys.platform}-{platform.machine().lower()}"
    suffix = ".exe" if os.name == "nt" else ""
    binary = cache / f"bitboard-{identity}{suffix}"
    if binary.is_file():
        return binary
    cache.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=cache) as temporary:
        target = Path(temporary) / f"bitboard{suffix}"
        compiler = os.environ.get("CXX") or ("cl.exe" if os.name == "nt" else "g++")
        if Path(compiler).stem.lower() in {"cl", "clang-cl"}:
            command = [compiler, "/nologo", "/O2", "/std:c++20", "/EHsc", "/utf-8", "/MT",
                       f"/Fo{target.with_suffix('.obj')}", f"/Fe{target}", str(source)]
        else:
            command = [compiler, "-O3", "-std=c++20", str(source), "-o", str(target)]
        try:
            subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, errors="replace", check=True)
        except FileNotFoundError as error:
            raise ValueError(f"优化需要 C++20 编译器，找不到 {compiler}") from error
        except subprocess.CalledProcessError as error:
            raise ValueError(f"位板求解器编译失败\n{error.stdout.strip()}") from error
        try:
            target.replace(binary)
        except PermissionError:
            # Windows 不允许替换另一请求刚发布且已在运行的 EXE。
            if not binary.is_file():
                raise
    return binary


def run_native(scene, scoring, seconds, seed, mode, on_progress):
    """执行原生搜索；实时复核布局，达到外部时限时返回最近的可行解。

    < Last Update @ 2026-12-02 13:16:00 >

    CHANGELOG
        - 2026-12-02 传入可扩格掩码及总预算。
        - 2026-11-30 校验原生搜索的合法布局、进度和结束状态。
    """
    exact = mode >= 2
    fill_first = mode in (0, 3, PACKING_MODE)
    terminal_status = "time_limit" if exact else "heuristic"
    baseline = SearchResult(tuple(item.original for item in scene.items), terminal_status)
    baseline_score = evaluate(scene, scoring, baseline.choices)
    if not scene.items:
        return SearchResult((), "optimal", upper_score=0) if exact else baseline

    milliseconds = max(1, int(seconds * 1000))
    lines = [f"{mode} {len(scene.items)} {scene.available} {milliseconds} {seed & 0xffffffff} "
             f"{scene.expandable} {scene.expansion_budget}"]
    groups = {}
    shapes = {}
    for index, item in enumerate(scene.items):
        key = (item.equipment_id, item.awakening)
        group = groups.setdefault(key, len(groups))
        shape_group = shapes.setdefault(item.shape, len(shapes))
        item_line = (f"{len(item.shape)} {scoring.base[index]} {group} {shape_group} "
                     f"{item.original} {len(item.placements)}")
        lines.append(f"{item_line} {item.grade}" if mode == PACKING_MODE else item_line)
        lines.extend(f"{pos.mask} {pos.neighbors}" for pos in item.placements)
    lines.extend(" ".join(map(str, row)) for table in (scoring.adjacent, scoring.bag) for row in table)

    binary = native_binary()
    latest = baseline
    timed_out = Event()
    result = None
    with TemporaryFile() as native_input:
        native_input.write(("\n".join(lines) + "\n").encode())
        native_input.seek(0)
        with subprocess.Popen([str(binary)], stdin=native_input, stdout=subprocess.PIPE, text=True) as process:
            def stop():
                timed_out.set()
                process.kill()

            watchdog = Timer(seconds + 2.0, stop)
            watchdog.start()
            try:
                for line in process.stdout:
                    kind, *fields = line.split()
                    if kind == "progress":
                        nodes, trials, *choices = map(int, fields)
                        latest = SearchResult(tuple(choices), terminal_status, trials, nodes)
                        evaluate(scene, scoring, latest.choices)
                        if on_progress is not None:
                            on_progress(latest)
                    elif kind == "result":
                        status, nodes, trials, upper, *choices = map(int, fields)
                        if status not in ((0, 1) if exact else (2,)):
                            raise ValueError("位板求解器返回未知状态")
                        result = SearchResult(tuple(choices), "optimal" if status == 1 else terminal_status,
                                              trials, nodes, upper if exact else None)
                    else:
                        raise ValueError("位板求解器返回未知记录")
                exit_code = process.wait()
            finally:
                watchdog.cancel()
                if process.poll() is None:
                    process.kill()

    if result is None and timed_out.is_set():
        result = latest
    elif exit_code or result is None:
        raise ValueError(f"位板求解器运行失败（退出码 {exit_code}）")
    score = evaluate(scene, scoring, result.choices)
    ordered_score = (score[1], score[0]) if fill_first else score
    ordered_baseline = (baseline_score[1], baseline_score[0]) if fill_first else baseline_score
    if mode == PACKING_MODE:
        def grade_order(choices):
            counts = [0] * 6
            for item, choice in zip(scene.items, choices):
                if choice >= 0:
                    counts[item.grade] += 1
            return tuple(counts[5:1:-1])

        ordered_score = grade_order(result.choices) + ordered_score
        ordered_baseline = grade_order(baseline.choices) + ordered_baseline
    if ordered_score < ordered_baseline or (result.upper_score is not None and (
        result.upper_score < score[0] or (result.status == "optimal" and result.upper_score != score[0])
    )):
        raise ValueError("位板求解器返回的评分或上界无效")
    return result


def heuristic(scene, scoring, seconds, seed, fill_first=True, *, on_progress=None):
    """从原布局开始，用 C++ 构造并修复布局。

    < Last Update @ 2026-11-30 16:34:55 >

    CHANGELOG
        - 2026-11-30 用原生代码构造、修复和搜索高占格方案。
    """
    return run_native(scene, scoring, seconds, seed, 0 if fill_first else 1, on_progress)


def deep(scene, scoring, seconds, seed, *, fill_first=False, packing=False, on_progress=None):
    """从原生启发式解开始，执行 C++ 分支定界。

    < Last Update @ 2026-11-30 16:34:55 >

    CHANGELOG
        - 2026-11-30 由同一原生进程完成热启动和分支定界。
    """
    mode = PACKING_MODE if packing else 3 if fill_first else 2
    return run_native(scene, scoring, seconds, seed, mode, on_progress)


def pack(scene, seconds, seed, *, scoring=None, on_progress=None):
    """先找全装和最少扩格，放不全时先留较高品级，再比较占格及加权共鸣。

    < Last Update @ 2026-12-03 19:50:00 >

    CHANGELOG
        - 2026-12-03 优先填格，用实际共鸣和每件加权比较同占格的方案。
        - 2026-12-02 复用位板分支定界证明可行性，并保留零扩格部分解。
    """
    started = time.monotonic()
    count = len(scene.items)
    original = tuple(item.original for item in scene.items)
    if not count:
        return SearchResult(original, "packing_complete")
    if scoring is None:
        zero = ((0,) * count,) * count
        scoring = Scoring((0,) * count, zero, zero)
    bonus = PACK_ITEM_RESONANCE_WEIGHT * SCORE_SCALE
    scoring = replace(scoring, base=tuple(value + bonus for value in scoring.base))
    minimum_by_area = max(0, sum(len(item.shape) for item in scene.items) - scene.available.bit_count())
    budgets = (0, *range(max(1, minimum_by_area), scene.expansion_budget + 1))
    fallback = SearchResult(original, "packing_search")
    nodes = trials = 0
    for budget in budgets:
        remaining = seconds - (time.monotonic() - started)
        if remaining <= 0:
            status = "packing_complete" if all(choice >= 0 for choice in fallback.choices) else "packing_time_limit"
            return replace(fallback, status=status, nodes=nodes, trials=trials)
        area_insufficient = budget < minimum_by_area
        if area_insufficient and len(budgets) > 1:
            # 容量已经证明这一级放不全，给原棋盘的部分解留少量时间。
            remaining = min(remaining, 0.2, seconds / 5)

        def publish(result):
            choices = result.choices if budget == 0 or all(choice >= 0 for choice in result.choices) else fallback.choices
            on_progress(SearchResult(choices, "packing_search", trials + result.trials, nodes + result.nodes))

        attempt = deep(replace(scene, expansion_budget=budget), scoring, remaining, seed, packing=True,
                       on_progress=publish if on_progress is not None else None)
        nodes += attempt.nodes
        trials += attempt.trials
        if all(choice >= 0 for choice in attempt.choices):
            return SearchResult(attempt.choices, "packing_complete", trials, nodes)
        if budget == 0:
            fallback = attempt
        if not area_insufficient and attempt.status != "optimal":
            return SearchResult(fallback.choices, "packing_time_limit", trials, nodes)

    return SearchResult(fallback.choices, "packing_infeasible", trials, nodes)
