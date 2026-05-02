"""Git历史分析器 - 分析代码变更历史、热点文件、作者贡献."""

from __future__ import annotations

import asyncio
import logging
import subprocess
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class FileBlame:
    """文件注释信息."""
    path: str
    lines_by_author: dict[str, int] = field(default_factory=dict)
    total_lines: int = 0
    last_modified: str = ""
    last_author: str = ""
    churn_score: float = 0.0  # 变更频率得分


@dataclass
class CommitInfo:
    """提交信息."""
    hash: str
    author: str
    date: str
    message: str
    files_changed: int = 0
    insertions: int = 0
    deletions: int = 0


class GitHistoryAnalyzer:
    """Git历史分析器 - 识别高变更频率的热点文件."""

    def __init__(self, repo_path: str = ".") -> None:
        self.repo_path = Path(repo_path)

    async def _run_git(self, *args: str) -> str:
        """执行git命令."""
        try:
            proc = await asyncio.create_subprocess_exec(
                "git", *args,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=str(self.repo_path),
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=30)
            return stdout.decode("utf-8", errors="replace").strip()
        except (asyncio.TimeoutError, FileNotFoundError):
            return ""

    async def analyze_hotspots(self, days: int = 90) -> list[dict[str, Any]]:
        """分析代码热点（高变更频率的文件）."""
        raw = await self._run_git(
            "log", f"--since={days} days ago", "--pretty=format:", "--name-only",
        )
        if not raw:
            return []

        # 统计每个文件的变更次数
        change_counts: dict[str, int] = {}
        for line in raw.split("\n"):
            line = line.strip()
            if line:
                change_counts[line] = change_counts.get(line, 0) + 1

        # 排序找出热点
        sorted_files = sorted(change_counts.items(), key=lambda x: x[1], reverse=True)
        return [
            {"file": f, "changes": c, "risk": "high" if c > 20 else "medium" if c > 10 else "low"}
            for f, c in sorted_files[:20]
        ]

    async def get_file_authors(self, file_path: str) -> dict[str, int]:
        """获取文件的作者贡献统计."""
        raw = await self._run_git("log", "--pretty=format:%an", "--", file_path)
        if not raw:
            return {}

        authors: dict[str, int] = {}
        for line in raw.split("\n"):
            line = line.strip()
            if line:
                authors[line] = authors.get(line, 0) + 1
        return authors

    async def get_recent_commits(self, limit: int = 20) -> list[dict[str, Any]]:
        """获取最近的提交记录."""
        raw = await self._run_git(
            "log", f"-{limit}", "--pretty=format:%H|%an|%ai|%s", "--numstat",
        )
        if not raw:
            return []

        commits: list[dict[str, Any]] = []
        current: dict[str, Any] = {}

        for line in raw.split("\n"):
            if "|" in line and len(line.split("|")) == 4:
                if current:
                    commits.append(current)
                parts = line.split("|")
                current = {
                    "hash": parts[0][:8],
                    "author": parts[1],
                    "date": parts[2],
                    "message": parts[3],
                    "files_changed": 0,
                    "insertions": 0,
                    "deletions": 0,
                }
            elif line.strip() and current:
                parts = line.split("\t")
                if len(parts) >= 2:
                    current["files_changed"] = current.get("files_changed", 0) + 1
                    try:
                        current["insertions"] = current.get("insertions", 0) + int(parts[0])
                        current["deletions"] = current.get("deletions", 0) + int(parts[1])
                    except ValueError:
                        pass

        if current:
            commits.append(current)
        return commits

    async def compute_churn_score(self, file_path: str) -> float:
        """计算文件的churn分数（变更频率 * 影响范围）."""
        raw = await self._run_git(
            "log", "--pretty=format:%H", "--numstat", "--", file_path,
        )
        if not raw:
            return 0.0

        total_changes = 0
        for line in raw.split("\n"):
            if "\t" in line:
                parts = line.split("\t")
                try:
                    total_changes += abs(int(parts[0])) + abs(int(parts[1]))
                except ValueError:
                    pass

        return min(total_changes / 100.0, 10.0)  # 归一化到0-10

    async def get_refactoring_candidates(self) -> list[dict[str, Any]]:
        """综合Git历史识别重构候选文件（热点 + 大文件 = 高风险）."""
        hotspots = await self.analyze_hotspots(days=180)
        candidates = []

        for hotspot in hotspots:
            file_path = self.repo_path / hotspot["file"]
            if not file_path.exists():
                continue

            churn = await self.compute_churn_score(hotspot["file"])
            authors = await self.get_file_authors(hotspot["file"])

            risk_score = (hotspot["changes"] * 0.3 + churn * 0.4 + len(authors) * 0.3)

            candidates.append({
                "file": hotspot["file"],
                "changes": hotspot["changes"],
                "churn_score": round(churn, 2),
                "author_count": len(authors),
                "risk_score": round(risk_score, 2),
                "primary_authors": list(authors.keys())[:3],
            })

        candidates.sort(key=lambda x: x["risk_score"], reverse=True)
        return candidates[:15]
