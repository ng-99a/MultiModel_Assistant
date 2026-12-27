#!/bin/sh
set -eu

model="${LOYAL_MODEL_FILE:-$HOME/models/loyal-6gb/loyal-6gb.gguf}"
server="${LOYAL_LLAMA_SERVER:-$HOME/src/llama.cpp-loyal/build/bin/llama-server}"
context="${LOYAL_CTX_SIZE:-4096}"
gpu_layers="${LOYAL_GPU_LAYERS:-99}"

if [ ! -x "$server" ]; then
    printf 'llama-server not found: %s\n' "$server" >&2
    exit 1
fi
if [ ! -f "$model" ]; then
    printf 'Loyal 6GB model not found: %s\n' "$model" >&2
    exit 1
fi

exec "$server" \
    --model "$model" \
    --alias loyal \
    --ctx-size "$context" \
    --gpu-layers "$gpu_layers" \
    --flash-attn on \
    --jinja \
    --reasoning-format deepseek \
    --temp 1.0 \
    --top-p 0.95 \
    --top-k 20 \
    --min-p 0 \
    --presence-penalty 1.5 \
    --host 127.0.0.1 \
    --port 8080
