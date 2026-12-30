<#
贾建国（jianguo-desktop）一键补齐运行环境：建 venv → 装 requirements.txt → 下语音模型。
仓库里不放 venv 和模型（约 430 MB），新机器 / 别人下载后用这个脚本补齐；唯一要自备的是大模型 API Key（ZHIPU_API_KEY）。

用法：
  powershell -ExecutionPolicy Bypass -File .\setup.ps1

参数（都可省略）：
  -VenvDir    默认 %LOCALAPPDATA%\Jarvis\venv      （启动贾建国.bat 默认用这个路径）
  -ModelsDir  默认 %LOCALAPPDATA%\Jarvis\models    （jd/config.py 默认模型目录）
  -Python     指定 python.exe（默认自动找 3.10+）
  -PipIndex   默认清华镜像 https://pypi.tuna.tsinghua.edu.cn/simple ；传 "" 走官方源
  -SkipModels 只装 Python 依赖，不下模型
  -Force      已存在的模型也重下
  -NoVerify   跳过 sha256 校验（不建议）
#>
param(
    [string]$VenvDir = (Join-Path $env:LOCALAPPDATA 'Jarvis\venv'),
    [string]$ModelsDir = (Join-Path $env:LOCALAPPDATA 'Jarvis\models'),
    [string]$Python = '',
    [string]$PipIndex = 'https://pypi.tuna.tsinghua.edu.cn/simple',
    [switch]$SkipModels,
    [switch]$Force,
    [switch]$NoVerify
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path

function Write-Step([string]$msg) { Write-Host ""; Write-Host "== $msg" -ForegroundColor Cyan }
function Write-Ok([string]$msg) { Write-Host "  [OK] $msg" -ForegroundColor Green }
function Write-Warn2([string]$msg) { Write-Host "  [WARN] $msg" -ForegroundColor Yellow }

# ---------------------------------------------------------------- 1. Python
Write-Step "1/4 找 Python（要求 3.10+，实测 3.12.10）"
$pyExe = ''
$pyPrefix = @()
function Test-Py([string]$exe, [string[]]$prefix) {
    try {
        $full = (Get-Command $exe -ErrorAction SilentlyContinue)
        if (-not $full) { return $false }
        $code = 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)'
        & $exe @prefix -c $code 2>$null | Out-Null
        return ($LASTEXITCODE -eq 0)
    } catch { return $false }
}
if ($Python) {
    if (-not (Test-Path -LiteralPath $Python)) { throw "指定的 Python 不存在: $Python" }
    $pyExe = $Python
    if (-not (Test-Py $pyExe @())) { throw "指定的 Python 不是 3.10+: $Python" }
} else {
    $cands = @(
        @{ exe = 'py';    prefix = @('-3.12') },
        @{ exe = 'py';    prefix = @('-3') },
        @{ exe = 'python'; prefix = @() },
        @{ exe = 'python3'; prefix = @() }
    )
    foreach ($c in $cands) {
        if (Test-Py $c.exe $c.prefix) { $pyExe = $c.exe; $pyPrefix = $c.prefix; break }
    }
    if (-not $pyExe) { throw "没找到 Python 3.10+。先装 Python 3.12（https://www.python.org/downloads/），或用 -Python 指定路径。" }
}
$verOut = (& $pyExe @pyPrefix -c 'import sys; print(sys.version.split()[0])' 2>$null | Select-Object -First 1)
Write-Ok "使用 Python $verOut （$pyExe $($pyPrefix -join ' ')）"

# ---------------------------------------------------------------- 2. venv
Write-Step "2/4 建虚拟环境 $VenvDir"
$vpy = Join-Path $VenvDir 'Scripts\python.exe'
if (Test-Path -LiteralPath $vpy) {
    Write-Ok "venv 已存在，跳过"
} else {
    & $pyExe @pyPrefix -m venv $VenvDir
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $vpy)) { throw "建 venv 失败（$VenvDir）" }
    Write-Ok "venv 建好"
}

# ---------------------------------------------------------------- 3. pip
Write-Step "3/4 装依赖（requirements.txt）"
$req = Join-Path $Root 'requirements.txt'
if (-not (Test-Path -LiteralPath $req)) { throw "找不到 requirements.txt：$req" }
$pipArgs = @('-m', 'pip', 'install', '-r', $req)
if ($PipIndex) { $pipArgs += @('-i', $PipIndex) }
& $vpy -m pip install --upgrade pip --quiet 2>$null | Out-Null
& $vpy @pipArgs
if ($LASTEXITCODE -ne 0) { throw "pip 装依赖失败：可试 -PipIndex `"`" 走官方源，或检查网络" }
Write-Ok "依赖装好"

# ---------------------------------------------------------------- 4. models
if ($SkipModels) {
    Write-Warn2 "-SkipModels：跳过模型下载"
} else {
    Write-Step "4/4 下语音模型到 $ModelsDir（约 430 MB，可重复跑：已存在且校验通过就跳过）"
    if (-not (Test-Path -LiteralPath $ModelsDir)) { New-Item -ItemType Directory -Path $ModelsDir -Force | Out-Null }

    $files = @(
        @{ rel = 'silero_vad.onnx'; size = 643854; sha = '9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6'; urls = @(
            'https://hf-mirror.com/csukuangfj/sherpa-onnx-silero-vad/resolve/main/silero_vad.onnx',
            'https://huggingface.co/csukuangfj/sherpa-onnx-silero-vad/resolve/main/silero_vad.onnx') },
        @{ rel = 'sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09\model.int8.onnx'; size = 237115547; sha = '12ca1a2ae7ecf3e0019ef2822307ee0b5cadc9196569e379b4c4026f8205276d'; urls = @(
            'https://hf-mirror.com/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09/resolve/main/model.int8.onnx',
            'https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09/resolve/main/model.int8.onnx') },
        @{ rel = 'sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09\tokens.txt'; size = 315894; sha = 'f449eb28dc567533d7fa59be34e2abca8784f771850c78a47fb731a31429a1dc'; urls = @(
            'https://hf-mirror.com/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09/resolve/main/tokens.txt',
            'https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09/resolve/main/tokens.txt') },
        @{ rel = 'speaker-campplus-zh\3dspeaker_speech_campplus_sv_zh-cn_16k-common.onnx'; size = 28281139; sha = 'e6af4d4c444f3dab01d991bb9b7d5af98eb979e329f6c8880a19d5553561ed25'; urls = @(
            'https://hf-mirror.com/csukuangfj/speaker-embedding-models/resolve/main/3dspeaker_speech_campplus_sv_zh-cn_16k-common.onnx',
            'https://huggingface.co/csukuangfj/speaker-embedding-models/resolve/main/3dspeaker_speech_campplus_sv_zh-cn_16k-common.onnx') },
        @{ rel = 'vocos-16khz-univ.onnx'; size = 53882848; sha = 'b599142a1fb8ff03de3e84ac35ff537c619e56f4267a6fe894851a42844acf9e'; urls = @(
            'https://github.com/k2-fsa/sherpa-onnx/releases/download/vocoder-models/vocos-16khz-univ.onnx') }
    )
    $dirs = @(
        @{ dir = 'sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20';
           url = 'https://github.com/k2-fsa/sherpa-onnx/releases/download/kws-models/sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20.tar.bz2';
           need = @('tokens.txt', 'encoder-epoch-13-avg-2-chunk-16-left-64.int8.onnx', 'decoder-epoch-13-avg-2-chunk-16-left-64.onnx', 'joiner-epoch-13-avg-2-chunk-16-left-64.int8.onnx') },
        @{ dir = 'matcha-icefall-zh-en';
           url = 'https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/matcha-icefall-zh-en.tar.bz2';
           need = @('model-steps-3.onnx', 'lexicon.txt', 'tokens.txt', 'date-zh.fst', 'phone-zh.fst', 'number-zh.fst') }
    )

    $curl = (Get-Command curl.exe -ErrorAction SilentlyContinue)
    function Get-Remote([string]$url, [string]$dst) {
        $part = "$dst.part"
        if (Test-Path -LiteralPath $part) { Remove-Item -LiteralPath $part -Force -ErrorAction SilentlyContinue }
        if ($curl) {
            & curl.exe -L --fail --retry 3 --retry-delay 2 -sS -o $part $url
            if ($LASTEXITCODE -ne 0) { Remove-Item -LiteralPath $part -Force -ErrorAction SilentlyContinue; return $false }
        } else {
            try { Invoke-WebRequest -Uri $url -OutFile $part -UseBasicParsing } catch { return $false }
        }
        if (-not (Test-Path -LiteralPath $part)) { return $false }
        Move-Item -LiteralPath $part -Destination $dst -Force
        return $true
    }
    function Test-FileGood([string]$path, $size, [string]$sha) {
        if (-not (Test-Path -LiteralPath $path)) { return $false }
        $fi = Get-Item -LiteralPath $path
        if ($size -and ($fi.Length -ne [long]$size)) { return $false }
        if ($sha -and -not $NoVerify) {
            $h = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLower()
            if ($h -ne $sha) { return $false }
        }
        return $true
    }

    foreach ($f in $files) {
        $dst = Join-Path $ModelsDir $f.rel
        if (-not $Force -and (Test-FileGood $dst $f.size $f.sha)) { Write-Ok "已有 $($f.rel)"; continue }
        $parent = Split-Path -Parent $dst
        if (-not (Test-Path -LiteralPath $parent)) { New-Item -ItemType Directory -Path $parent -Force | Out-Null }
        $ok = $false
        foreach ($u in $f.urls) {
            Write-Host "  下载 $($f.rel) ← $u"
            if (Get-Remote $u $dst) {
                if (Test-FileGood $dst $f.size $f.sha) { $ok = $true; break }
                Write-Warn2 "校验不过（大小或 sha256 不对），删掉重试：$($f.rel)"
                Remove-Item -LiteralPath $dst -Force -ErrorAction SilentlyContinue
            }
        }
        if (-not $ok) { throw "下载失败：$($f.rel)（所有镜像都不通或被校验拒绝）" }
        Write-Ok "下好 $($f.rel)"
    }

    foreach ($d in $dirs) {
        $dd = Join-Path $ModelsDir $d.dir
        $missing = @($d.need | Where-Object { -not (Test-Path -LiteralPath (Join-Path $dd $_)) })
        if (-not $Force -and $missing.Count -eq 0) { Write-Ok "已有 $($d.dir)"; continue }
        $arc = Join-Path $env:TEMP ("jd-" + $d.dir + ".tar.bz2")
        Write-Host "  下载压缩包 $($d.dir).tar.bz2 ← $($d.url)"
        $got = $false
        if ($curl) {
            & curl.exe -L --fail --retry 3 --retry-delay 2 -sS -o $arc $d.url
            $got = ($LASTEXITCODE -eq 0) -and (Test-Path -LiteralPath $arc)
        } else {
            try { Invoke-WebRequest -Uri $d.url -OutFile $arc -UseBasicParsing; $got = $true } catch { $got = $false }
        }
        if (-not $got) { throw "下载失败：$($d.dir) 压缩包（可手动从 $($d.url) 下载后解压到 $ModelsDir）" }
        $tar = (Get-Command tar.exe -ErrorAction SilentlyContinue)
        if (-not $tar) { throw "系统没有 tar.exe，无法解压 $arc（请手工解压到 $ModelsDir）" }
        & tar.exe -xjf $arc -C $ModelsDir
        if ($LASTEXITCODE -ne 0) { throw "解压失败：$arc" }
        Remove-Item -LiteralPath $arc -Force -ErrorAction SilentlyContinue
        $missing = @($d.need | Where-Object { -not (Test-Path -LiteralPath (Join-Path $dd $_)) })
        if ($missing.Count -gt 0) {
            # 有的包解出来是 <dir>/<dir> 两层，带目录名再往里找一层
            $inner = Get-ChildItem -LiteralPath $ModelsDir -Directory -ErrorAction SilentlyContinue | Where-Object { $_.Name -like ($d.dir + '*') -and $_.FullName -ne $dd } | Select-Object -First 1
            if ($inner -and (Test-Path -LiteralPath (Join-Path $inner.FullName 'tokens.txt'))) {
                Move-Item -LiteralPath $inner.FullName -Destination $dd -Force
                $missing = @($d.need | Where-Object { -not (Test-Path -LiteralPath (Join-Path $dd $_)) })
            }
        }
        if ($missing.Count -gt 0) { throw "解压后缺文件：$($d.dir) 缺 $($missing -join ', ')" }
        Write-Ok "解压好 $($d.dir)"
    }
}

# ---------------------------------------------------------------- 下一步
Write-Host ""
Write-Host "==== 完成 ====" -ForegroundColor Green
Write-Host "venv : $VenvDir"
Write-Host "模型 : $ModelsDir"
Write-Host ""
Write-Host "唯一要自备的：大模型 API Key（智谱 glm-4-flash，OpenAI 兼容）"
if ($env:ZHIPU_API_KEY) {
    Write-Host "  已检测到环境变量 ZHIPU_API_KEY（当前终端可用）" -ForegroundColor Green
} else {
    Write-Host "  还没设 ZHIPU_API_KEY。任选其一："
    Write-Host '    1) setx ZHIPU_API_KEY "你的key"   然后新开终端（或重启程序）'
    Write-Host "    2) 写进 ~/.jardesk/config.json 的 llm.api_key（首次运行程序会自动生成该文件）"
    Write-Host "  不填也能起：唤醒/识别/声纹/合成照常，对话只会回「我还没有接上大模型…」"
}
Write-Host ""
Write-Host "下一步：双击 启动贾建国.bat ；或自检："
Write-Host "  `"$vpy`" -m jd.main --selftest --no-bar"
