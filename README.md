# AgentOS

AgentOS is a local-first desktop and Android automation system. It combines the
local Epsilon text engine, screenshot-based navigation, Windows/Android
executors, task planning, and local memory.

## Why vision was failing

The previous vision path sent every screenshot to OpenRouter free models. Those
models can return HTTP 429 rate-limit responses, which caused navigation to
retry until the maximum step count was reached. A failed vision request must
not be treated as a successful click, so the current code returns an explicit
failure when no vision provider is available.

## Current vision architecture

```text
Screenshot
   |
   v
AgentOS VisionClient
   |
   +--> Local Ollama VLM (default, no cloud calls)
   |       model: llava:latest
   |
   +--> OpenRouter (optional, disabled by default)
```

Epsilon remains the local AgentOS server for planning, intent, and text
generation. Its bundled GGUF files are text models and cannot inspect pixels by
themselves, so image understanding is provided by a local multimodal model
served by Ollama. This keeps screenshots off the network while using Epsilon as
the local coordination layer.

## Setup

1. Run the initializer:

   ```powershell
   python initialize.py --install-ollama
   ```

   This installs `requirements.txt`, creates runtime directories, installs
   Ollama through `winget` when needed, and pulls the configured local vision
   model. Omit `--install-ollama` if Ollama is already installed.

2. If you are setting up from a fresh clone, copy the Epsilon runtime assets
   into the paths reported by `initialize.py`:

   - `core/bin/llama-server`
   - `core/models/fast/model.gguf`
   - `core/models/balanced/model.gguf`
   - `core/models/deep/model.gguf`

   These files are intentionally excluded from Git because they are large
   binary artifacts (the balanced and deep files are several GB each).

3. Verify the local vision model:

   ```powershell
   ollama pull llava:latest
   ollama list
   ```

   The model name in `config.yaml` must exactly match a name shown by
   `ollama list`. Other Ollama vision models can be used by changing
   `local_vision.model`.

4. Start the Epsilon server in one terminal:

   ```powershell
   python -m brain.epsilon_server
   ```

5. Run AgentOS in another terminal:

   ```powershell
   python main.py "Open YouTube and play Bulleya song"
   ```

## Configuration

The relevant settings are in `config.yaml`:

```yaml
local_vision:
  enabled: true
  base_url: "http://127.0.0.1:11434"
  model: "llava:latest"
  allow_cloud_fallback: false
```

- `enabled`: enables the local VLM integration.
- `base_url`: Ollama's HTTP endpoint.
- `model`: the installed Ollama multimodal model.
- `allow_cloud_fallback`: set to `true` only when OpenRouter fallback is
  desired and an `OPENROUTER_API_KEY` environment variable is available.

The OpenRouter key is intentionally not stored in this repository. If cloud
fallback is enabled, set it for the current PowerShell session:

```powershell
$env:OPENROUTER_API_KEY = "your-key-here"
```

## GPU and performance notes

Running a local VLM still uses GPU memory when Ollama offloads model layers to
the GPU; it does not eliminate GPU usage. To reduce VRAM pressure, use a
smaller quantized vision model, close other GPU-heavy applications, or let
Ollama use CPU execution according to its platform settings. Epsilon's own
model manager already limits its text-model tiers and unloads idle models.

For stable automation, keep the screenshot model loaded and avoid launching
multiple concurrent vision requests. The client caches local availability
checks and uses a 10x10 overlay to improve coordinate grounding.

## Troubleshooting

Check the local VLM directly:

```powershell
ollama list
Invoke-WebRequest http://127.0.0.1:11434/api/tags
```

Expected AgentOS logs include:

```text
[Vision] Local model llava:latest returned a response
```

If you see `Local vision model unavailable and cloud fallback is disabled`,
start Ollama, pull the configured model, and verify that `local_vision.model`
matches `ollama list`. If you see `All configured vision providers failed`,
inspect the local model output and screenshot path before retrying the task.

## Project layout

- `brain/epsilon_server.py`: local Epsilon FastAPI server.
- `brain/epsilon_client.py`: client for local Epsilon text and vision routes.
- `brain/vision.py`: local-first screenshot analysis and coordinate mapping.
- `engine/local_vlm.py`: Ollama multimodal model adapter.
- `executors/`: Windows and Android automation backends.
- `orchestrator/`: planning and task-graph execution.
- `memory/`: SQLite and embedding-backed episodic memory.
- `config.yaml`: local model, server, storage, and vision settings.

## Validation

Run the non-network vision checks with:

```powershell
python test_vision.py
python -m py_compile brain\vision.py engine\local_vlm.py brain\epsilon_server.py
```

`test_vision.py` validates image overlay generation and coordinate conversion;
it does not require an OpenRouter key or a running Ollama server.
