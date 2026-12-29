"""单实例锁：同一台机器上只允许一个贾建国在听麦克风。

为什么必须有（2026-12-29 踩到的真事）：关窗口只关了窗口，进程还活着，
再启动一次就有两个实例同时抢 USB AUDIO、同时回复——用户会听到两个声音，
日志里还分不清哪句是哪个实例说的。

做法：独占一个小文件（Windows 用 `msvcrt.locking` 的 LK_NBLCK）。
这个锁是**进程级**的，进程一退出操作系统就自动释放，不存在「上次没清干净」的问题。
"""
from __future__ import annotations

import os
from pathlib import Path

from jd import config


class Single:
    def __init__(self, name: str = "jianguo") -> None:
        self.path = config.HOME / f"{name}.lock"
        self.fh = None
        self.ok = False
        self.owner_pid = 0

    def acquire(self) -> tuple[bool, str]:
        """拿到锁返回 (True, 说明)；已有实例在跑返回 (False, 对方 pid 信息)。"""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.fh = self.path.open("a+", encoding="utf-8")
        except Exception as exc:  # noqa: BLE001
            return True, f"锁文件打不开（{exc}），按无锁继续"
        try:
            if os.name == "nt":
                import msvcrt

                self.fh.seek(0)
                msvcrt.locking(self.fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self.fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except Exception:
            try:
                self.fh.seek(0)
                self.owner_pid = int((self.fh.read() or "0").strip() or 0)
            except Exception:
                self.owner_pid = 0
            self.fh.close()
            self.fh = None
            return False, f"已经有一个贾建国在跑了（pid {self.owner_pid or '未知'}）"
        try:
            self.fh.seek(0)
            self.fh.truncate()
            self.fh.write(str(os.getpid()))
            self.fh.flush()
        except Exception:
            pass
        self.ok = True
        return True, f"拿到实例锁（pid {os.getpid()}）"

    def release(self) -> None:
        try:
            if self.fh is not None:
                if os.name == "nt":
                    import msvcrt

                    self.fh.seek(0)
                    msvcrt.locking(self.fh.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(self.fh.fileno(), fcntl.LOCK_UN)
                self.fh.close()
        except Exception:
            pass
        finally:
            self.fh = None
            self.ok = False
