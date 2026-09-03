#!/usr/bin/env bash
# Run one command inside the Slurm resource boundary of one Execution Slot.
# Usage: run_with_lease.sh cpu_cores memory_mb gpu_count node_timeout_seconds command [args...]
#
# srun bounds what a cooperative Candidate may consume. It is not a sandbox for
# hostile code; separate Candidate and Evaluator environments are what keep the
# oracle and its dependencies out of Candidate reach.
set -euo pipefail

cpu_cores="$1"; memory_mb="$2"; gpu_count="$3"; limit="$4"; shift 4
[ "$#" -gt 0 ] || { echo "run_with_lease: no command" >&2; exit 2; }
[ -n "${SLURM_JOB_ID:-}" ] || { echo "run_with_lease: requires a Slurm allocation" >&2; exit 2; }

export HACO_CPU_CORES="$cpu_cores"
export OMP_NUM_THREADS="$cpu_cores"
export MKL_NUM_THREADS="$cpu_cores"
export OPENBLAS_NUM_THREADS="$cpu_cores"

# srun --gres assigns the device; a stale mapping would shadow it.
unset CUDA_VISIBLE_DEVICES

exec timeout "$limit" \
  srun --exclusive --exact --nodes=1 --ntasks=1 \
    "--cpus-per-task=$cpu_cores" "--mem=${memory_mb}M" \
    "--gres=gpu:$gpu_count" --kill-on-bad-exit=1 \
    "$@"
