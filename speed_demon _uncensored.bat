@Echo off&&cd /D %~dp0
Title LLAMA-SERVER_SPEED
:: Focus: Maximum Tokens-per-second
llama-server.exe ^
  -m "D:\\comfyUI\\models\\LLM\\Qwen3.5-9B-Uncensored-HauhauCS-Aggressive-Q6_K.gguf" ^
  --n-gpu-layers 28 ^
  --ctx-size 10192 ^
  --threads 14 ^
  --batch-size 2048 ^
  --flash-attn auto^
  --split-mode layer

pause
