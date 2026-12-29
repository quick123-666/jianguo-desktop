"""贾建国内置的极简 MCP stdio 客户端（纯标准库）：连接独立 maze-solver MCP Server。

- 子进程用 venv 内的 python.exe（非 pythonw.exe）+ CREATE_NO_WINDOW 静默启动；
- 独立后台读线程按 JSON-RPC id 配对响应，带硬超时；进程崩溃/超时后下次调用自动重建连接；
- 每次握手走标准 initialize + notifications/initialized，工具调用走 tools/call。
"""
from __future__ import annotations

import json
import os
import pathlib
import queue
import subprocess
import sys
import threading
import time

CREATE_NO_WINDOW = 0x08000000


class McpClientError(RuntimeError):
    pass


def default_server_root() -> str:
    env = os.environ.get("MAZE_SOLVER_ROOT")
    if env:
        return env
    # 仓库布局：<projects>/jianguo-desktop/jd/mcp_client.py -> 兄弟目录 <projects>/maze-solver
    sib = pathlib.Path(__file__).resolve().parents[2] / "maze-solver"
    if (sib / "maze_solver" / "mcp_server.py").exists():
        return str(sib)
    fallback = pathlib.Path(os.environ.get("LOCALAPPDATA", "")) / "Doubao" / "User Data" / "Default" / ".doubao" / \
        "agent_mode" / "workspace" / "projects" / "maze-solver"
    return str(fallback if fallback.exists() else sib)


class McpClient:
    def __init__(self, root: str | None = None, home: str | None = None,
                 python_exe: str | None = None, startup_timeout: float = 10.0):
        self.root = pathlib.Path(root or default_server_root())
        self.home = str(home or (pathlib.Path.home() / ".jardesk" / "maze"))
        sibling = pathlib.Path(sys.executable).with_name("python.exe")
        self.python_exe = str(python_exe or (sibling if sibling.exists() else pathlib.Path(sys.executable)))
        self.startup_timeout = float(startup_timeout)
        self._proc: subprocess.Popen | None = None
        self._q: queue.Queue | None = None
        self._next_id = 1
        self._rlock = threading.Lock()
        self._wlock = threading.Lock()

    @property
    def alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def _kill(self) -> None:
        p, self._proc = self._proc, None
        if p is None:
            return
        try:
            p.kill()
        except Exception:
            pass
        try:
            p.wait(timeout=3)
        except Exception:
            pass

    def close(self) -> None:
        with self._rlock:
            self._kill()

    def _reader_loop(self, stream, q: queue.Queue) -> None:
        try:
            for line in stream:
                s = (line or "").strip()
                if not s:
                    continue
                try:
                    q.put(json.loads(s))
                except Exception:
                    continue
        except Exception:
            pass
        finally:
            try:
                q.put(None)
            except Exception:
                pass

    def _write_msg(self, obj: dict) -> None:
        p = self._proc
        if p is None or p.stdin is None or p.poll() is not None:
            raise McpClientError("MCP 子进程不在运行")
        line = json.dumps(obj, ensure_ascii=False) + "\n"
        with self._wlock:
            try:
                p.stdin.write(line)
                p.stdin.flush()
            except Exception as exc:
                raise McpClientError(f"MCP stdin 写入失败：{type(exc).__name__}") from exc

    def _exchange(self, method: str, params: dict, timeout: float) -> dict:
        with self._wlock:
            rid = self._next_id
            self._next_id += 1
        self._write_msg({"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}})
        deadline = time.time() + max(0.1, float(timeout))
        q = self._q
        if q is None:
            raise McpClientError("读队列未就绪")
        while True:
            rem = deadline - time.time()
            if rem <= 0:
                raise McpClientError(f"MCP 调用超时：{method}")
            try:
                msg = q.get(timeout=rem)
            except queue.Empty as exc:
                raise McpClientError(f"MCP 调用超时：{method}") from exc
            if msg is None:
                raise McpClientError(f"MCP 子进程退出（{method}）")
            if isinstance(msg, dict) and msg.get("id") == rid:
                if "error" in msg:
                    raise McpClientError(f"MCP 协议错误：{msg.get('error')}")
                return msg.get("result") if isinstance(msg.get("result"), dict) else {}

    def _ensure(self) -> None:
        if self.alive:
            return
        self._kill()
        if not (self.root / "maze_solver" / "mcp_server.py").exists():
            # 允许指定 root 测试坏目录时交给子进程自身报错，这里只在目录不存在时提前报错
            if not self.root.exists():
                raise McpClientError(f"迷宫引擎目录不存在：{self.root}")
        pathlib.Path(self.home).mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        pp = str(self.root)
        env["PYTHONPATH"] = pp + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        env["MAZE_HOME"] = str(self.home)
        env["PYTHONUTF8"] = "1"
        try:
            proc = subprocess.Popen(
                [self.python_exe, "-X", "utf8", "-m", "maze_solver"],
                cwd=str(self.root), env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, text=True, encoding="utf-8", bufsize=1,
                creationflags=CREATE_NO_WINDOW,
            )
        except Exception as exc:
            raise McpClientError(f"MCP 子进程启动失败：{exc}") from exc
        self._proc = proc
        q: queue.Queue = queue.Queue()
        self._q = q
        t = threading.Thread(target=self._reader_loop, args=(proc.stdout, q), daemon=True)
        t.start()
        try:
            self._exchange("initialize", {
                "protocolVersion": "2024-11-05", "capabilities": {},
                "clientInfo": {"name": "jianguo", "version": "1.0"},
            }, timeout=self.startup_timeout)
            self._write_msg({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})
        except Exception:
            self._kill()
            raise

    def request(self, method: str, params: dict | None = None, timeout: float = 60.0) -> dict:
        with self._rlock:
            last_err = None
            for _ in range(2):
                try:
                    self._ensure()
                    return self._exchange(method, params or {}, timeout=timeout)
                except McpClientError as exc:
                    last_err = exc
                    self._kill()
            raise last_err or McpClientError(f"MCP 请求失败：{method}")

    def call_tool(self, name: str, arguments: dict | None = None, timeout: float = 120.0) -> dict:
        r = self.request("tools/call", {"name": name, "arguments": arguments or {}}, timeout=timeout)
        content = r.get("content") or []
        for c in content:
            if isinstance(c, dict) and c.get("type") == "text":
                try:
                    obj = json.loads(c.get("text") or "{}")
                    if isinstance(obj, dict):
                        return obj
                except Exception:
                    return {"ok": False, "error": (c.get("text") or "MCP 返回非 JSON")[:400]}
        return {"ok": False, "error": "MCP 工具返回为空"}