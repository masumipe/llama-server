@echo off
setlocal enabledelayedexpansion

:: ============================================
:: CONFIG: PATHS & DEFAULTS
:: ============================================
set "BASE=D:\comfyUI\models\LLM\"
set "DEFAULT_MODE=chat"
set "DEFAULT_TASK=balanced"

:: Mode: chat | embedding (auto-detected)
:: Tasks: large | balanced | speed

:: ============================================
:: ARGUMENT PARSER
:: ============================================
:parse_args
if "%~1"=="" goto end_parse
set "ARG=%~1"

:: --model=#
if "%ARG:~0,8%"=="--model=" (
    set "MODEL_NUM=%ARG:~8%"
    shift & goto parse_args
)

:: --model #
if /I "%ARG%"=="--model" (
    set "MODEL_NUM=%~2"
    shift & shift & goto parse_args
)

:: --tasktype=xxx
if "%ARG:~0,11%"=="--tasktype=" (
    set "TASK=%ARG:~11%"
    shift & goto parse_args
)

:: --tasktype xxx
if /I "%ARG%"=="--tasktype" (
    set "TASK=%~2"
    shift & shift & goto parse_args
)

:: Positional fallback
if not defined MODEL_NUM (
    set "MODEL_NUM=%ARG%"
    shift & goto parse_args
) else if not defined TASK (
    set "TASK=%ARG%"
    shift & goto parse_args
) else (
    shift & goto parse_args
)

:end_parse

if not defined TASK set "TASK=%DEFAULT_TASK%"
set "MODE=%DEFAULT_MODE%"

if not defined MODEL_NUM goto usage

:: ============================================
:: AUTO-DETECT VRAM (NVIDIA)
:: ============================================
set "VRAM_MB="
for /f "tokens=1 delims= " %%A in ('nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits 2^>NUL') do (
    set "VRAM_MB=%%A"
    goto got_vram
)

:got_vram
if not defined VRAM_MB (
    echo [WARN] Could not detect VRAM via nvidia-smi. Using conservative GPU offload.
) else (
    echo [INFO] Detected GPU VRAM: %VRAM_MB% MB
)

:: ============================================
:: MODEL CONFIG TABLE
:: ============================================
set "GPU_MAX=" & set "GPU_BAL=" & set "GPU_MIN="
set "CTX_MAX=" & set "CTX_BAL=" & set "CTX_MIN="
set "BATCH_MAX=" & set "BATCH_BAL=" & set "BATCH_MIN="
set "THREADS=" & set "SPLIT="

:: MODEL 1 – gpt-oss-20b
if "%MODEL_NUM%"=="1" (
    set "MODEL=%BASE%gpt-oss-20b-MXFP4.gguf"
    set "GPU_MAX=38" & set "GPU_BAL=32" & set "GPU_MIN=24"
    set "CTX_MAX=55000" & set "CTX_BAL=40000" & set "CTX_MIN=30000"
    set "BATCH_MAX=2048" & set "BATCH_BAL=1500" & set "BATCH_MIN=1024"
    set "THREADS=20" & set "SPLIT=row"
)

:: MODEL 2 – phi-4 Q6_K
if "%MODEL_NUM%"=="2" (
    set "MODEL=%BASE%phi-4-Q6_K.gguf"
    set "GPU_MAX=30" & set "GPU_BAL=24" & set "GPU_MIN=18"
    set "CTX_MAX=30000" & set "CTX_BAL=22000" & set "CTX_MIN=15000"
    set "BATCH_MAX=1024" & set "BATCH_BAL=768" & set "BATCH_MIN=512"
    set "THREADS=12" & set "SPLIT=row"
)

:: MODEL 3 – carnice 27B
if "%MODEL_NUM%"=="3" (
    set "MODEL=%BASE%carnice-v2-27b-IQ2_M.gguf"
    set "GPU_MAX=24" & set "GPU_BAL=20" & set "GPU_MIN=14"
    set "CTX_MAX=16384" & set "CTX_BAL=14000" & set "CTX_MIN=12000"
    set "BATCH_MAX=512" & set "BATCH_BAL=384" & set "BATCH_MIN=256"
    set "THREADS=14" & set "SPLIT=layer"
)

:: MODEL 4 – gemma-4 12B
if "%MODEL_NUM%"=="4" (
    set "MODEL=%BASE%gemma-4-12b-it-Q6_K.gguf"
    set "GPU_MAX=32" & set "GPU_BAL=26" & set "GPU_MIN=18"
    set "CTX_MAX=24576" & set "CTX_BAL=20000" & set "CTX_MIN=16000"
    set "BATCH_MAX=768" & set "BATCH_BAL=600" & set "BATCH_MIN=384"
    set "THREADS=12" & set "SPLIT=row"
)

:: MODEL 5 – Qwen3 4B
if "%MODEL_NUM%"=="5" (
    set "MODEL=%BASE%Qwen3-4B-BF16.gguf"
    set "GPU_MAX=99" & set "GPU_BAL=75" & set "GPU_MIN=50"
    set "CTX_MAX=55000" & set "CTX_BAL=40000" & set "CTX_MIN=20000"
    set "BATCH_MAX=2048" & set "BATCH_BAL=1024" & set "BATCH_MIN=512"
    set "THREADS=10" & set "SPLIT=row"
)

:: MODEL 6 – Qwen3.5 9B
if "%MODEL_NUM%"=="6" (
    set "MODEL=%BASE%Qwen3.5-9B-Uncensored-HauhauCS-Aggressive-Q6_K.gguf"
    set "GPU_MAX=99" & set "GPU_BAL=50" & set "GPU_MIN=30"
    set "CTX_MAX=45000" & set "CTX_BAL=30576" & set "CTX_MIN=20576"
    set "BATCH_MAX=1024" & set "BATCH_BAL=768" & set "BATCH_MIN=512"
    set "THREADS=10" & set "SPLIT=row"
)

:: MODEL 7 – glm5.1 distill
if "%MODEL_NUM%"=="7" (
    set "MODEL=%BASE%glm5.1-distill-Q8_0.gguf"
    set "GPU_MAX=28" & set "GPU_BAL=24" & set "GPU_MIN=18"
    set "CTX_MAX=20480" & set "CTX_BAL=18000" & set "CTX_MIN=15000"
    set "BATCH_MAX=768" & set "BATCH_BAL=600" & set "BATCH_MIN=384"
    set "THREADS=12" & set "SPLIT=row"
)

:: MODEL 8 – llama-embed-nemotron-8b
if "%MODEL_NUM%"=="8" (
    set "MODEL=%BASE%llama-embed-nemotron-8b.Q4_K_M.gguf"
    set "GPU_MAX=60" & set "GPU_BAL=45" & set "GPU_MIN=30"
    set "CTX_MAX=16000" & set "CTX_BAL=12000" & set "CTX_MIN=8000"
    set "BATCH_MAX=4096" & set "BATCH_BAL=3072" & set "BATCH_MIN=2048"
    set "THREADS=10" & set "SPLIT=row"
)

if not defined MODEL (
    echo Invalid model number: %MODEL_NUM%
    goto usage
)

:: ============================================
:: VRAM-AWARE GPU OFFLOAD TIERING
:: ============================================
if defined VRAM_MB (
    set "N_GPU_TIER=mid"
    if %VRAM_MB% LSS 10000 set "N_GPU_TIER=low"
    if %VRAM_MB% GEQ 20000 set "N_GPU_TIER=high"

    if /I "%N_GPU_TIER%"=="low" (
        set "GPU_MAX=%GPU_BAL%"
        set "GPU_BAL=%GPU_MIN%"
    )
)

:: ============================================
:: TASK PROFILE SCALING
:: ============================================
set "N_GPU="
set "CTX="
set "BATCH="

if /I "%TASK%"=="large" (
    set "N_GPU=%GPU_MIN%"
    set "CTX=%CTX_MAX%"
    set "BATCH=%BATCH_MIN%"
)

if /I "%TASK%"=="balanced" (
    set "N_GPU=%GPU_BAL%"
    set "CTX=%CTX_BAL%"
    set "BATCH=%BATCH_BAL%"
)

if /I "%TASK%"=="speed" (
    set "N_GPU=%GPU_MAX%"
    set "CTX=%CTX_MIN%"
    set "BATCH=%BATCH_MAX%"
)

if not defined N_GPU (
    echo Invalid task type: %TASK%
    goto usage
)

:: ============================================
:: AUTO-DETECT EMBEDDING MODE
:: ============================================
set "IS_EMBEDDING=0"

for %%X in ("%MODEL%") do (
    echo %%~nxX | findstr /I "embed nemotron embedding" >nul && (
        set "IS_EMBEDDING=1"
    )
)

if %IS_EMBEDDING%==1 (
    set "MODE=embedding"
) else (
    set "MODE=chat"
)

:: ============================================
:: EXECUTION
:: ============================================
echo -----------------------------------------
echo Launching llama-server with:
echo Model      : %MODEL%
echo Mode       : %MODE%
echo Profile    : %TASK%
echo GPU Layers : %N_GPU%
echo Context    : %CTX%
echo Batch      : %BATCH%
echo Threads    : %THREADS%
if defined VRAM_MB echo VRAM       : %VRAM_MB% MB
echo -----------------------------------------

if /I "%MODE%"=="embedding" (
    echo [INFO] Embedding mode enabled.
    llama-server.exe ^
      -m "%MODEL%" ^
      --embedding ^
      --n-gpu-layers %N_GPU% ^
      --ctx-size %CTX% ^
      --threads %THREADS% ^
      --batch-size %BATCH% ^
      --flash-attn auto ^
      --split-mode %SPLIT%
) else (
    echo [INFO] Chat mode enabled.
    llama-server.exe ^
      -m "%MODEL%" ^
      --n-gpu-layers %N_GPU% ^
      --ctx-size %CTX% ^
      --threads %THREADS% ^
      --batch-size %BATCH% ^
      --flash-attn auto ^
      --split-mode %SPLIT%
)

pause
exit /b

:: ============================================
:: USAGE
:: ============================================
:usage
echo.
echo Usage:
echo   llama_server_run.bat --model=1 --tasktype=large
echo   llama_server_run.bat 5 speed
echo.
echo Models:
echo   1 = gpt-oss-20b-MXFP4
echo   2 = phi-4-Q6_K
echo   3 = carnice-v2-27b-IQ2_M
echo   4 = gemma-4-12b-it-Q6_K
echo   5 = Qwen3-4B-BF16
echo   6 = Qwen3.5-9B-Q6_K
echo   7 = glm5.1-distill-Q8_0
echo   8 = llama-embed-nemotron-8b.Q4_K_M   (Embedding)
echo.
echo Task Types:
echo   large     = Max context, smaller batch
echo   balanced  = 75%% context, 75%% batch
echo   speed     = 50%% context, max batch
echo.
pause
exit /b
