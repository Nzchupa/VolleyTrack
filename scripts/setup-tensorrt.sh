#!/usr/bin/env bash
# Optional: TensorRT for the "Економний" preset (RTX cards, WSL). About 2-3 GB on disk.
# Kept out of pyproject.toml because its libraries come from NVIDIA's own index.
# start.bat installs it again after a dependency update as long as data/tensorrt.enabled exists.
# DE: Optional: TensorRT für das Preset "Економний". Nicht in pyproject.toml, weil die
# DE: Bibliotheken von NVIDIAs eigenem Index kommen. start.bat installiert es nach einem
# DE: Abhängigkeits-Update erneut, solange data/tensorrt.enabled existiert.
#
# Usage / DE: Aufruf:   ./scripts/setup-tensorrt.sh [--remove]
set -euo pipefail
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MARKER="$REPO/data/tensorrt.enabled"
cd "$REPO/backend"

if [ "${1:-}" = "--remove" ]; then
  rm -f "$MARKER"
  uv pip uninstall tensorrt-cu12 tensorrt-cu12-bindings tensorrt-cu12-libs onnx
  exit 0
fi

# TensorRT 10: version 11 needs another large NVIDIA package for half precision.
# DE: TensorRT 10: Version 11 braucht für halbe Genauigkeit ein weiteres großes Paket.
uv pip install "tensorrt-cu12==10.16.1.11" "onnx>=1.16,<2"
.venv/bin/python - <<'PY'
import tensorrt
import torch

assert torch.cuda.is_available(), "CUDA is not available"
tensorrt.Builder(tensorrt.Logger(tensorrt.Logger.ERROR))
print(f"TensorRT {tensorrt.__version__} works on {torch.cuda.get_device_name(0)}")
PY
mkdir -p "$REPO/data"
touch "$MARKER"
