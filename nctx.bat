llama-server.exe ^
  -m "D:\comfyUI\models\LLM\gemma-4-12b-it-Q6_K.gguf" ^
  --n-gpu-layers 28 ^
  --ctx-size 26000 ^
  --threads 20 ^
  --batch-size 1024 ^
  --flash-attn auto ^
  --split-mode layer ^
  --port 8080
