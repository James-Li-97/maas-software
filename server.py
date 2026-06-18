import json
import os
import platform
import subprocess
import sqlite3
import sys
import time
import uuid
from dataclasses import asdict, dataclass
from http.server import HTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, urlparse


BASE_DIR = Path(__file__).resolve().parent
FROZEN = getattr(sys, "frozen", False)
RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", BASE_DIR))
APP_DIR = Path(sys.executable).resolve().parent if FROZEN else BASE_DIR
WEB_DIR = RESOURCE_DIR / "web"
DATA_DIR = APP_DIR / "data"
DB_PATH = DATA_DIR / "runtime.db"
PACKAGED_LLAMACPP_DIR = RESOURCE_DIR / "llamacpp"
DESKTOP_LLAMACPP_DIR = Path("/Users/lijb0/Desktop/六联/llamacpp_脚本/llamacpp_local_model_run")
LLAMACPP_BUNDLE_DIR = PACKAGED_LLAMACPP_DIR if PACKAGED_LLAMACPP_DIR.exists() else DESKTOP_LLAMACPP_DIR
LLAMACPP_WINDOWS_DIR = LLAMACPP_BUNDLE_DIR / "Windows"
LLAMACPP_WINDOWS_SERVER = LLAMACPP_WINDOWS_DIR / "llama-server.exe"
LLAMACPP_RUN_SCRIPT = LLAMACPP_WINDOWS_DIR / "run_model.bat"

LLAMACPP_SCRIPT_DEFAULTS = {
    "model": r"C:\Users\user\Desktop\model\Qwen3.5-35B-A3B-Q8_0.gguf",
    "ctx_size": 200000,
    "n_gpu_layers": 99,
    "batch_size": 1024,
    "ubatch_size": 512,
    "cache_reuse": 256,
    "host": "0.0.0.0",
    "port": 8080,
    "extra_args": ["--no-mmproj-offload", "--no-mmap", "--verbose-prompt"],
}


def now_ms():
    return int(time.time() * 1000)


def json_response(handler, payload, status=200):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(body)


def read_json(handler):
    length = int(handler.headers.get("Content-Length", "0"))
    if length <= 0:
        return {}
    raw = handler.rfile.read(length)
    return json.loads(raw.decode("utf-8"))


@dataclass
class RuntimeState:
    status: str = "stopped"
    model_id: str | None = None
    backend: str | None = None
    pid: int | None = None
    started_at: int | None = None
    tokens_per_second: float = 0.0
    first_token_ms: int = 0
    memory_gb: float = 0.0
    requests: int = 0


class Store:
    def __init__(self, path):
        DATA_DIR.mkdir(exist_ok=True)
        self.path = path
        self.init()

    def conn(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def init(self):
        with self.conn() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS models (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    source TEXT NOT NULL,
                    path TEXT NOT NULL,
                    backend TEXT NOT NULL,
                    quantization TEXT NOT NULL,
                    size_gb REAL NOT NULL,
                    context INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS events (
                    id TEXT PRIMARY KEY,
                    ts INTEGER NOT NULL,
                    level TEXT NOT NULL,
                    message TEXT NOT NULL
                )
                """
            )
            count = conn.execute("SELECT COUNT(*) AS count FROM models").fetchone()["count"]
            if count == 0:
                self.create_model(
                    {
                        "name": "Qwen2.5-7B-Instruct-GGUF",
                        "source": "catalog",
                        "path": "models/qwen2.5-7b-instruct-q4_k_m.gguf",
                        "backend": "llamacpp",
                        "quantization": "Q4_K_M",
                        "size_gb": 4.7,
                        "context": 32768,
                        "status": "ready",
                    }
                )
                self.create_model(
                    {
                        "name": "Llama-3.1-8B-Instruct",
                        "source": "catalog",
                        "path": "models/llama-3.1-8b-instruct",
                        "backend": "vllm",
                        "quantization": "FP16",
                        "size_gb": 16.2,
                        "context": 131072,
                        "status": "not_downloaded",
                    }
                )
                self.add_event("info", "Initialized model catalog")
            bundle_name = "Qwen3.5-35B-A3B-Q8_0 via 六联 llama.cpp"
            existing = conn.execute("SELECT id FROM models WHERE name=?", (bundle_name,)).fetchone()
            if not existing:
                self.create_model(
                    {
                        "name": bundle_name,
                        "source": "local-script",
                        "path": LLAMACPP_SCRIPT_DEFAULTS["model"],
                        "backend": "llamacpp-script",
                        "quantization": "Q8_0",
                        "size_gb": 35.0,
                        "context": LLAMACPP_SCRIPT_DEFAULTS["ctx_size"],
                        "status": "ready",
                    }
                )
                self.add_event("info", "Registered 六联 llama.cpp script bundle")
            conn.execute("UPDATE models SET status='ready', updated_at=? WHERE status='running'", (now_ms(),))

    def create_model(self, data):
        model_id = data.get("id") or f"mdl_{uuid.uuid4().hex[:12]}"
        ts = now_ms()
        with self.conn() as conn:
            conn.execute(
                """
                INSERT INTO models
                (id, name, source, path, backend, quantization, size_gb, context, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    model_id,
                    data["name"].strip(),
                    data.get("source", "manual"),
                    data.get("path", "").strip(),
                    data.get("backend", "llamacpp"),
                    data.get("quantization", "unknown"),
                    float(data.get("size_gb", 0)),
                    int(data.get("context", 4096)),
                    data.get("status", "ready"),
                    ts,
                    ts,
                ),
            )
        return self.get_model(model_id)

    def update_model(self, model_id, data):
        current = self.get_model(model_id)
        if not current:
            return None
        merged = {**current, **data, "updated_at": now_ms()}
        with self.conn() as conn:
            conn.execute(
                """
                UPDATE models
                SET name=?, source=?, path=?, backend=?, quantization=?, size_gb=?, context=?, status=?, updated_at=?
                WHERE id=?
                """,
                (
                    merged["name"].strip(),
                    merged["source"],
                    merged["path"].strip(),
                    merged["backend"],
                    merged["quantization"],
                    float(merged["size_gb"]),
                    int(merged["context"]),
                    merged["status"],
                    merged["updated_at"],
                    model_id,
                ),
            )
        return self.get_model(model_id)

    def delete_model(self, model_id):
        with self.conn() as conn:
            cursor = conn.execute("DELETE FROM models WHERE id=?", (model_id,))
            return cursor.rowcount > 0

    def get_model(self, model_id):
        with self.conn() as conn:
            row = conn.execute("SELECT * FROM models WHERE id=?", (model_id,)).fetchone()
        return dict(row) if row else None

    def list_models(self):
        with self.conn() as conn:
            rows = conn.execute("SELECT * FROM models ORDER BY updated_at DESC").fetchall()
        return [dict(row) for row in rows]

    def add_event(self, level, message):
        with self.conn() as conn:
            conn.execute(
                "INSERT INTO events (id, ts, level, message) VALUES (?, ?, ?, ?)",
                (f"evt_{uuid.uuid4().hex[:12]}", now_ms(), level, message),
            )

    def list_events(self, limit=80):
        with self.conn() as conn:
            rows = conn.execute(
                "SELECT * FROM events ORDER BY ts DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(row) for row in rows]


class RuntimeManager:
    def __init__(self, store):
        self.store = store
        self.state = RuntimeState()
        self.process = None

    def start(self, model_id, backend=None):
        model = self.store.get_model(model_id)
        if not model:
            raise ValueError("Model not found")
        if model["status"] not in ("ready", "running"):
            raise ValueError("Model is not ready")
        selected_backend = backend or model["backend"]
        pid = os.getpid()
        if selected_backend in ("llamacpp", "llamacpp-script"):
            pid = self.start_llamacpp_script(model)
        self.state = RuntimeState(
            status="running",
            model_id=model_id,
            backend=selected_backend,
            pid=pid,
            started_at=now_ms(),
            tokens_per_second=64.8 if selected_backend in ("llamacpp", "llamacpp-script") else 141.2,
            first_token_ms=420 if selected_backend in ("llamacpp", "llamacpp-script") else 190,
            memory_gb=max(1.0, float(model["size_gb"]) * 1.18),
            requests=self.state.requests,
        )
        self.store.update_model(model_id, {"status": "running", "backend": selected_backend})
        self.store.add_event("info", f"Started {model['name']} on {selected_backend}")
        return asdict(self.state)

    def start_llamacpp_script(self, model):
        if platform.system().lower() != "windows":
            raise ValueError("The bundled llama.cpp runtime is Windows-only and cannot run on this host")
        if not LLAMACPP_WINDOWS_SERVER.exists():
            raise ValueError("llama-server.exe was not found in the bundled runtime")
        model_path = model["path"] or LLAMACPP_SCRIPT_DEFAULTS["model"]
        command = [
            str(LLAMACPP_WINDOWS_SERVER),
            "--model",
            model_path,
            "--no-mmproj-offload",
            "--ctx-size",
            str(LLAMACPP_SCRIPT_DEFAULTS["ctx_size"]),
            "--n-gpu-layers",
            str(LLAMACPP_SCRIPT_DEFAULTS["n_gpu_layers"]),
            "--batch-size",
            str(LLAMACPP_SCRIPT_DEFAULTS["batch_size"]),
            "--ubatch-size",
            str(LLAMACPP_SCRIPT_DEFAULTS["ubatch_size"]),
            "--no-mmap",
            "--cache-reuse",
            str(LLAMACPP_SCRIPT_DEFAULTS["cache_reuse"]),
            "--host",
            LLAMACPP_SCRIPT_DEFAULTS["host"],
            "--port",
            str(LLAMACPP_SCRIPT_DEFAULTS["port"]),
            "--verbose-prompt",
        ]
        self.process = subprocess.Popen(command, cwd=str(LLAMACPP_WINDOWS_DIR))
        return self.process.pid

    def stop(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                self.process.kill()
        self.process = None
        if self.state.model_id:
            model = self.store.get_model(self.state.model_id)
            if model:
                self.store.update_model(self.state.model_id, {"status": "ready"})
                self.store.add_event("info", f"Stopped {model['name']}")
        self.state = RuntimeState(requests=self.state.requests)
        return asdict(self.state)

    def metrics(self):
        state = asdict(self.state)
        if self.state.status == "running":
            state["uptime_seconds"] = max(0, int((now_ms() - self.state.started_at) / 1000))
            state["queue_depth"] = 0
        else:
            state["uptime_seconds"] = 0
            state["queue_depth"] = 0
        return state

    def complete_chat(self, payload):
        self.state.requests += 1
        model_name = payload.get("model") or "local-model"
        messages = payload.get("messages", [])
        last = next((m.get("content", "") for m in reversed(messages) if m.get("role") == "user"), "")
        content = (
            "This prototype gateway is online. "
            "Replace RuntimeManager.complete_chat with a call to your optimized backend. "
            f"Received: {last[:180]}"
        )
        return {
            "id": f"chatcmpl_{uuid.uuid4().hex[:16]}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": model_name,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": content},
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": max(1, len(json.dumps(messages)) // 4),
                "completion_tokens": len(content) // 4,
                "total_tokens": max(1, len(json.dumps(messages)) // 4) + len(content) // 4,
            },
        }


store = Store(DB_PATH)
runtime = RuntimeManager(store)


def hardware_profile():
    machine = platform.machine()
    cpu = platform.processor() or machine
    return {
        "host": platform.node() or "localhost",
        "os": platform.platform(),
        "arch": machine,
        "cpu": cpu,
        "accelerators": [
            {
                "name": "Optimized GPU Runtime Slot",
                "type": "gpu",
                "status": "adapter_pending",
                "memory_gb": 24,
                "recommended_backend": "vllm",
            },
            {
                "name": "CPU Fallback",
                "type": "cpu",
                "status": "available",
                "memory_gb": 0,
                "recommended_backend": "llamacpp",
            },
        ],
        "backend_builds": [
            {
                "id": "llamacpp",
                "name": "Optimized llama.cpp",
                "features": ["GGUF", "quantized", "cpu-fallback", "vendor-build"],
            },
            backend_bundle_profile(),
            {
                "id": "vllm",
                "name": "Optimized vLLM",
                "features": ["OpenAI server", "paged-attention", "multi-gpu-ready", "vendor-build"],
            },
        ],
    }


def validate_model_compatibility(data):
    backend = data.get("backend") or "llamacpp"
    path = str(data.get("path") or "").strip()
    size_gb = float(data.get("size_gb") or 0)
    messages = []
    level = "ok"

    if backend in ("llamacpp", "llamacpp-script") and path and not path.lower().endswith(".gguf"):
        level = "error"
        messages.append("llama.cpp backends require a GGUF model file.")
    if backend == "vllm" and path.lower().endswith(".gguf"):
        level = "error"
        messages.append("vLLM expects a Hugging Face style model directory, not a GGUF file.")

    looks_remote_or_windows = ":\\" in path or path.startswith(("hf://", "modelscope://"))
    if path.startswith("/") and not Path(path).exists():
        level = "warn" if level == "ok" else level
        messages.append("Local path is not present on this host yet.")
    elif path and not looks_remote_or_windows and not path.startswith("/") and not Path(BASE_DIR / path).exists():
        level = "warn" if level == "ok" else level
        messages.append("Relative model path is not present under the project directory.")

    accelerator_memory = max(
        (item.get("memory_gb", 0) for item in hardware_profile()["accelerators"]),
        default=0,
    )
    estimated_memory = max(1.0, size_gb * 1.18)
    if backend == "vllm" and accelerator_memory and estimated_memory > accelerator_memory:
        level = "error"
        messages.append(
            f"Estimated runtime memory {estimated_memory:.1f} GB exceeds detected accelerator memory {accelerator_memory:.1f} GB."
        )

    return {
        "level": level,
        "messages": messages or ["Model metadata looks compatible with the selected backend."],
        "estimated_memory_gb": round(estimated_memory, 1),
    }


def backend_bundle_profile():
    windows = platform.system().lower() == "windows"
    return {
        "id": "llamacpp-script",
        "name": "六联 llama.cpp Windows Bundle",
        "path": str(LLAMACPP_BUNDLE_DIR),
        "server": str(LLAMACPP_WINDOWS_SERVER),
        "script": str(LLAMACPP_RUN_SCRIPT),
        "available": bool(windows and LLAMACPP_WINDOWS_SERVER.exists()),
        "status": "available" if windows and LLAMACPP_WINDOWS_SERVER.exists() else "detected_windows_only",
        "defaults": LLAMACPP_SCRIPT_DEFAULTS,
        "features": ["llama-server.exe", "Vulkan DLLs", "ctx 200000", "gpu layers 99"],
    }


class AppHandler(SimpleHTTPRequestHandler):
    def translate_path(self, path):
        parsed = urlparse(path)
        clean = parsed.path
        if clean == "/":
            clean = "/index.html"
        return str(WEB_DIR / clean.lstrip("/"))

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/api/models":
            json_response(self, {"models": store.list_models()})
            return
        if path.startswith("/api/models/"):
            model = store.get_model(path.rsplit("/", 1)[-1])
            json_response(self, {"model": model} if model else {"error": "Not found"}, 200 if model else 404)
            return
        if path == "/api/runtime":
            json_response(self, {"runtime": runtime.metrics()})
            return
        if path == "/api/hardware":
            json_response(self, {"hardware": hardware_profile()})
            return
        if path == "/api/backends":
            json_response(self, {"backends": hardware_profile()["backend_builds"]})
            return
        if path == "/api/events":
            query = parse_qs(parsed.query)
            limit = int(query.get("limit", ["80"])[0])
            json_response(self, {"events": store.list_events(limit)})
            return
        if path == "/v1/models":
            models = [
                {"id": item["name"], "object": "model", "owned_by": "local-compute-layer"}
                for item in store.list_models()
                if item["status"] in ("ready", "running")
            ]
            json_response(self, {"object": "list", "data": models})
            return
        return super().do_GET()

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            payload = read_json(self)
        except json.JSONDecodeError:
            json_response(self, {"error": "Invalid JSON"}, 400)
            return

        try:
            if path == "/api/models":
                fields = validate_model_payload(payload)
                validation = validate_model_compatibility(fields)
                if validation["level"] == "error":
                    fields["status"] = "incompatible"
                model = store.create_model(fields)
                store.add_event("info", f"Imported model {model['name']}")
                if validation["level"] != "ok":
                    store.add_event("warn", f"Validation for {model['name']}: {'; '.join(validation['messages'])}")
                json_response(self, {"model": model, "validation": validation}, 201)
                return
            if path == "/api/models/validate":
                fields = validate_model_payload(payload)
                json_response(self, {"validation": validate_model_compatibility(fields)})
                return
            if path.startswith("/api/models/") and path.endswith("/download"):
                model_id = path.split("/")[-2]
                model = store.get_model(model_id)
                if not model:
                    json_response(self, {"error": "Not found"}, 404)
                    return
                model = store.update_model(model_id, {"status": "ready"})
                store.add_event("info", f"Downloaded {model['name']} from configured catalog")
                json_response(self, {"model": model})
                return
            if path == "/api/runtime/start":
                state = runtime.start(payload.get("model_id"), payload.get("backend"))
                json_response(self, {"runtime": state})
                return
            if path == "/api/runtime/stop":
                state = runtime.stop()
                json_response(self, {"runtime": state})
                return
            if path == "/v1/chat/completions":
                if runtime.state.status != "running":
                    json_response(self, {"error": {"message": "No model is running", "type": "runtime_error"}}, 503)
                    return
                json_response(self, runtime.complete_chat(payload))
                return
        except ValueError as exc:
            json_response(self, {"error": str(exc)}, 400)
            return

        json_response(self, {"error": "Not found"}, 404)

    def do_PUT(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if not path.startswith("/api/models/"):
            json_response(self, {"error": "Not found"}, 404)
            return
        try:
            payload = read_json(self)
            model_id = path.rsplit("/", 1)[-1]
            model = store.update_model(model_id, validate_model_payload(payload, partial=True))
        except json.JSONDecodeError:
            json_response(self, {"error": "Invalid JSON"}, 400)
            return
        except ValueError as exc:
            json_response(self, {"error": str(exc)}, 400)
            return
        if not model:
            json_response(self, {"error": "Not found"}, 404)
            return
        store.add_event("info", f"Updated model {model['name']}")
        json_response(self, {"model": model})

    def do_DELETE(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if not path.startswith("/api/models/"):
            json_response(self, {"error": "Not found"}, 404)
            return
        model_id = path.rsplit("/", 1)[-1]
        if runtime.state.model_id == model_id and runtime.state.status == "running":
            json_response(self, {"error": "Stop runtime before deleting this model"}, 409)
            return
        model = store.get_model(model_id)
        if not store.delete_model(model_id):
            json_response(self, {"error": "Not found"}, 404)
            return
        store.add_event("warn", f"Deleted model {model['name']}")
        json_response(self, {"ok": True})


def validate_model_payload(payload, partial=False):
    fields = {}
    required = ["name", "path"] if not partial else []
    for key in required:
        if not str(payload.get(key, "")).strip():
            raise ValueError(f"{key} is required")
    allowed = {
        "name",
        "source",
        "path",
        "backend",
        "quantization",
        "size_gb",
        "context",
        "status",
    }
    for key, value in payload.items():
        if key in allowed:
            fields[key] = value
    if "backend" in fields and fields["backend"] not in ("llamacpp", "llamacpp-script", "vllm"):
        raise ValueError("backend must be llamacpp, llamacpp-script, or vllm")
    if "name" in fields:
        fields["name"] = str(fields["name"]).strip()
    if "path" in fields:
        fields["path"] = str(fields["path"]).strip()
    return fields


def run():
    WEB_DIR.mkdir(exist_ok=True)
    server = HTTPServer(("127.0.0.1", 8716), AppHandler)
    print("Compute Layer Runtime running at http://127.0.0.1:8716")
    server.serve_forever()


if __name__ == "__main__":
    run()
