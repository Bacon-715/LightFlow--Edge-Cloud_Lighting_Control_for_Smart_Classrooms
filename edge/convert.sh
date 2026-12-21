#!/usr/bin/env bash
# Run inside the prepared Python 3.10 TPU-MLIR environment on x86_64 Linux.
set -euo pipefail
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
root=$(cd "$(dirname "$0")/.." && pwd)
export PYTHONPATH="$root:${PYTHONPATH:-}"
cd "$(realpath "$1")"
test -f lightflow.onnx && test -f checks/check_000.npz || exit 2
if [[ -e lightflow.mlir || -e lightflow_cv181x_int8.cvimodel || -e lightflow_cv181x_bf16.cvimodel ]]; then
    echo 'Use a fresh export directory.' >&2
    exit 2
fi
read -r h w n < <(python3 - <<'PY'
from pathlib import Path
import json, hashlib
m=json.loads(Path("model.json").read_text())
if hashlib.sha256(Path("lightflow.onnx").read_bytes()).hexdigest()!=m["onnx_sha256"]:
    raise ValueError("ONNX mismatch")
frames=json.loads(Path("samples.json").read_text())["frames"]
if len(frames)!=len(list(Path("calibration").glob("*.npz"))) or len(frames)<5:
    raise ValueError("incomplete calibration data")
import numpy as np
for i,row in enumerate(frames):
    with np.load(f"calibration/frame_{i:03d}.npz",allow_pickle=False) as z:
        if hashlib.sha256(z["images"].tobytes()).hexdigest()!=row["sha256"]:
            raise ValueError("calibration mismatch")
print(*m["input"]["shape"][2:],len(frames))
PY
)
model_transform.py --model_name lightflow --model_def lightflow.onnx \
  --input_shapes "[[1,3,$h,$w]]" --test_input checks/check_000.npz \
  --test_result top.npz --mlir lightflow.mlir >transform.log 2>&1
args=(--mlir lightflow.mlir --chip cv181x --test_input lightflow_in_f32.npz --test_reference top.npz)
model_deploy.py "${args[@]}" --quantize BF16 --model lightflow_cv181x_bf16.cvimodel >bf16.log 2>&1
run_calibration.py lightflow.mlir --dataset calibration --input_num "$n" --tune_num 5 -o tuned.table >tune.log 2>&1
model_deploy.py "${args[@]}" --quantize INT8 --calibration_table tuned.table \
  --model lightflow_cv181x_int8.cvimodel >int8.log 2>&1
for model in lightflow_cv181x_{bf16,int8}.cvimodel; do
    python3 -B -m edge.compare "$model" --layout "$root/config/rooms/sample-camera.json" --fixtures
done
sha256sum *.cvimodel
