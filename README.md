# 贾建国

贾维斯形态的本地语音助手：**一条屏底状态条，别的一概不占屏**。

- 听声、切句、识别、声纹、合成全部离线跑在本机（sherpa-onnx / silero / matcha-tts）。
- 理解与决策交给大模型（智谱 glm-4-flash，OpenAI 兼容 function calling）。
- 真实操作桌面交给本机已装好的 Freefall（子进程派单，零额外 token 的 instant 车道）。
- 不含全息、3D、手势、皮肤动画等任何视觉演示。原「地球此刻」窗口已于 2026-12-29 撤除，代码留档在 `archive/`。

## 怎么启动

双击 **`启动贾建国.bat`**（后台常驻，无黑框），屏底会出现一条 776×101 的状态条：

```
贾建国  ● 待命   直接说要干什么，我在听                 暂停  📌
```

- 免唤醒：直接说要干什么就执行；只喊一句「贾建国」则停在「在听」，等你说下一句。
- 点「📌」→ 点亮后这条永远压在最前；再点熄灭，选择跨重启保留。
- 点「暂停」→ 停止聆听（变「继续」，再点恢复）；点标题栏 ❌ 直接退出进程。
- 命令行等价写法：`pythonw.exe -m jd.main`（工作目录为本项目根）。
- **双击 = 重启**：脚本会先把上一次的实例清干净再起（不清就成了两个实例：两个嗓子、抢同一个麦克风）。想「只起不清」就用上面那条命令行写法——程序自带单实例锁，已有实例在跑时会直接退出并说明原因。

## 从零装（新机器 / 别人拿到仓库）

仓库只放代码、文档和音色样本，**不含 Python 环境和语音模型**（约 430 MB），这两样用 `setup.ps1` 一次补齐；唯一要自备的是大模型 API Key。

前提：Windows 10/11 x64、Python 3.10+（实测 3.12.10）、能上网。

```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

脚本幂等（已装 / 已下的会跳过），做四件事：
1. 建 venv 到 `%LOCALAPPDATA%\Jarvis\venv`（`启动贾建国.bat` 默认就用这个路径）；
2. 按 `requirements.txt` 装依赖（默认清华 pip 镜像；加 `-PipIndex ""` 走官方源）；
3. 下语音模型到 `%LOCALAPPDATA%\Jarvis\models` 并逐个校验大小 + sha256：Silero VAD（端点检测）、SenseVoice int8（识别）、KWS zipformer（唤醒「嗨贾建国」）、Matcha-TTS zh-en（合成，配 Vocos 16k 声码器）、CAM++ zh-cn（声纹）；
4. 打印下一步怎么填 key。

参数：`-VenvDir` / `-ModelsDir` 换安装位置；`-Python <python.exe>` 指定解释器；`-SkipModels` 只装依赖；`-Force` 重下模型；`-NoVerify` 跳过 sha256 校验。

**大模型 Key（唯一自备项）**：智谱 `glm-4-flash`（OpenAI 兼容，`https://open.bigmodel.cn/api/paas/v4`）：
- 环境变量：`setx ZHIPU_API_KEY "你的key"`（新开终端 / 重启程序生效）；
- 或写进 `~/.jardesk/config.json` 的 `llm.api_key`（首次运行会自动生成这个文件，字段见 `jd/config.py` 的 DEFAULTS）。
- 不填也能起：唤醒、识别、声纹、合成、状态条照常；对它说话只会答「我还没有接上大模型，先在配置里填一个 API Key。」。

**可选 / 按机器要调的**：
- 桌面动手（`control_desktop` / `desktop_task`）要本机另装 Freefall 仓库；没装时这两个工具报不可用，其余不受影响（路径见 `jd/tools.py` 的 `_repo()`：`~/.freefall/capsule-repo.txt` 或默认 `%LOCALAPPDATA%\Doubao\User Data\Default\.doubao\agent_mode\workspace\repos\freefall-windows`）。
- 麦克风：默认按名字挑含 `usb audio` 的设备（`~/.jardesk/config.json` 的 `mic`）；换麦克风时改成你的设备名片段，`python probe.py` 可列设备。
- 自检：`%LOCALAPPDATA%\Jarvis\venv\Scripts\python.exe -m jd.main --selftest --no-bar`。

### 录声纹（可选，但录了以后就能按人分权限）

**推荐**：程序开着，点状态条右侧的 **「认人」** → 面板里输入名字 → 点 **「录这个名字（15 秒）」** → 连着说几句，到点自动收工。不用关程序、不用重启、不用进控制台。

**备用**：双击 **`录声纹.bat`**（会先停常驻、录完自动拉起来），对着麦克风自然说十几秒话。

**不点按钮也行**：平时说话就攒候选段，攒够 3 段直接说 **「我叫张三」** 就注册成「张三」了。第一个注册的人自动是**主人**，后面注册的都是**成员**。

名册存 `~/.jardesk/users.json`（多个人，各自带名字/角色/判定线）；旧版单人文件 `voiceprint.json` 会在启动时自动迁成一条主人，并改名留档成 `voiceprint.migrated-<时间>.json`。没录过就不校验，不会挡你。录完是「待确认」状态——本人再随便说一句，通过才真正生效，不通过自动作废（见下节）。

### 自检

```
python -m jd.main --selftest --no-bar     # 合成语音灌进整条流水线，跑完打印 heard/command/reply
python -m jd.main --no-bar                # 不开窗口，只走控制台
```

## 能做什么

| 能力 | 状态 | 实现 |
|---|---|---|
| 语音对话 | 可用 | 48k 采集 → 16k → silero VAD 判人声 → 自建切句 → SenseVoice 识别 |
| 唤醒词 | 可用（声学 KWS + 语义兜底） | 新 KWS 模型 `sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20` 检测「嗨/嘿/贾建国、贾维斯」；`wake_required=true` 时 standby 先走声学 KWS，语义字面 + 拼音容错保留兜底 |
| 桌面动手 | 可用，已实测 | 单步 `control_desktop` → Freefall dispatch；短动作链先走 instant-chain（约 2~4 秒）；带搜索/核对的多步自动升 `desktop_task` 七帽流水线（分步计划+逐步执行+核对） |
| 日程提醒 | 可用 | `add_schedule` / `due_soon`（到点前 6 分钟播报一次并标完成） |
| 长期记忆 | 可用，跨重启 | 卡式记忆：一张卡一条结论落 `memory/cards/`，检索按相关度取，命中记 `_hits.jsonl` |
| 自学习 | 可用 | 话里带「记住/我叫/我喜欢/我习惯/以后都…」自动落成事实卡，同义改写也能召回 |
| 技能 | 可用 | 同类指令连续成功 2 次自动生成技能卡，命中后按步骤回放，**完全不进大模型** |
| 声纹 | 可用，多人分权 | CAM++ 中文 192 维 + 名册 `users.json`：多人各自注册、每句自动认人、主人/成员/陌生人三档权限；注册剔离群、阈值按质量自定、注册后必须被一句话验证，验不过自动作废 |
| 系统监控 | 可用 | `system_status`（CPU / 内存 / 电量） |
| 暂停聆听 | 可用 | 点「暂停」写 `~/.jardesk/paused`，跨进程可读，暂停时连 VAD 都不跑 |
| 语音播报 | 可用，已实测出声 | Matcha-TTS zh-en（`matcha-icefall-zh-en` + `vocos-16khz-univ.onnx`，16 kHz），替换旧 Kokoro v1.1；旧 `tts_sid` 音色槽位仅保留兼容不再生效 |
| **回声消除** | 可用，已实测数字 | WebRTC AEC3（`livekit-rtc` 轮子，Windows 可跑）：纯回声 ERLE 29.6 dB、人声保留 94% |
| **文件夹式能力** | 可用 | 一个文件夹一个能力（`SKILL.md` + 可选 `tool.py` + `test.json`），三档 试用/正式/归档，能自测、转正、回滚 |
| **MCP 服务** | 可用 | `python -m jd.mcp_server`：stdio + JSON-RPC 2.0，9 个工具露给任何 MCP 宿主 |
| **学不会就记账** | 可用 | 做不到的先 `note_cannot_do` 写进 `learning.json`，攒着照单子造能力 |

## 多步桌面链路（2026-12-29 晚补齐）

原来贾建国只给 Freefall 接了一个单步口（`dispatch screen`），两步任务容易说「做不到」。现在补成三级：

1. **单步**：`control_desktop`，预算 120 秒（原 60 秒会把视觉车道 50 秒的活掐死）。
2. **短动作链**：`打开计算器，然后关闭计算器` 这类不含搜索/核对的短链，先走 Freefall 本地 `instant-chain`，实测 2.4 秒两步做完；没命中再升级流水线。
3. **多步任务**：带「搜索/核对/确认/检查」或长句，走 `desktop_task` → Freefall 七帽流水线（`pipeline --json`，分步计划、逐步执行、评审、回执），预算 480 秒；大脑总预算放宽到 900 秒、最多 8 轮。

同时修掉：

- 技能回放 `self.hint(...)` 的 `AttributeError: 'Desk' object has no attribute 'hint'`（已改成 `self.bar.hint(...)`），此前每次技能命中都会异常退回大脑。
- `desktop_task` 加入 `PRIVILEGED`、能力保留字与 `skills.run` 的原话替换；MCP 增加 `jianguo_desktop_task`。
- 计划生成不开 `--crew-tools`（实测会把 `TOOL: uia.list` 写进计划步骤），保持「编号步骤」的纯文字小队计划。
- Freefall `instant.py` 的核对正则把「桌面已恢复原状 / 无计算器窗口残留」误判成去桌面找文件；已改为这类看屏核对交给视觉车道（原文件备份为 `instant.py.bak-20261229-verifyfix`）。

验收：

```powershell
python _test_multistep.py     # 全部通过
python _test_actuate.py       # 9 项全过
python _test_mcp.py           # 全部通过
```

实测：`打开计算器，然后关闭计算器` 走快路径 4.33 秒（通道 `instant-chain`）；真实大脑 `Brain.chat` 端到端 7 秒，trace 里 `desktop_task ok=True sec=3.91`；复杂指令走七帽流水线 254.81 秒通过（`verdict=PASS`，回执落在 `~/.freefall/pipeline/…/回执.md`）。

## 记忆与技能（2026-12-29 加的）

口径照搬知识库那套 memory（本机知识库 memory），把零件逐个搬过来：

| 现有方案 | 这里 |
|---|---|
| `cards/**/*.md` + frontmatter | `~/.jardesk/memory/cards/YYYY-MM/*.md`（人能读、能手改） |
| `FinalScore = 关键词 + Promote + UseBoost` | `cover*10 + fires*3 + use*2`（见 `jd/mem.py::score`） |
| `fires-on-lexicon.json` 动作类 | `FIRE_CLASSES`（打开/关闭/输入/计算/查找/日程/记忆…） |
| `_hits.jsonl` 命中记账 | `~/.jardesk/memory/_hits.jsonl` |
| `use_score` 90 天半衰 | `eff_use()` 现算，不写回卡面 |

**两处故意的差别**：不引 FTS5（它的 trigram 对「记忆」「日程」这种两字词根本查不出来），也不引向量（bge-m3 要额外 500MB）。卡数在千张以内，进程启动时扫一遍盘建字级 2-gram 倒排，几十毫秒，检索全在内存里算。另加一张**同义组表** `SYN`，把「该叫我什么」和「被叫建国」这种改写打通。

**技能怎么长出来**（`jd/skills.py`）：

1. 每次真调过工具，把「原话 + 工具序列」写进 `episodes.jsonl`。
2. 同一个签名（工具序列 + 动作类相同）成功满 2 次 → 自动生成 `kind: skill` 的卡，状态 `draft`。
3. 之后同类指令先过 `skills.match()`：动作类对得上、字面覆盖 ≥0.45 就按步骤回放，**一个 token 都不花**。
4. `draft` 回放成功 1 次升 `active`；连败 2 次自动降 `stale`，这类话重新交给大脑。

**三类卡**：`fact`（事实，如「我叫建国」）、`discipline`（纪律，如「没调工具不许说做了」）、`skill`（技能步骤，另存 `memory/skills/<id>.json`）。

### 记忆分四层（2026-12-29 下午补齐）

原来缺一层「中介」：一件事跨几轮才办完时，重启后它只记得零散原话，不知道这活没办完。补成四层：

| 层 | 落盘 | 管什么 | 什么时候读 |
|---|---|---|---|
| 短期 | `memory/dialog.jsonl`（留最近 500 轮） | 刚才说了什么 | 每次对话带最近 8 轮 |
| **中期** | `memory/focus.json` | 在办哪件事、走到哪、还差什么 | 每轮拼进 system（`jd/focus.py`） |
| 长期 | `memory/cards/YYYY-MM/*.md` | 关于这个人我知道什么 | 按这句话检索取 top5 |
| 流水 | `memory/episodes.jsonl` | 每次动手做了什么 | 攒技能用；超 1000 条按月归档到 `memory/episodes/YYYY-MM.jsonl` |

这轮同时补的三个缺口：

- **`pin: true` 旁路**：身份类事实（姓名、称呼）在卡面标 `pin: true`，每轮先注入，不跟普通卡抢检索位。实测问「今天几号」也照样带上「我叫建国」。
- **`focus` 中期断点层**：动过手就记「在办什么 + 走到哪」，`keep_if_fresh` 保证手头那件没办完不被新一句顶掉；超过 6 小时没动自动降级成「上次在办」，不再冒充当前任务。
- **`forget` 真删除**：用户说「忘掉…」时按 2-gram 覆盖度找最像的卡（默认门槛 0.35、且要比第二名领先 0.1，否则报「有歧义」不瞎删），连卡文件带内存索引一起删——不是标「失效」假装忘了。

**为什么不照抄原版 `memory.py`**：它是三层（对话/工作/notes），没有「当前任务」这一层；`search` 支持按日期查，但没做 pin 旁路和归档。它的 `forget` 只是从 notes.md 里删一行，卡库形态下删文件更彻底。

### 两套「技能」别混（2026-12-29 下午补的第二套）

| | `jd/skills.py` | `jd/abilities.py` |
|---|---|---|
| 是什么 | **自动长出来的动作序列** | **带代码的新工具**（文件夹式） |
| 怎么来 | 同类指令成功 2 次 → 自动生成步骤卡 | 人写，或让大脑按模板造 |
| 存哪 | 卡库里 `kind: skill` + `memory/skills/<id>.json` | `memory/abilities/<name>/`（试用在同级 `-trial`） |
| 能干什么 | 命中后零 token 回放已会的事 | 装进大脑当新工具调；能自测、转正、回滚 |
| 局限 | 只会重复，不会长出新本事 | 需要写 `tool.py` |

文件夹式能力的三个文件：

```
~/.jardesk/memory/abilities/<name>/
  SKILL.md    frontmatter 里 name / description（没 tool.py 时它就是一份「菜谱」）
  tool.py     可选。TOOLS（OpenAI 格式）+ run(name, args) -> dict
  test.json   可选。[{"tool": "...", "args": {...}, "expect": {"ok": true}}]
```

流程：`scaffold()` 开壳 → 填 `tool.py`/`test.json` → `test()` 跑自测（每条用例要 5 秒内、expect 是子集匹配）→ `promote()` 转正（**自测不过一律挡在门外**，旧版本先归档）→ `rollback()` 换回上一版 → `remove()` 撤掉。`RESERVED` 里的核心工具名不许被占用。

`forge` 这条链路连着学习单：用户要的事没工具能做 → `note_cannot_do` 记进 `learning.json`（同一条被要多次会累加次数）→ 照单子造能力 → `promote` 成功后自动标 `learned`。

### 回声消除（2026-12-29 下午补的）

`jd/aec.py` 用 WebRTC 的 AEC3（`livekit-rtc` 的预编译轮子，Windows 上装得上、`AudioProcessingModule` 能实例化）。原版 `GDDXX-Jarvis/jarvis/aec.py` 也是这套，但它把整段参考一次性喂完，时间轴提前了整段；这里改成**按 10 ms 实时节奏喂**（后台线程，播报前 30 ms 起跑），另留一个 `run_pair()` 离线成对推进专供自测。

接线两处：`Desk._speak()` 播报前把 16k 参考流登记给 AEC 再 `play`；`Desk.feed()` 每块麦克风音频先过 `aec.capture()` 再判人声。开箱默认开（`config.aec`），关掉就是老行为。

实测数字（确定性合成语音，可重复）：

| 场景 | 指标 | 结果 |
|---|---|---|
| 纯回声（只有播报） | ERLE | **29.59 dB** |
| 播报中用户插话 | 用户那段能量 | 保留 64%（该段里回声占大头，AEC 只削回声） |
| 没回声（只有人声） | 人声能量 | 保留 94% |

## 目录与配置

```
项目根/                     ← 本文件所在目录
  setup.ps1                 一键补齐：venv + requirements.txt + 5 个语音模型
  requirements.txt          Python 依赖清单
  jd/
    config.py               配置加载（~/.jardesk/config.json，首次运行自动生成）
    welcome.py              首次认证录制完成后的欢迎语音：只播一次，播完删音频文件
    audio.py                设备选择 + 48k 采集 + 降采样到 16k
    speech.py               VAD / 识别 / TTS / KWS 模型装载与调用
    kws_wake.py             声学唤醒逐帧封装（严格唤醒模式调用新 KWS）
    wake.py                 语义唤醒兜底（字面 + 拼音容错）
    voice.py                声纹注册与校验
    mem.py                  卡式记忆：卡库 + 2-gram 倒排 + 打分 + 命中记账 + pin 旁路 + forget
    focus.py                中期断点层：在办什么 / 走到哪 / 还差什么
    skills.py               技能层：episode 沉淀 → 技能卡 → 零 token 回放 + 执行史按月归档
    abilities.py            文件夹式能力：自测 / 转正 / 回滚 / 学习单
    aec.py                  回声消除：WebRTC AEC3 包一层，实时喂参考 + 离线成对自测
    mcp_server.py           把自己暴露成 MCP 服务（stdio + JSON-RPC 2.0）
    brain.py                大模型对话循环 + 检索式注入 + 自动提炼
    tools.py                11 个工具（桌面/日程/记忆/忘掉/能力/系统/时间）
    main.py                 主循环与状态机（--selftest / --enroll / --no-bar / --voice）
    bar.py                  屏底极简状态条（「暂停」+「📌」）
    single.py               单实例锁：同一台机器只许一个在听麦克风
  archive/                  已撤功能留档（earthwin.py / geo.py = 原「地球此刻」）
  voices/                   音色试听样本（男声58/62/63/65.wav）
  welcome/欢迎.wav           第一次声纹认证录制完成后播一遍的欢迎语音（14.2 秒，sid=62 男声）
  probe.py                  环境探测
  selftest.py / diag_*.py / net_probe*.py / test_voice*.py / grab_win.py / click_bar.py   诊断与验收脚本
```

运行期路径：

- 配置：`~/.jardesk/config.json`
- 日程：`~/.jardesk/schedule/items.json`
- 记忆卡：`~/.jardesk/memory/cards/YYYY-MM/*.md`；命中账 `_hits.jsonl`；执行史 `episodes.jsonl`（归档在 `episodes/YYYY-MM.jsonl`）；技能步骤 `skills/<id>.json`；当前任务 `focus.json`
- 会话上下文：`~/.jardesk/memory/dialog.jsonl`
- 名册（多人声纹）：`~/.jardesk/users.json`；候选段：`~/.jardesk/voiceprint-candidate.json`；旧版单人 `voiceprint.json` 仅在首次迁移时读
- 暂停标志：`~/.jardesk/paused`；置顶标志：`~/.jardesk/pinned`；单实例锁：`~/.jardesk/jianguo.lock`
- 欢迎语音已播标记：`~/.jardesk/welcome.json`（有它就不再播第二次）
- 日志：`%LOCALAPPDATA%\JarvisDesk\logs\desk-YYYYMMDD.log`
- 数据缓存：`%LOCALAPPDATA%\JarvisDesk\cache\`
- 语音模型：`%LOCALAPPDATA%\Jarvis\models\`（与 GDDXX-Jarvis 共用，不重复下载）
- Python 环境：`%LOCALAPPDATA%\Jarvis\venv\Scripts\python.exe`（3.12.10）

## 一次只许一个声音（2026-12-29 傍晚补的）

起因：用户报「回复我的是女声，不是同一个男声」「一次只能有一个音频说话」。查出来是**两个实例同时在跑**——13:20 那个实例关窗后进程没退，14:15 又起了一个。旧实例内存里跑的是加 `tts_sid` 之前的代码（`Speech` 走 Kokoro 默认 `sid=0`，女声），新实例用 62（男声 107 Hz），于是同一句问话能听到两种嗓子；两个实例还各抢一份麦克风，声音会叠。

| 层 | 做法 | 验证 |
|---|---|---|
| 进程级互斥 | `jd/single.py` 独占 `~/.jardesk/jianguo.lock`（Windows `msvcrt.locking`）。拿不到锁就写一行日志并 **exit 3**，不抢麦克风 | `_test_single.py` 6 项全过：两个子进程只有第一个拿到；真实起两个 `jd.main`，第二个 rc=3 并打印「已经有一个贾建国在跑」；杀掉后能重新拿到 |
| 启动语义 | `启动贾建国.bat` 改成**先清后启**：双击 = 重启。先 `Stop-Process` 掉所有 `jd.main` 进程，1 秒后再起 | 实测：清前 22472/26124（14:20:34），双击后只剩 14656/23608（14:21:34），父进程关系确认是**一个实例两层**（venv 的 `pythonw` 再拉起 base 解释器） |
| 播报互斥 | `Desk._say_lock`（`threading.Lock`）；`_speak` 用非阻塞抢，抢不到就排队并记一行「上一句还没播完」 | 回归 `--selftest-plain --no-bar` 退出码 0，`[say] 播报完成 11.43s 29字 aec` 正常 |

**看进程别数错**：`pythonw.exe -m jd.main` 正常就是**两个** PID（venv shim + base 解释器，后者父进程是前者）。判断「有几个实例」看创建时间是否成对，或直接看 `~/.jardesk/jianguo.lock` 里记的 pid。

音色核对用 `_test_voice.py`（基频判定，不靠耳朵）：当前 `tts_sid=62` 实测 **107.6 Hz = 男声**；对照 sid 50 = 226.4 Hz 女声、58 = 115.9、63 = 104.3、65 = 138.7。

## 声纹：怎么才算「真做完」（2026-12-29 晚）

不是「模型能算相似度」就算做完。一次性注册出一个**把自己挡在外面**的声纹，比没有声纹更糟。所以这条链路现在是四道闸：

| 闸 | 什么情况会被它挡住 | 代码 |
|---|---|---|
| 1. 段数 | 采到的可用段不到 3 段 → 拒绝注册，明确说「你再多说几句」 | `voice.Voice.save` 的 `min_keep` |
| 2. 剔离群 | 候选里混了别人的话/噪声 → 以最中心那段为锚，相似度 < 0.55 的丢掉。剔完不足 3 段同样拒绝 | `save` 里的 medoid + `drop_below` |
| 3. 阈值自适应 | 注册样本自己都很散（min_sim 低）时，阈值跟着往下让，否则启用当天就被自己挡住。范围锁在 0.45~0.72 | `threshold = min(0.72, max(0.45, min_sim - 0.15))` |
| 4. **自验证** | 注册完先挂「待验证」，让你随便说一句：过了才写 `verified: true`；没过说明注册的是噪声，**立刻自己作废**、回到「谁说话都听」 | `Voice.pending / mark_verified` + `main._segment` 的验证分支 |

**两条使用路径**（任选）：

1. **主动录（推荐）**：双击 `录声纹.bat` → 它先停常驻实例（不然抢麦克风）→ 录 12 秒、段数不够自动补录一轮 → 重启服务 → 你随便说一句完成验证。
2. **自然攒**：直接说话，没注册时它会边听边攒（3 段时状态条提示「说「认我」就只认你」）→ 说「**认我**」注册 → 再随便说一句完成验证。

**不许攒自己声音的四条**（实测 2026-12-29 踩过的坑）：正在播报时不攒、播报后 0.6 s 尾巴里不攒、自检注入（`self_enroll=False`）不攒、已经注册过不再攒；另外不足 4 个字的短句不攒——噪声常被识别成「嗯」「啊」，那是噪声不是人。

**只往主簇攒**：第一段是种子，之后与主簇均值相似度 < 0.60 的样本一律不采。这条是第二次踩坑才补的——第一版没设闸，8 段候选攒成两组（组内 0.85~0.99、组间 0.11~0.4），注册时根本分不清哪组是人。自动攒的门槛也比主动录更严：`activate` 剔离群用 0.65，`--enroll` 用 0.55。

**实测数字**（`_test_voiceprint.py` 40 项，TTS 合成「本人 62 男声 / 外人 50 女声」做对照）：

| 场景 | 结果 |
|---|---|
| 注册 4 段同一个人 | `segments=4 dropped=0 min_sim=0.948 avg_sim=0.956 threshold=0.72` |
| 本人新句 5 句 | 全过，最低 0.925 |
| 外人 3 句 | 全挡，最高 0.240 |
| 噪声 / 过短音频 | 0.013 / 0.000，都挡 |
| 候选里混 1 段外人 | 自动剔掉（`dropped=1`），之后本人仍 0.920 通过、外人仍被挡 |
| 只有 2 段 | 拒绝注册，且不留半成品文件，回到不校验 |
| 重启后 | 阈值来自文件（不是配置默认值）、仍认得本人、仍挡外人、`verified` 状态保持 |
| 主循环自验证（真跑 selftest） | 注册本人音色后灌本人话 → 0.82 通过、写 `verified: true`；注册成外人音色后灌本人话 → 0.15 被挡、注册自动删除 |

**真实注册还差你亲口说几句**——这一步没法代劳，也不能用合成音糊过去。当前真机是干净起点：`~/.jardesk/` 下没有 `voiceprint.json`、也没有候选文件。历史上的两份污染候选留档在 `voiceprint-candidate.polluted-20261229.json` 与 `voiceprint-candidate.polluted2-20261229-1424.json`（后者是 8 段里混了两组声音的那份，彼此 0.85~0.99 雷同的那组是噪声）。

## 不说话时别自己说话（2026-12-29 晚）

症状：人没说话，状态条却显示「在说 — 我只听到「嗯」，太短了我猜不准，你再说一遍？」

日志证据（`desk-20261229.log`，14:33~14:39）：`heard: 嗯` 出现 **10 次**，每次紧跟一条 `[guard] 太短不猜`，也就是**每次都播报了一整句追问**。对照麦克风峰值——误触那段只有 0.004~0.024，真人说话是 0.067~0.107。结论：低能量环境噪声被 VAD 判成人声，ASR 把它识别成一个语气词，然后程序认真地回了一句。

三层闸（都不改状态、不播报，只写一行日志）：

| 闸 | 判据 | 位置 |
|---|---|---|
| 能量 | 整段 RMS < `noise_rms`（默认 0.012）→ 不送识别 | `Desk._emit` |
| 语气词 | 去标点后整句只有语气词（嗯/啊/呃/哦/唉/诶/唔…，含重复与纯标点）→ 不回应 | `is_filler` + `Desk._segment` |
| 单字 | 去标点后只有 1 个字 → 不当指令（单字几乎全是误识别，猜不如不猜） | `_core` 长度判断 |

`too_short` 同时从「0~3 字」收紧成「2~3 字」：1 个字不再触发追问，2~3 个**实字**（如「任务」「QQ」）仍然会追问。

想调松紧：`~/.jardesk/config.json` 里加 `"noise_rms": 0.008`（说话轻的人调低），重启生效。

实测：重启后静默 45 秒，被打掉 2 段极轻噪声（`rms=0.0000`），**零播报、零状态变化**；`--selftest-plain` 里正常一句话照样走通（exit 0）。

## 状态条上的「认人」按钮：多人声纹 / 用户认证面板（2026-12-29 深夜改成多人）

状态条右侧是 **认人 ｜ 暂停 ｜ 📌**。「认人」点开一个深色面板（标题「声纹 / 用户认证」），480×420（平时）/ 480×620（录制时）。

它现在管的是一份**名册**（`~/.jardesk/users.json`，`version 2`），不是一个人：

| 面板元素 | 显示什么 / 点了会怎样 |
|---|---|
| 大字状态 | `还没认人：现在谁说话我都听`（灰）/ `认 N 个人 · 「X」还没确认：让他随便说一句`（黄）/ `正在录「X」…还剩 N 秒`（蓝，逐秒倒数） |
| 成员列表 | 一人一行：`名字` + `主人/成员 · N段 · 线0.72 · 已确认/待确认` + 「改成成员/改成主人」+「删」 |
| 新成员名字 + 录这个名字（15 秒） | 输个名字 → 程序内直接录 15 秒（不重启、不抢麦克风）→ 剔离群 + 定阈值 + `verified=false` 待确认 |
| 用攒的样本注册 | 把平时说话攒下的候选段以这个名字启用（不足 3 段时灰） |
| 刷新 / 全部清空 | 前者只重推状态；后者删掉整份名册，回到「谁说话我都听」 |

### 三个人一档，权限不一样

| 角色 | 能做什么 | 怎么来的 |
|---|---|---|
| 主人 `owner` | 对话 + **操作桌面**（`control_desktop`） | 第一个被注册的人自动是主人；也可以把某个成员「改成主人」 |
| 成员 `member` | 只能对话，动手被拦：「「X」没有动手权限——只有主人能操作桌面…」 | 后注册的人默认成员 |
| 陌生人 | 默认**不响应**；`config.stranger_chat=true` 才允许聊（仍不能动手） | 没进名册的声音 |

**这里有个必须守住的点**：认不出人时不能顺手当主人。只要名册里有人，认不出来就一律降成 `guest`；一个人都没注册时才放行——否则「注册了声纹反而更不安全」。

### 认出一个人靠三层判据

1. 过他自己那条线（阈值按注册质量自定：`round(min(0.72, max(0.45, 注册最低相似度-0.15)), 3)`）；
2. 跟**第二名**差 ≥ `MARGIN=0.06`，否则回「你和「X」两个人我都像，分不清」——不硬认；
3. 没人注册时一律放行。

同一嗓子注册两个名字会被这条挡住（实测 0.93 / 0.90 → 拒绝下判断），这是故意留的闸，别「优化」掉。

### 语音口令（不用开面板也能管人）

| 你说 | 它做什么 |
|---|---|
| `我叫张三` | 用刚才攒的候选段注册「张三」（第一个注册的自动是主人） |
| `都有谁 / 谁注册了 / 几个人 / 名册 / 用户列表` | 报名册 |
| `忘掉张三的声音`（`忘掉我的声音` = 当前说话人） | 删人 |
| `认我` | 只在还没有主人时有用；已有主人会提示改用「我叫张三」 |

### 自验证：防「注册到噪声里」或「注册成别人」

注册完是 `verified=false`（待确认）。**这个人下来说的第一句**：

- 过线 → 写 `verified=true`，回「确认了，「X」的声音我记住了」；
- 不过线、但确实最像他 → `fail+1`（**写进名册**，重启不清零），攒到 3 次自动删人，回「连着 3 次不像，我把「X」这条注册作废了」；
- 过线但跟第二名太近 → 只回「分不清」，**不计失败**（免得别人说话误删待确认的人）。

只有「最像他但不够他那条线」才算他失败——这条判据是必要的，不然别人一说话就把待确认的人删了。

实测（真机）：`_click_voice.py` 真实鼠标点「认人」→ 面板弹出，截图 `screenshot-声纹面板多人.png`（496×459，里面是演示名册：建国 主人·已确认 / 小芳 成员·待确认）。

## 已知边界（都是实测出来的，别踩第二次）
1. **声学唤醒已升级到新 KWS 模型**：旧模型 `sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01` 在本机连官方关键词与官方样本都 0 命中；现改用 `sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20`，合成音频「嘿，贾建国」「嗨，贾建国」「贾建国」实测均命中。`wake_required=true` 时主循环在 standby 只喂 KWS、命中后才进 VAD/ASR；默认 `wake_required=false` 仍是免唤醒模式，语义字面 + 拼音容错保留作兜底。
2. **`.bat` 必须存成 GBK + CRLF**：cmd 按 936 代码页读，UTF-8/LF 会把中文拆成命令行——2026-12-29 20:56 就因为 `启动贾建国.bat` 是 UTF-8+LF，双击只报了一堆 `'…' 不是内部或外部命令`，**进程根本没起来**。改完用 `[IO.File]::ReadAllBytes` 核 CR 数=LF 数、首字符非 BOM。
3. **默认麦克风端点没有信号**：系统默认输入（设备 1）是空板载孔，必须显式选 `USB AUDIO`（WASAPI dev 15）。程序已按名字挑设备。
4. **切句不能用 `vad.front.samples`**：分块喂入时该字段是空段。这里只用 `is_speech_detected()` 判人声，边界自己按帧计数。
5. **卫星卡必须请求 `FORMAT=tle`**：默认 CSV 只给轨道根数，没有 TLE 两行，`twoline2rv` 无从下手。
6. **火箭卡要分批取数**：六源同时并发时 CelesTrak / thespacedevs 会被挤到超时；现在先并发四张快卡，再并发两张慢卡，慢卡各自有缓存与旧值兜底。
7. **播报会录到自己**：播报期间麦克风仍在听。2026-12-29 起有 AEC（ERLE 29.6 dB），播后静默窗从 1.5 s 压到 0.6 s；但 AEC 不是万能的——扬声器音量拉满、房间混响重时仍可能漏进来几个字，`echo_until` 那层兜底别一起删。
8. **实体键 `jarvis-high.onnx` 不是声纹模型**（缺 model_type 元数据），声纹用的是另外下载的 CAM++。
9. **关窗与停进程不是一回事**：状态条 ❌ 走 `WM_DELETE_WINDOW` → `bar.closed` → 主循环 break，是能退的；但用外部工具只销毁窗口句柄（如 `_winprobe.py kill`）不会触发那条路径，进程会留在后台继续听声、继续说。清理一律按命令行杀 `pythonw.exe -m jd.main`（现在 `启动贾建国.bat` 已经会先做这件事）。
10. **声纹的采样率不能糊**：CAM++ 只吃 16k。Kokoro 输出是 24k，把它直接喂进去**不报错**，只会算出一个音调不对的向量——整套自测内部自洽（同音色 0.96），但真链路一验就 0.29。`Voice.embed` 现在带 `sr` 参数、非 16k 自动重采样；新增调用方一律显式传 `sr`，别图省事。

## 与另外两个东西的关系

- **GDDXX-Jarvis**（`shitoudaidi/GDDXX-Jarvis` v2.0.4）：只借它的离线语音模型和踩坑经验，**不复制它的 1500 行粘合层，它的 HUD/全息界面完全不用**。它的安装包路线在本机是坏的（缺 `pyvenv.cfg`，装一次报一次 `RuntimeError`）。
- **Freefall**（`freefall-windows`）：只当「手」用。两边各有一套麦克风采集，同时开会抢 USB AUDIO，所以只保留本程序这一套听声。

## 验收记录（2026-12-29 实跑）

| 项 | 命令 / 方式 | 结果 |
|---|---|---|
| 整条语音链路 | `python -m jd.main --selftest --no-bar` | 退出码 0，日志 `heard: 叫为死 → 在听 → command: 现在几点 → reply → [say] 播报完成 8.39s` |
| 桌面真实动手 | 语音「打开计算器」 | Freefall `channel=instant-local`，1.346s 打开，关闭 0.125s，关闭后无窗口残留 |
| 声纹 | `python test_voice_module.py` | 4 段注册成功；同音色新句 0.911 通过；异音色（50 女声）0.085 拒绝；噪声 0.013 拒绝；过短 0.000 |
| 声纹四道闸 | `python _test_voiceprint.py` | 退出码 0，40 项全过：剔离群、2 段拒注册、认人/挡外人/挡噪声、跨重启、清空、采样条件 6 种组合、待验证→验证通过 |
| 声纹自验证分支 | `python _test_verify_flow.py` | 退出码 0，12 项全过：注册本人 → 0.82 通过并写 `verified`；注册成外人 → 0.15 被挡、注册文件自动删除（跑前备份、跑完恢复） |
| 噪声不自己说话 | `python _test_noise.py` | 退出码 0，31 项全过：9 种语气词全挡、5 种真话不误挡、能量闸三档（0.002/0.010 丢、0.05 放行）、阈值可配置 |
| 图钉（点亮才置顶） | `python _test_pin.py` | 退出码 0，6 项全过：点亮后 `WS_EX_TOPMOST` 变 True、`~/.jardesk/pinned=1`；再点回 False / 0 |
| 音色 | `python _voices2.py` + `_voicecheck.py` | 扫遍 70 个槽位，男声集中在 58~65、67~69；选中 62（105Hz），整句回读 30/33 字命中 |
| 撤除地球窗口 | 枚举顶层窗口 | 只剩「贾建国」一个窗口，`地球此刻` 不再出现 |
| 跨重启记忆 | 跑完自测看 `dialog.jsonl` | 已写入 `{"u":"现在几点","a":"现在是2026年12月29日12点17分。"}` |
| 四处记忆缺口 | `python _test_gaps.py` | 退出码 0，16 项全过：pin 卡在不相关提问下照样注入、focus 存读清、1200 条执行史归档成 1000+200（按 2026-11 落文件）、forget 删掉卡文件与索引且删不到时老实报失败 |
| 记忆层回归 | `python _test_memory.py` | 退出码 0，20 项全过（改动未破坏原有检索/技能链路） |
| 整体自检 | `python -m jd.main --selftest-plain --no-bar` | 退出码 0，`heard: 你能干什么 → reply → [say] 播报完成 10.72s 29字` |
| 回声消除 | `python _test_aec.py` | 退出码 0，7 项全过：ERLE 29.59 dB、插话段保留 64%、纯人声保留 94%、实时链路参考帧按节奏喂完 |
| 文件夹式能力 | `python _test_abilities.py` | 退出码 0，20 项全过：开壳→自测→坏自测被拒→转正→装进大脑能调→两版发布后回滚→撤掉→核心名保护→学习单累加 |
| MCP 服务 | `python _test_mcp.py` | 退出码 0，12 项全过：initialize 回协议版本、tools/list 列出 8 个工具、status/focus/记忆检索真跑通、未知方法回 -32601、stderr 无堆栈 |
| 自检不污染声纹 | 跑自检前后对比候选文件时间戳 | 时间戳未变（`self_enroll=False` 生效） |
| 单实例锁 | `python _test_single.py` | 退出码 0，6 项全过：先来的拿锁、后到的被挡且不崩、真实起两个 `jd.main` 第二个 rc=3、杀掉后能重新拿到 |
| 音色男女声 | `python _test_voice.py` | 退出码 0：当前 sid=62 基频 107.6 Hz 判男声；sid 50 = 226.4 Hz 女声对照 |
| 声纹面板 | `python _test_panel.py` | 退出码 0，12 项全过：没点不弹窗、点「认人」发 voice 指令、verified/enrolling 文案、三按钮各发一条 voice_action、关掉不自动重开 |
| 面板真实点击 | `python _click_voice.py` | 退出码 0：真实鼠标点「认人」（距右内边 130px），面板弹出，截图 `screenshot-声纹面板.png` |
| 面板录制真跑 | `python _click_enroll.py` | 退出码 0：日志 `[voice] 面板点了 enroll` → 15 秒后 `[enroll] 面板录制切出 0 段 → 没采到可用的人声段`（那 15 秒无人说话）；截图 `screenshot-声纹录制中.png` 显示「还剩 9 秒」逐秒在走 |
| **多人声纹** | `python _test_users.py` | 退出码 0，13 组约 30 项全过：三人各自注册、交叉相似度 0.13~0.42 不串、各自认回自己（0.86~0.89）、陌生人 0.30 被挡、同一嗓子注册两个名字被判「太接近」、重名/空名被拒、改名/改角色、落盘重读一致、待确认链、删人后不再被认、权限三档、旧单人文件自动迁移且向量仍能认人、清空后谁都能用 |
| **面板成员列表** | `python _test_panel.py` | 退出码 0，9 组全过：没人时「还没认人」+0 行、两人时 2 行且「小芳 成员·3段·线0.65·待确认」、录中文案「正在录「老李」…还剩 9 秒」、输名字点录 → `enroll|老李`、行内「删」→`remove|小芳`、「改成主人」→`role|小芳|owner` |
| **多人自验证** | `python _test_verify_flow.py` | 退出码 0，A/B/C 三段全过：本人音色 0.82 通过并写 `verified`；外人 0.15 被挡且只记 1 次失败、人还在；fail=2 再灌一次 → 「连续 3 次不像，注册作废」且名册清空（含「名册落盘后能读回」自检） |

## 目标保真与结果判定修复（2026-12-29 晚）

- `jd/speech.py` 增加 ASR 应用名纠错：`肉包浏览器/斗包/都包/逗包/豆宝 → 豆包浏览器`，入口为 `fix_text()`，`Speech.text()` 统一过一遍。
- `jd/brain.py` 系统提示新增两条：应用名按用户原话传给工具（「豆包浏览器」不得降级成「打开浏览器」）；`ok=false` / `unverified=true` 时禁止回复成功。
- `jd/tools.py` `_dispatch_single` 解析 Freefall 返回 JSON 的 `meta.status`：`max_turns / unverified / asked` 一律改判 `ok=false` 并标 `unverified=true`；`instant-local` 的 `Launched / Opened shortcut` 标 `confirm=started-not-confirmed`。
- 验收：`python _test_multistep.py` 退出码 0；`fix_text` + `_dispatch_single` 假返回断言通过；真实 `Brain.chat("豆包浏览器")` 返回「豆包浏览器已经打开了。」trace 为 `control_desktop`、`打开豆包浏览器`、`ok=True`、3.26s。

## 单记忆系统 · 账号作用域（2026-12-29 晚）

一个记忆系统，不分库；靠 `scope` / `owner` 分清账号：共享的大家都能看，私人的只给对应声纹账号。

| 层 | 机制 |
|---|---|
| 长期记忆卡 `jd/mem.py` | frontmatter 新增 `scope: shared/private` 与 `owner: 账号名`；老卡无 scope 按 shared；`put` 去重不跨账号；`search/brief/pinned/forget` 统一按当前账号过滤；`owner` 是账号名，不是权限角色 |
| 写入 `jd/tools.py` | `remember(fact, scope)`：认得出说话人时默认 `private`；`scope="shared"` 或话里带「大家/所有人/共享/都要遵守」写共享；没账号时降级为共享 |
| 对话 `jd/brain.py` | `dialog.jsonl` 每行带 `s` 账号字段，按账号重载历史；system 注入「当前说话人：名字（主人/成员）」；`_load_facts` 每轮按当前账号重载，避免串台 |
| 中期断点 `jd/focus.py` | `focus.json` 的 `by` 按账号各存一条在办任务，互不覆盖；老单条格式兼容；`get()` 只读当前账号，老的无主断点只回给主人 |
| 日程 `jd/tools.py` | 新建日程记 `owner`；`list_schedule` 只列自己的和老的无主日程 |
| 技能/执行史 | 保持共享（`kind=skill` 按 shared 写，所有账号可回放） |

验收：`python _test_memory_scope.py` 退出码 0，9 组 26 项全过（私卡默认归属、跨账号不可见、共享两边可见、同文不合并、删除按可见性、未识别看不到私卡、对话隔离、断点分开、system 注入、日程过滤）；`_test_memory.py` / `_test_gaps.py` / `_test_multistep.py` / `_test_abilities.py` 退出码 0。

## 首次认证录制完成后的欢迎语音（2026-12-29 晚补）

第一次声纹认证录制录好（面板「录这个名字（15 秒）」、语音「认我」/「我叫X」、或 `--enroll` 任意一条路成功）之后，自动播一遍欢迎语音——欢迎使用贾建国项目；播完把这份音频文件从磁盘删掉，只播这一次。

两个设置（`~/.jardesk/config.json`，缺省即生效，见 `jd/config.py` DEFAULTS）：

| 键 | 默认 | 含义 |
|---|---|---|
| `welcome_after_enroll` | `true` | 第一次认证录制完成后播不播欢迎语音；设 `false` 关掉 |
| `welcome_audio` | `""` | 自定义欢迎语音（16-bit PCM 单声道 wav）；空 = 项目自带 `welcome/欢迎.wav` |

「只播一次」靠 `~/.jardesk/welcome.json` 标记兜底：有它就不播，就算音频文件被重新放回也不播第二次；播放失败（比如没声卡）不删文件、不落标记。

自带的 `welcome/欢迎.wav` 用的是项目介绍旁白同款沉稳中文男声（与项目介绍视频旁白同一音色），文稿在 `jd/welcome.py` 的 `TEXT`，同时作为状态条字幕：

> 你好，我是贾建国。声音录好了，从这一刻起，我认得你了。以后直接开口就行——问时间、记事情、开程序，都交给我。欢迎使用贾建国项目，很高兴认识你。

播放期间的接线（防误识别）：`Desk.welcoming=True` 时 `feed()` 把麦克风音频整段丢掉，播完清空缓冲与 `hist` 并设 1.2 秒 `echo_until`，避免把自己的欢迎词当成「新注册那个人的验证句」去比声纹、三次不像把人作废。

验收：`python _test_welcome.py`，退出码 0，17 项全过：自带 wav 16-bit 单声道 16.60s；设置关了不播；文件缺失不播；播放失败不删不落标记；正常播一次 → 播完文件被删 + `welcome.json` 落地 → 第二次不播；`_play_wav` 真走一遍 sounddevice；`Desk._finish_enroll` 端到端第一次触发、状态条「在说→在听」带欢迎字幕、第二次不触发、播放中麦克风音频全丢。


## 迷宫寻路 MCP 入口（maze-solver）

`jd/main.py::_command` 在每次有效指令进入时先过独立 MCP Server `maze-solver`（`jd/maze_bridge.py` + `jd/mcp_client.py`，纯标准库 stdio JSON-RPC）：

- M0 非桌面指令：经 `maze_run(is_desktop_action=False)` 留 0-LLM 直通 trace，随后继续原技能/大脑车道；
- M1/M2 桌面指令：交 `maze_run` 在预算内搜索（熟路优先、断点续搜不重跑已成功步、出口机器探针、L2 新窗口回收、跨进程桌面互斥锁），结果直接由入口播报，不再落回 `brain.chat` 重做一遍；
- 权限与不可逆：非 `owner` 桌面指令与不可逆/外发动作由引擎拦截，绝不触发七帽流水线兜底；
- `brain.py` 增加同工具同参数连续失败 2 次熔断；`config.py` 默认开启 `maze.enabled`（设 `false` 完全恢复原车道）。

接线考卷在 `exam_maze/`（sha256 锁 `exam_maze/exam.lock.json`，approvedBy=用户）。验收：

```powershell
& "$env:LOCALAPPDATA\Jarvis\venv\Scripts\python.exe" -X utf8 C:\Users\Administrator\.agents\skills\python-testing\scripts\exam.py score --root exam_maze
```

### 2026-12-30 汇报声音与文案升级

- 语音合成从 Kokoro v1.1 切到 Matcha-TTS zh-en：`matcha-icefall-zh-en/model-steps-3.onnx` + `vocos-16khz-univ.onnx`（16 kHz，单说话人）；旧 `tts_sid`/`tts_speed` 中的 `tts_sid` 保留兼容但不再生效。
- `jd/maze_bridge.py` 的播报只讲任务结果：成功说“做好了：<任务>。用时 N 秒。”，失败说“这次没做成：<任务>。我已经停下来了。”，不再提“迷宫 / 七帽流水线 / 出口”等执行过程词；内部日志与函数名不变。
- 验收：`check_speech_tts.py` 与 `check_maze_reply.py` 均 exit 0，`pytest exam_maze` 11 passed，`python -m jd.main --selftest --no-bar` exit 0。

### 2026-12-30 打开豆包浏览器防卡优化

- `jd/speech.py` 的 `ASR_FIXES` 补上「动宝浏览器→豆包浏览器」「动宝电脑→豆包电脑」「动宝→豆包」，避免 SenseVoice 把「打开豆包浏览器」误听成「打开动宝浏览器」。
- `jd/maze_bridge.py` 的 `_auto_expect` 为「豆包浏览器」补 `window_exists` 窗口出口探针；首步打开后立即判完成，不再继续点任务栏并耗尽 90 秒预算。
- 验收：`check_asr_fix.py`、`check_browser_expect.py`、`check_maze_reply.py` 均 exit 0；`pytest -q` 11 passed；`python -m jd.main --selftest --no-bar` exit 0；端到端 `maze_run` 打开豆包浏览器 `status=solved`，用时 7.68 秒（trace `mz-20261230-123549-f1e64886`）。

### 2026-12-30 迷宫任务完成判定根治

- `jd/maze_bridge.py` 的 `_auto_expect` 从五个应用白名单升级为通用「打开/启动 X → `window_exists(title=X)`」推导：支持“请/帮我/麻烦/拜托/劳驾”等前缀、“一下/下”以及“吧/啊/呀/呗/哦/嘛”等后缀；纯“浏览器/默认浏览器”不仅映射到豆包浏览器探针，也会在入口先把命令规范成“打开/启动豆包浏览器”，避免 Freefall 对泛称超时；多步指令（含然后/接着/并且/给/发消息/发送/输入/点击/关闭/关掉/删除）返回空探针。
- `maze-solver` 的 `engine.py` 对“动作返回 `ok=true + confirm=started-not-confirmed` 但整局无 `expect`”的情况，在调用 L2 回收前立即止损，返回 `status="no_exit_probe"`、`attempts=1`、`closed_windows=[]`；有探针、普通已确认动作与 `dry_run` 行为不变。
- 验收探针：`check_auto_expect_generic.py`、`check_engine_no_exit_probe.py` 均对旧代码红基线 exit 1、新代码 exit 0；`check_maze_reply.py` exit 0。
