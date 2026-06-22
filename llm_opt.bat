@Echo off
cls
set /p modelType=Enter model type (1. Uncensored or 2. General): 
set /p serverType=Enter server type (1. Max Ctx, 2. Balanced, or 3. Fast): 

if %modelType% == 1 (
    set modelPath="D:\comfyUI\models\LLM\Qwen3.5-9B-Uncensored-HauhauCS-Aggressive-Q6_K.gguf"
) else (
    set modelPath="D:\comfyUI\models\LLM\Qwen3-4B-Q5_0.gguf"
)

if %serverType% == 1 (
    set params="--n-gpu-layers 32 --ctx-size 20480 --threads 14 --batch-size 768 --flash-attn auto --split-mode layer"
) else if %serverType% == 2 (
    set params="--n-gpu-layers 32 --ctx-size 10240 --threads 14 --batch-size 1024 --flash-attn auto --split-mode layer"
) else if %serverType% == 3 (
    set params="--n-gpu-layers 32 --ctx-size 6144 --threads 16 --batch-size 2048 --flash-attn auto --split-mode layer"
) else (
    echo Invalid server type. Please enter 1, 2, or 3.
    exit /b
)
echo Title LLAMA-SERVER
llama-server.exe ^
  -m %modelPath% ^
  %params%
  
@Echo off&&cd /D %~dp0
Title LLAMA-SERVER
llama-server.exe ^
  -m %modelPath% ^
  %params%

pause
