"""Launch the 3 model services + the orchestrator as local subprocesses.

Each child inherits OTEL_EXPORTER_OTLP_ENDPOINT from this shell and gets its
own OTEL_SERVICE_NAME / MODEL_NAME / MODEL_PATH / PORT. Ctrl+C stops them all.

Run after training:  python run_all.py
"""
import os
import subprocess
import sys
import time

from common import MODELS, ORCHESTRATOR_PORT, model_path

PY = sys.executable
HERE = os.path.dirname(os.path.abspath(__file__))
procs = []


def spawn(script: str, env_extra: dict):
    env = os.environ.copy()
    env.update(env_extra)
    procs.append(subprocess.Popen([PY, os.path.join(HERE, script)], env=env, cwd=HERE))


def main():
    missing = [name for name in MODELS if not os.path.exists(model_path(name))]
    if missing:
        raise SystemExit(f"Missing model files for {missing}. Run 'python train.py' first.")

    for name, cfg in MODELS.items():
        spawn("model_service.py", {
            "OTEL_SERVICE_NAME": f"model-{name}",
            "MODEL_NAME": name,
            "MODEL_PATH": model_path(name),
            "PORT": str(cfg["port"]),
        })
        print(f"  started model-{name} on :{cfg['port']}")

    time.sleep(1.5)  # let the model services bind before the orchestrator starts

    spawn("orchestrator.py", {"OTEL_SERVICE_NAME": "orchestrator"})
    print(f"  started orchestrator on :{ORCHESTRATOR_PORT}")
    print(f"\nAll services running. POST transactions to "
          f"http://127.0.0.1:{ORCHESTRATOR_PORT}/score   (Ctrl+C to stop)\n")

    try:
        while True:
            time.sleep(1)
            for p in procs:
                if p.poll() is not None:
                    raise SystemExit(f"A service exited early (pid {p.pid}). Stopping the rest.")
    except KeyboardInterrupt:
        print("\nStopping services...")
    finally:
        for p in procs:
            try:
                p.terminate()
            except Exception:
                pass


if __name__ == "__main__":
    main()
