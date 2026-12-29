"""配置：`~/.jardesk/config.json`，没有就按默认值生成。

所有可调项集中在这里，改行为不改代码。
"""
from __future__ import annotations

import json
import os
import pathlib

APP = pathlib.Path(os.environ.get("LOCALAPPDATA", pathlib.Path.home())) / "JarvisDesk"
HOME = pathlib.Path.home() / ".jardesk"

DEFAULTS: dict = {
    "name": "先生",
    "mic": "usb audio",          # 设备名片段；本机必须留 USB AUDIO，默认端点没有信号
    "mic_rate": 48000,           # 采集用设备原生 48k，再降到 16k（WASAPI 打不开 16k）
    "models": "",                # 空 = 用 %LOCALAPPDATA%\Jarvis\models（与 Jarvis 共用同一套离线模型）
    "kws_score": 1.5,
    "kws_threshold": 0.25,
    "vad_threshold": 0.5,
    "vad_min_silence": 0.45,
    "voice_threshold": 0.55,     # 声纹相似度门槛：低于这个数不认（注册过才生效）
    "auto_enroll": True,         # 没注册时自动攒声音样本，攒够 3 段说「认我」就启用
    "welcome_after_enroll": True,  # 第一次声纹认证录制完成后播一遍欢迎语音（播完自动删掉音频文件，只播一次）
    "welcome_audio": "",         # 自定义欢迎语音（16-bit wav）；空 = 项目自带 welcome\欢迎.wav
    "wake_required": False,      # False=免唤醒（说内容就执行）；True=必须先喊「贾维斯」
    "speaker_model": "",         # 空 = 用 %LOCALAPPDATA%\Jarvis\models\speaker-campplus-zh\
    "llm": {
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "model": "glm-4-flash",
        "key_env": "ZHIPU_API_KEY",
        "api_key": "",
    },
    "speak": True,
    "maze": {
        "enabled": True,           # 每次有效指令必过独立 maze-solver MCP 入口（关掉则完全回到原技能+大脑车道）
        "domain": "jianguo",       # 认知地图领域命名空间
        "use_iter": True,          # 学科树公式迭代系统：Beta 后验/F270 升降级/F266 RRF 多路线池/F186 死路预载与成功赦免/槽位泛化
        "explore_policy": "evpi",  # F228 EVPI 信息价值探索门控（fixed 则退回原固定预算惰性探索）
        "max_depth": 4,            # 最大岔路层数
        "branch_k": 3,             # 每层候选分支上限
        "max_llm_calls": 4,        # 单场搜索规划 LLM 调用次数硬顶
        "max_seconds": 90,         # 单场搜索墙钟时间硬顶（秒）
        "use_llm": True,           # 迷宫内静态候选失败后才允许 LLM 出岔路
        "pipeline_fallback": True, # 迷宫未通时仅普通多步失败才兜底七帽流水线（权限/不可逆绝不兜底）
    },
    "aec": True,                 # 回声消除：播报时把自己的声音从麦克风里减掉（WebRTC APM）
    "aec_delay_ms": 40,          # 扬声器到麦克风的往返估计，实测 40 够用
    "tts_sid": 65,               # 音色槽位（实测基频）：65=154Hz（贴近介绍旁白 155Hz）；62/63=105Hz 低沉男声、58=118Hz
    "tts_speed": 1.0,
    "log_dir": "",
}


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in (over or {}).items():
        out[k] = _merge(base[k], v) if isinstance(base.get(k), dict) and isinstance(v, dict) else v
    return out


def load() -> dict:
    HOME.mkdir(parents=True, exist_ok=True)
    path = HOME / "config.json"
    if path.exists():
        try:
            over = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            over = {}
        cfg = _merge(DEFAULTS, over)
    else:
        cfg = dict(DEFAULTS)
        path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    if not cfg.get("models"):
        cfg["models"] = str(pathlib.Path(os.environ.get("LOCALAPPDATA", "")) / "Jarvis" / "models")
    if not cfg.get("log_dir"):
        cfg["log_dir"] = str(APP / "logs")
    pathlib.Path(cfg["log_dir"]).mkdir(parents=True, exist_ok=True)
    return cfg


def plan(kind: str = "schedule") -> pathlib.Path:
    """本地数据的落盘目录：日程 / 记忆 / 作品。"""
    d = HOME / {"schedule": "schedule", "memory": "memory", "work": "work"}.get(kind, kind)
    d.mkdir(parents=True, exist_ok=True)
    return d
