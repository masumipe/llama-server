@Echo off&&cd /D %~dp0
Title LLAMA-SERVER_16GB_OPTIMIZED

:: Qwen3.5-9B Optimized for 16GB VRAM + 32GB RAM
:: Focus: Maximum Tokens-per-second with Stability

llama-server.exe ^
  -m "D:\comfyUI\models\LLM\Qwen3.5-9B-Uncensored-HauhauCS-Aggressive-Q6_K.gguf" ^
  --n-gpu-layers 32 ^
  --ctx-size 16000 ^
  --threads 14 ^
  --batch-size 1260 ^
  --flash-attn auto ^
  --split-mode layer

pause
