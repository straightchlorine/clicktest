# Computer Use Backend - Frontend Demo

A simple, single-page HTML/JavaScript frontend that demonstrates the Computer Use Backend APIs.

## Features

- **Session Management**: Create and manage multiple chat sessions
- **Real-time Streaming**: View streaming responses from the agent using Server-Sent Events (SSE)
- **Responsive Design**: Works on desktop and tablet devices
- **Live Task Switching**: Switch between different sessions seamlessly
- **Message History**: View complete conversation history

## Usage

### Quick Start

1. Start the backend:
```bash
cd backend
python run.py
```

2. Open `frontend/index.html` in a web browser:
```bash
open frontend/index.html
# or
file:///path/to/frontend/index.html
```

3. Create a new task by clicking "+ New Task"

4. Type a message and press Enter or click Send

## API Integration

The frontend communicates with the backend via REST API:

- **Base URL**: `http://localhost:8000/api`
- **Sessions Endpoint**: `/sessions`
- **Messages Endpoint**: `/sessions/{session_id}/messages`
- **Streaming Endpoint**: `/sessions/{session_id}/messages/stream` (SSE)

## Architecture

### Frontend Structure

```
frontend/
├── index.html          # Single-page application
├── README.md           # This file
└── styles/             # (Optional) External styles for production
```

### Message Types

The frontend handles multiple message types:

- **User Messages**: Right-aligned, blue background
- **Assistant Messages**: Left-aligned, light gray background
- **System Messages**: Centered, yellow background
- **Thinking Blocks**: Agent's internal reasoning (prefixed with 💭)
- **Tool Calls**: Agent tool invocations (prefixed with 🔧)
- **Tool Results**: Tool execution results (prefixed with ✓)

## SSE Streaming

The frontend streams responses using Server-Sent Events (SSE):

```javascript
// SSE event format
{
  "type": "message_created" | "message_started" | "text" | "thinking" | "tool_use" | "tool_result" | "message_completed" | "error",
  "data": { ... }
}
```

## Development

### Local Development with Live Server

For better development experience, use a local HTTP server:

```bash
# Python 3
python -m http.server 8080

# Node.js (if installed)
npx http-server

# Or using Python 2
python -m SimpleHTTPServer 8080
```

Then visit `http://localhost:8080/frontend/`
