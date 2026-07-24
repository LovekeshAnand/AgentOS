# AgentOS

AgentOS is a local-first automation platform for controlling a Windows desktop
and Android devices from natural-language requests. It combines local language
models, local screenshot understanding, task planning, platform executors,
memory, safeguards, and optional cloud integrations.

The project is designed around one principle: ordinary planning and computer
interaction should work locally. Cloud APIs are optional integrations, not a
requirement for the main Epsilon workflow.

## Contents

- [Capabilities](#capabilities)
- [Architecture](#architecture)
- [End-to-end execution](#end-to-end-execution)
- [Epsilon local brain](#epsilon-local-brain)
- [Vision subsystem](#vision-subsystem)
- [Planning and task graphs](#planning-and-task-graphs)
- [Platform automation](#platform-automation)
- [Memory and credentials](#memory-and-credentials)
- [Installation](#installation)
- [Configuration](#configuration)
- [Running AgentOS](#running-agentos)
- [Testing and validation](#testing-and-validation)
- [Security and privacy](#security-and-privacy)
- [Repository layout](#repository-layout)
- [Limitations and future work](#limitations-and-future-work)

## Capabilities

AgentOS currently contains components for:

- Natural-language task intake through `main.py`.
- Local task planning through the Epsilon text engine.
- DAG-based task execution with dependencies and confirmation checkpoints.
- Windows application launch, keyboard input, mouse input, screenshots, and
  browser automation.
- Android automation through ADB, XML UI parsing, and visual fallback.
- Screenshot analysis and coordinate grounding through an Epsilon-served local
  multimodal GGUF.
- OpenCV-based UI detection and adaptive element detection.
- SQLite episodic memory with sentence-transformer embeddings.
- Credential storage through Windows Credential Manager with a local fallback.
- Optional speech, GUI, monitoring, workflow memory, and multi-agent modules.

## Architecture

The primary runtime starts in `main.py`. It loads `config.yaml`, creates the
local Epsilon client and vision client, initializes Windows and Android
navigators, asks the planner for a task graph, and executes the graph.

```mermaid
flowchart TD
    User[User request] --> Main[main.py]
    Main --> Config[config.yaml]
    Main --> Planner[orchestrator/planner.py]
    Main --> EpsilonClient[brain/epsilon_client.py]
    Main --> Vision[brain/vision.py]
    Main --> Windows[WindowsNavigator]
    Main --> Android[AndroidNavigator]
    Main --> Memory[memory/ SQLite + embeddings]

    EpsilonClient --> Epsilon[Local Epsilon FastAPI server]
    Epsilon --> Manager[TieredModelManager]
    Manager --> Fast[Fast GGUF]
    Manager --> Balanced[Balanced GGUF]
    Manager --> Deep[Deep GGUF]

    Vision --> EpsilonVision[Epsilon vision endpoint]
    EpsilonVision --> LlamaVision[llama-server + multimodal GGUF]
    Vision -. optional .-> OpenRouter[OpenRouter vision API]

    Planner --> Graph[Task graph]
    Graph --> Windows
    Graph --> Android
    Windows --> Desktop[Windows desktop]
    Android --> Device[Android device via ADB]
```

### Main runtime layers

| Layer | Responsibility | Main modules |
| --- | --- | --- |
| Entry point | Loads configuration and runs a user request | `main.py` |
| Brain | Local text generation and vision services | `brain/` |
| Planner | Converts goals into executable DAGs | `orchestrator/planner.py` |
| Executor | Runs graph steps and handles dependencies | `orchestrator/task_graph.py` |
| Navigation | Screenshot/coordinate/action loop | `executors/` |
| Computer vision | OpenCV and local VLM detection | `engine/cv_ui_integration.py`, `engine/local_vlm.py` |
| Memory | Episodes, preferences, embeddings, workflows | `memory/`, `engine/*memory*.py` |
| Safety | Permissions, confirmations, credential resolution | `credentials/`, `secrets/`, `orchestrator/checklist.py` |

## End-to-end execution

The normal request path is:

```mermaid
sequenceDiagram
    participant U as User
    participant M as main.py
    participant P as Planner
    participant E as Epsilon
    participant G as TaskGraphExecutor
    participant N as Navigator
    participant V as Local Vision
    participant OS as Windows/Android

    U->>M: Natural-language goal
    M->>P: Expand and plan goal
    P->>E: Local text completion
    E-->>P: JSON task graph
    P-->>M: Goals and steps
    M->>G: Execute graph
    G->>N: Platform action
    N->>OS: Screenshot or UI action
    OS-->>N: Current screen
    N->>V: Analyze screenshot if needed
    V-->>N: Action, element, or coordinates
    N->>OS: Click, type, scroll, or keypress
    G-->>M: Step result
    M->>E: Optional local reflection
    M-->>U: Session summary
```

A visual step normally follows this loop:

1. Capture the current screen.
2. Add a labeled 10x10 coordinate grid for grounding.
3. Ask the local VLM what is visible or where an element is located.
4. Parse the response into an action or pixel coordinates.
5. Clamp unsafe coordinates away from the Windows taskbar.
6. Execute the action through the platform navigator.
7. Capture the next screen and continue until success, failure, or the step
   limit is reached.

If no vision provider is available, AgentOS returns an explicit failure. It no
longer treats a guessed coordinate as a successful click.

## Epsilon local brain

Epsilon is the local model service used by AgentOS for text generation. It is a
small FastAPI wrapper around `TieredModelManager`, which launches and manages
local `llama-server` processes backed by GGUF model files.

Epsilon is responsible for:

- Goal expansion.
- Task graph planning.
- Intent classification and structured responses.
- Reflection after completed tasks.
- Text generation through a tier selected by the caller or router.
- Exposing local HTTP endpoints to the rest of AgentOS.

Epsilon is not itself a pixel-aware model. The bundled GGUFs are text models.
Screenshot understanding is provided by the separate local multimodal VLM
described in [Vision subsystem](#vision-subsystem).

### Epsilon architecture

```mermaid
flowchart LR
    Client["main.py / EpsilonClient"] --> API["FastAPI on 127.0.0.1:8085"]
    API --> Generate["/generate"]
    API --> Status["/status"]
    API --> Analyze["/vision/analyze"]
    API --> Coords["/vision/coords"]

    Generate --> Manager[TieredModelManager]
    Manager --> Guard[VRAM guard + task lock]
    Guard --> Fast[Fast tier :8088]
    Guard --> Balanced[Balanced tier :8089]
    Guard --> Deep[Deep tier :8090]
    Fast --> Llama1[llama-server + fast/model.gguf]
    Balanced --> Llama2[llama-server + balanced/model.gguf]
    Deep --> Llama3[llama-server + deep/model.gguf]

    Analyze --> Vision[VisionClient]
    Coords --> Vision
    Vision --> Local[Epsilon llama-server vision endpoint]
```

### Epsilon files

- `brain/epsilon_server.py`: FastAPI application, request schemas, lifecycle,
  status, text, and vision routes.
- `brain/epsilon_client.py`: asynchronous client used by the planner and other
  local components.
- `brain/model_manager.py`: starts, stops, switches, and monitors local model
  tiers; enforces the VRAM budget and idle cleanup.
- `brain/model.py`: lower-level model-server wrapper.
- `brain/router.py`: chooses a tier based on request characteristics and
  explicit tier overrides.
- `brain/prompts.py`: system prompts and structured planning instructions.

### Epsilon HTTP API

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/status` | Reports server and model-manager state. |
| `POST` | `/generate` | Generates text from a prompt and selected tier. |
| `POST` | `/vision/analyze` | Analyzes an image through the configured vision client. |
| `POST` | `/vision/coords` | Finds a described UI element and returns coordinates. |

Example text request:

```powershell
$body = @{ prompt = "Return a short greeting"; tier = "fast"; max_tokens = 64 } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8085/generate -Body $body -ContentType "application/json"
```

### Epsilon model tiers

The current configuration defines three tiers:

| Tier | Port | GPU layers | Context | Intended use |
| --- | ---: | ---: | ---: | --- |
| `fast` | `8088` | `99` | `2048` | Planning, short structured responses, intent |
| `balanced` | `8089` | `16` | `4096` | More difficult local generation |
| `deep` | `8090` | `0` | `4096` | CPU-oriented deep reasoning |

The manager currently uses a 4 GB total VRAM budget, keeps a 200 MB safety
buffer, and treats 3,896 MB as usable. It serializes model lifecycle changes,
prevents idle eviction during active requests, and unloads idle tiers after the
configured timeout.

The `core/models` files and `core/bin` runtime are deliberately excluded from
Git. The balanced and deep GGUF files are several GB each. A fresh clone must
receive these assets through your private model distribution or local backup.

## Vision subsystem

The vision client is local-first:

```mermaid
flowchart TD
    Shot[Screenshot path] --> VC[VisionClient]
    VC --> Overlay[10x10 labeled grid overlay]
    Overlay --> Availability{Local VLM available?}
    Availability -->|Yes| Epsilon[Epsilon llama-server + multimodal GGUF]
    Epsilon --> Response[Text or JSON response]
    Availability -->|No| Cloud{allow_cloud_fallback?}
    Cloud -->|No| Failure[Explicit vision failure]
    Cloud -->|Yes| OR[OpenRouter model chain]
    OR --> Response
    Response --> Navigator[Navigator executes validated action]
```

### Epsilon vision

`brain/vision.py` talks directly to Epsilon's local `llama-server` OpenAI-
compatible endpoint. It sends the screenshot as base64 image data and
supports:

- General screenshot descriptions.
- UI element detection.
- Coordinate lookup for an element description.
- Basic parsing of JSON UI-element responses.
- Adaptive OpenCV button and input detection for non-LLM fast paths.

The configured Epsilon model must be multimodal. Depending on the model, this
requires both a vision-capable GGUF and a matching `mmproj` projector file.
The model manager passes `--mmproj` to `llama-server` when
`models.fast.mmproj_path` is configured.

### Why OpenRouter was disabled by default

The previous implementation called `openrouter/free` and then
`nvidia/nemotron-nano-12b-v2-vl:free` for every vision attempt. Free routes can
return HTTP 429 responses. Repeated rate limits caused the navigator to exhaust
its step budget. The current behavior is safer:

- Epsilon's local vision endpoint is attempted first.
- Cloud fallback is disabled by default.
- Cloud fallback requires `local_vision.allow_cloud_fallback: true`.
- The API key is read from `OPENROUTER_API_KEY`, not committed to YAML.
- All-provider failure returns `found: false` or an explicit error action.

Local Epsilon vision inference may use GPU memory. To reduce GPU pressure, use
a smaller quantized multimodal model, reduce `gpu_layers`, reduce concurrent
requests, and avoid running Epsilon's heavier tier at the same time.

## Planning and task graphs

`orchestrator/planner.py` converts a user goal into a graph of steps. It first
tries local Epsilon, then applies configured fallback logic if available, and
finally creates a minimal universal vision graph when a fully intelligent plan
cannot be produced.

`orchestrator/task_graph.py` executes steps according to `depends_on` values.
Supported action families include:

- `open_app`
- `browser_navigate`
- `navigate_gui`
- `tap_element`
- `type_text`
- `press_key`
- `hotkey`
- `scroll_find`
- `swipe`
- `screenshot_verify`
- `autonomous_vision_monitor`
- `run_powershell`
- `read_file`
- `send_message`
- `wait`
- `pause_confirm`

Irreversible operations can be placed behind confirmation checkpoints. A task
graph is represented as JSON with a `task_id`, `steps`, step IDs, platform,
action, parameters, and dependencies.

Example shape:

```json
{
  "task_id": "example",
  "steps": [
    {
      "step_id": 1,
      "platform": "windows",
      "action": "browser_navigate",
      "target": "https://www.youtube.com",
      "params": {},
      "depends_on": []
    }
  ]
}
```

## Platform automation

### Windows

The Windows navigator combines desktop screenshots, Win32/window helpers,
PyAutoGUI input, UI automation where available, browser helpers, and vision
grounding. `executors/windows/windows_navigator.py` specializes the generic
screen navigator for Windows dialogs and desktop state.

### Android

The Android path uses `adb` for device control and can inspect the Android UI
hierarchy through XML before falling back to screenshot vision. The XML fast
path is implemented in `executors/android/ui_parser.py`; ADB transport is in
`executors/android/adb_bridge.py`.

### Computer vision helpers

`engine/cv_ui_integration.py` provides adaptive OpenCV detection, localized UI
terms, element representations, robust click helpers, and optional local LLM
verification. This can reduce VLM calls for simple buttons, inputs, and stable
geometric controls.

## Memory and credentials

### Memory

The `memory/` package stores episodes and preferences in SQLite and uses
`all-MiniLM-L6-v2` embeddings for similarity retrieval. Additional workflow and
vector-memory helpers live under `engine/`.

Runtime databases are ignored by Git because they contain user-specific state.

### Credentials

`credentials/` stores and retrieves secrets through Windows Credential Manager
when available, with a local fallback for development. `credentials/manager.py`
resolves references such as `credential_key:service_name` at execution time.
The `secrets/` package contains a parallel legacy/JIT secret flow used by some
older modules.

Never commit API keys, vault files, local databases, or generated screenshots.
The repository `.gitignore` is intentionally configured to exclude them.

## Installation

### Automated setup

From a fresh Windows checkout:

```powershell
python initialize.py
```

The initializer:

1. Creates runtime directories.
2. Installs Python packages from `requirements.txt`.
3. Checks whether the excluded Epsilon binary and GGUF assets exist.
4. Checks whether the configured Epsilon multimodal projector exists.

The script does not invent or download private Epsilon GGUF files. Supply those
large artifacts separately at the paths reported by the script:

```text
core/bin/llama-server
core/models/fast/model.gguf
core/models/balanced/model.gguf
core/models/deep/model.gguf
```

### Manual setup

```powershell
python -m pip install -r requirements.txt
```

Install platform prerequisites as needed:

- Windows desktop: Python, PyAutoGUI-compatible desktop access, and the
  Windows packages in `requirements.txt`.
- Android: Android platform tools and a configured `adb` executable.
- Epsilon: the `llama-server` binary and all configured GGUF files.

## Configuration

The main configuration file is `config.yaml`.

### Epsilon settings

```yaml
llama_server_bin: "d:/AgentOS/core/bin/llama-server"
models:
  fast:
    path: "d:/AgentOS/core/models/fast/model.gguf"
    mmproj_path: "d:/AgentOS/core/models/vision/mmproj-model-f16.gguf"
    gpu_layers: 99
    context_len: 2048
server_host: "localhost"
server_port: 8085
cpu_threads: 4
idle_timeout: 300
```

Change paths for another checkout or machine. The current file uses absolute
`D:/AgentOS` paths because it was developed in that workspace.

### Vision settings

```yaml
local_vision:
  enabled: true
  provider: "epsilon"
  base_url: "http://127.0.0.1:8088/v1"
  model: "agentos-vision"
  allow_cloud_fallback: false
```

If the vision model needs a projector, set `models.fast.mmproj_path` to the
matching file. If the selected GGUF contains vision support without a separate
projector, leave it empty. A normal text-only GGUF cannot process the image
payload even though Epsilon itself is running.

To explicitly enable OpenRouter fallback:

```yaml
local_vision:
  allow_cloud_fallback: true
```

Then provide the key only through the environment:

```powershell
$env:OPENROUTER_API_KEY = "your-key-here"
```

### Storage and Android settings

```yaml
db_path: "d:/AgentOS/memory.db"
embedding_model: "all-MiniLM-L6-v2"
adb_path: "d:/platform-tools/adb.exe"
workspace_dir: "d:/AgentOS"
log_path: "d:/AgentOS/agentos_audit.log"
```

## Running AgentOS

Start Epsilon first:

```powershell
python -m brain.epsilon_server
```

Then run a request in a second terminal:

```powershell
python main.py "Open YouTube and play Bulleya song"
```

Other examples:

```powershell
python main.py "Open Notepad and type a short meeting note"
python main.py "Take a screenshot and describe the active window"
python main.py "Open Chrome and search for local restaurants"
```

The first command starts the local model manager during the Epsilon FastAPI
lifespan. The second command sends planning and execution requests to the
local services. The Epsilon fast tier must be loaded with the multimodal model
when screenshot-based tasks are used.

## Testing and validation

Syntax validation:

```powershell
python -m py_compile brain\vision.py engine\local_vlm.py brain\epsilon_client.py brain\epsilon_server.py initialize.py
```

Vision utility checks:

```powershell
python test_vision.py
```

Epsilon connectivity check:

```powershell
python test_epsilon.py
```

Broader component checks:

```powershell
python test_all.py
```

Some checks require installed dependencies, a running Epsilon server, local
model assets, Windows desktop access, an Android device, or interactive user
approval. Run only the tests appropriate for the machine being configured.

## Troubleshooting

### Epsilon vision is unavailable

```powershell
Invoke-WebRequest http://127.0.0.1:8085/status
Invoke-WebRequest http://127.0.0.1:8088/health
```

Confirm that Epsilon is running a multimodal GGUF and that its `mmproj_path`
exists. The expected successful log is:

```text
[Vision] Epsilon local model agentos-vision returned a response
```

### Epsilon does not start

Check that the `llama-server` executable and all three configured GGUF paths
exist. Also check that the model is compatible with the installed server and
that the selected tier fits the available memory.

### OpenRouter rate limits

Keep `local_vision.allow_cloud_fallback: false` for a fully local workflow. If
cloud fallback is enabled, configure a valid `OPENROUTER_API_KEY` and expect
provider rate limits to remain possible.

### Navigation clicks the wrong element

Use a smaller, more capable local vision model, improve the instruction passed
to the navigator, verify the screenshot resolution, and avoid simultaneous
GPU-heavy inference. XML/UIA and OpenCV fast paths are preferable when the
target application exposes structured UI metadata.

## Security and privacy

- Screenshots are sent to Epsilon's local `llama-server` by default.
- OpenRouter is disabled unless explicitly enabled.
- API keys belong in environment variables or the OS credential vault.
- Databases, logs, screenshots, model weights, and local vault files are
  excluded by `.gitignore`.
- Actions with irreversible effects should use `pause_confirm` checkpoints.
- `run_powershell` and desktop control are powerful capabilities; use them only
  with trusted task inputs and review generated task graphs when needed.

## Repository layout

```text
AgentOS/
├── brain/                 Epsilon server, clients, prompts, routing, vision
├── engine/                Local VLM, CV, desktop state, memory, GUI, tools
├── executors/             Windows and Android navigators and bridges
├── orchestrator/          Planning, checklists, and DAG execution
├── memory/                SQLite memory and embedding retrieval
├── credentials/           Credential Manager integration
├── secrets/               Legacy/JIT secret helpers
├── core/                  Ignored local llama-server and GGUF assets
├── config.yaml            Runtime configuration
├── initialize.py          Setup and environment validation
├── main.py                Main CLI entry point
├── requirements.txt       Python dependencies
└── README.md              Project documentation
```

## Limitations and future work

Current limitations include:

- The large Epsilon GGUF assets are not distributed in this Git repository.
- The default local VLM's accuracy depends on the selected model and hardware.
- Some legacy modules still contain independent cloud integrations and are not
  automatically routed through Epsilon.
- Desktop automation depends on the active Windows session, screen scaling,
  window focus, and application-specific UI behavior.
- Android automation requires a working ADB connection and device permissions.
- The project does not yet provide a universal installer for all platform
  prerequisites and private model assets.

Natural next steps are a portable path configuration, a model-asset manifest
with checksums, stronger structured-output validation, more platform-specific
UI adapters, and end-to-end tests using deterministic mock screenshots.
