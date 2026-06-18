# Compute Layer Runtime Prototype

Local AI runtime control plane for hardware vendors. It wraps optimized inference
backends such as `llama.cpp` and `vLLM` behind a local management UI plus
OpenAI-compatible API endpoints.

This prototype is intentionally dependency-free: Python standard library on the
backend, static HTML/CSS/JS on the frontend.

## Run

```bash
python3 server.py
```

Open:

```text
http://127.0.0.1:8716
```

The control plane is ready when the browser can open the console and the top
right runtime badge shows `stopped` or `running`. The API gateway accepts
generation requests only after a model is started from the Runtime page and the
badge changes to `running`.

## Provider Interfaces

OpenAI-compatible base URL:

```text
http://127.0.0.1:8716/v1
```

Implemented endpoints:

```text
GET  http://127.0.0.1:8716/v1/models
POST http://127.0.0.1:8716/v1/chat/completions
```

Anthropic Messages compatibility is a planned adapter surface:

```text
http://127.0.0.1:8716/anthropic/v1
```

## Test

List locally available models:

```bash
curl http://127.0.0.1:8716/v1/models
```

After starting a model in the Runtime page:

```bash
curl http://127.0.0.1:8716/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"model":"local-model","messages":[{"role":"user","content":"hello"}]}'
```

## Windows EXE Package

Build the Windows package on a Windows machine:

```bat
scripts\build_windows.bat C:\path\to\llamacpp_local_model_run
```

The llama.cpp bundle must contain:

```text
Windows\llama-server.exe
Windows\*.dll
Windows\run_model.bat
```

The output is:

```text
dist\ComputeLayerRuntime\ComputeLayerRuntime.exe
```

Copy the whole `dist\ComputeLayerRuntime` folder to the test Windows machine,
then run:

```bat
ComputeLayerRuntime.exe
```

Open:

```text
http://127.0.0.1:8716
```

Use Runtime to select and start a model. Large `.gguf` model files are not
embedded in the exe; place them on the Windows machine and import their local
path in the Models page.

## What Is Implemented

- Local localhost management UI
- Model inventory CRUD
- Model import validation for path, backend format, and estimated memory fit
- Import model path workflow
- Model download task simulation
- Runtime start/stop/restart by model selection
- Runtime metrics and event log
- Hardware capability detection placeholder
- OpenAI-compatible model list and chat completion mock
- Runtime adapter boundary for replacing mock execution with optimized
  `llama.cpp` / `vLLM` binaries

## Project Structure

```text
server.py          Control plane, API gateway, static file server
data/             SQLite DB and managed runtime state
web/              Local management UI
runtime/          Adapter notes and future backend contracts
```

## Next Integration Point

Replace `RuntimeManager.start()` in `server.py` with real process launches:

- `llama.cpp`: launch your optimized `llama-server`
- `vLLM`: launch your optimized `python -m vllm.entrypoints.openai.api_server`

The UI and API gateway are already shaped around that control boundary.
