#!/usr/bin/env python3
"""Small Prometheus exporter for Ollama (Python standard library only).

Every INTERVAL seconds it sends a short prompt to Ollama and measures:
generation speed (tokens/s), total latency, model load time and
prompt processing time. It also reads /api/ps (which models are in RAM).
Metrics are served at http://127.0.0.1:9877/metrics.
"""
import json, os, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

OLLAMA = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
MODELS = os.environ.get("BENCH_MODELS", "qwen3:30b-a3b").split(",")
INTERVAL = int(os.environ.get("BENCH_INTERVAL", "600"))   # seconds
LISTEN = os.environ.get("EXPORTER_LISTEN", "127.0.0.1:9877")
PROMPT = "Explain in two sentences what the Linux kernel is."

state = {"bench": {}, "ps": [], "up": 0}
lock = threading.Lock()

def call(path, body=None, timeout=600):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(OLLAMA + path, data=data,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)

def bench(model):
    t0 = time.time()
    r = call("/api/generate", {
        "model": model, "prompt": PROMPT, "stream": False, "think": False,
        "options": {"num_predict": 96, "temperature": 0},
    })
    wall = time.time() - t0
    ns = 1e9
    ev, evd = r.get("eval_count", 0), r.get("eval_duration", 0)
    pc, pcd = r.get("prompt_eval_count", 0), r.get("prompt_eval_duration", 0)
    return {
        "tokens_per_second": ev / evd * ns if evd else 0,
        "prompt_tokens_per_second": pc / pcd * ns if pcd else 0,
        "total_seconds": r.get("total_duration", 0) / ns,
        "load_seconds": r.get("load_duration", 0) / ns,
        "prompt_eval_seconds": pcd / ns,
        "eval_tokens": ev,
        "wall_seconds": wall,
        "last_success_timestamp": time.time(),
    }

def loop():
    while True:
        for m in MODELS:
            m = m.strip()
            try:
                res = bench(m)
                with lock:
                    state["bench"][m] = res
            except Exception as e:
                print(f"bench {m} failed: {e}", flush=True)
        time.sleep(INTERVAL)

def scrape_ps():
    try:
        ps = call("/api/ps", timeout=5).get("models", [])
        up = 1
    except Exception:
        ps, up = [], 0
    with lock:
        state["ps"], state["up"] = ps, up

def esc(v):
    return str(v).replace("\\", "\\\\").replace('"', '\\"')

def render():
    scrape_ps()
    out = []
    def metric(name, help_, typ, rows):
        out.append(f"# HELP {name} {help_}")
        out.append(f"# TYPE {name} {typ}")
        out.extend(rows)
    with lock:
        metric("ollama_up", "Whether the Ollama API responds (1/0).", "gauge",
               [f"ollama_up {state['up']}"])
        metric("ollama_loaded_models", "Number of models currently loaded in RAM.", "gauge",
               [f"ollama_loaded_models {len(state['ps'])}"])
        metric("ollama_loaded_model_bytes", "Memory used by a loaded model.", "gauge",
               [f'ollama_loaded_model_bytes{{model="{esc(m.get("name"))}"}} {m.get("size", 0)}'
                for m in state["ps"]])
        keys = ["tokens_per_second", "prompt_tokens_per_second", "total_seconds",
                "load_seconds", "prompt_eval_seconds", "eval_tokens", "wall_seconds",
                "last_success_timestamp"]
        for k in keys:
            metric(f"ollama_bench_{k}", f"Benchmark: {k}.", "gauge",
                   [f'ollama_bench_{k}{{model="{esc(m)}"}} {v[k]}'
                    for m, v in state["bench"].items()])
    return ("\n".join(out) + "\n").encode()

class H(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/metrics":
            self.send_response(404); self.end_headers(); return
        body = render()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *a):
        pass

if __name__ == "__main__":
    threading.Thread(target=loop, daemon=True).start()
    host, port = LISTEN.rsplit(":", 1)
    ThreadingHTTPServer((host, int(port)), H).serve_forever()
