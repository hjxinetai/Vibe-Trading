"""TraceWriter：崩溃安全的 JSONL 追踪写入器。

每行一条 JSON 记录；追加写入 + 即时刷新确保崩溃时不丢失数据。
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict, List


class TraceWriter:
    """JSONL 追踪写入器，每行一条记录，崩溃安全。

    属性：
        path：trace.jsonl 文件的路径。
    """

    def __init__(self, run_dir: Path) -> None:
        """初始化 TraceWriter。

        参数：
            run_dir：运行目录；trace.jsonl 将写入此目录。
        """
        self.path = run_dir / "trace.jsonl"
        self._file = open(self.path, "a", encoding="utf-8")

    def write(self, entry: Dict[str, Any]) -> None:
        """写入一条追踪记录。

        参数：
            entry：追踪条目；ts 字段会自动添加。
        """
        if "ts" not in entry:
            entry["ts"] = time.time()
        self._file.write(json.dumps(entry, ensure_ascii=False) + "\n")
        self._file.flush()

    def close(self) -> None:
        """关闭文件句柄。"""
        self._file.close()

    @staticmethod
    def read(run_dir: Path) -> List[Dict[str, Any]]:
        """读取 trace.jsonl 并返回记录。

        参数：
            run_dir：运行目录。

        返回：
            追踪记录列表。
        """
        path = run_dir / "trace.jsonl"
        if not path.exists():
            return []
        entries: List[Dict[str, Any]] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                try:
                    entries.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
        return entries
