# Dependencies & Attribution

ClickTest builds on several key technologies and open-source projects.

## External Dependencies

### Anthropic's Computer Use Demo

**Location**: `vendor/claude-quickstarts/` (git submodule)
**Symlink**: `computer-use-demo/ → vendor/claude-quickstarts/computer-use-demo/`
**Source**: https://github.com/anthropics/claude-quickstarts
**License**: See [vendor/claude-quickstarts/LICENSE](./vendor/claude-quickstarts/LICENSE)

The Computer Use Demo provides:
- Claude agent orchestration (`loop.py`)
- Desktop automation tools (screenshot, click, type, scroll)
- Tool execution framework
- Vision capabilities for understanding UI

**What is used**:
- `computer_use_demo.loop.sampling_loop()` - Agent execution
- `computer_use_demo.tools` - Desktop interaction tools
- `computer_use_demo.tools.ToolResult` - Result types

**What isn't used**:
- Streamlit UI
- Browser use demo
- Other examples in the repo

### Claude AI Model

**Model**: claude-opus-4-5 (configurable, see `backend/app/config.py`)
**Provider**: Anthropic API
**Purpose**: Visual reasoning, action planning, GUI understanding

### Core Libraries

**Backend**:
- `FastAPI` - Web framework
- `SQLAlchemy` - ORM
- `Pydantic` - Data validation
- `Anthropic SDK` - API client

**Frontend**:
- `React` - UI framework
- `TypeScript` - Type safety

**Infrastructure**:
- `Docker` - Containerization
- `Xvfb` - Virtual display
- `VNC` - Desktop access
- `websockify` - WebSocket proxy
- `noVNC` - Web VNC viewer

## Setup Instructions

### Initial Clone (with Submodules)

```bash
git clone --recurse-submodules https://github.com/yourusername/clicktest.git
cd clicktest
```

### If Already Cloned Without Submodules

```bash
git submodule update --init --recursive
```

### Updating Computer Use Demo

To get the latest from Anthropic:

```bash
git submodule update --remote vendor/claude-quickstarts
git add vendor/claude-quickstarts
git commit -m "chore: update Anthropic's claude-quickstarts to latest"
```

## Architecture Details

### How Computer Use Demo is Integrated

```
ClickTest Backend
├── backend/app/agents/agent.py
│   ├─ Imports: from computer_use_demo import loop
│   ├─ Calls: sampling_loop(...)
│   └─ Manages: Tool execution and event streaming
│
└─ Looks for computer_use_demo at: project_root/computer_use_demo/
   └─ Symlink to: vendor/claude-quickstarts/computer-use-demo/
      └─ Contains: computer_use_demo/ (Python package)
```

### Path Resolution

**In Development**:
```python
# backend/app/agents/agent.py
computer_use_demo_path = Path(__file__).parent.parent.parent.parent / "computer_use_demo"
sys.path.insert(0, str(computer_use_demo_path))
```

Result: `sys.path` includes project root, imports work normally

**In Docker**:
```dockerfile
# computer-use-demo/Dockerfile
COPY computer_use_demo/ $HOME/computer_use_demo/
# Then via PYTHONPATH set in container
```
