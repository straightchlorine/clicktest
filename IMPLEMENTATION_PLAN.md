# ClickTest - Implementation Plan

**Goal**: Transform a working backend into a production-ready visual testing platform for Electron/desktop applications.

---

## Phase 1: Foundation & Setup (Week 1)

### 1.1 Repository Structure
- [x] Clean up cambioml branding
- [ ] Proper git submodule setup for computer-use-demo
- [ ] Create directory structure with clear READMEs
- [ ] Add CODE_OF_CONDUCT, CONTRIBUTING.md
- [ ] Set up proper LICENSE attribution

**Deliverable**: Public-ready repo with clean project structure

### 1.2 Documentation
- [ ] Update all READMEs to reference ClickTest
- [ ] Create ARCHITECTURE.md explaining design
- [ ] Create docs/SETUP.md for detailed setup
- [ ] Add docs/API.md with full endpoint documentation
- [ ] Create docs/ROADMAP.md with feature priorities

**Deliverable**: Comprehensive documentation that explains the system

---

## Phase 2: Core Testing Infrastructure (Week 2-3)

### 2.1 Test Scenario Management
**Current State**: Backend accepts generic "message" with content
**Target**: Structured test scenario support

```python
# Define what a test scenario looks like
class TestScenario(BaseModel):
    app_path: str                    # Path to app (e.g., /path/to/app.exe)
    name: str                        # "Login flow test"
    description: str                 # Human description
    steps: List[TestStep]            # Click button, fill field, etc
    baseline_screenshots: Dict       # Previous known-good screenshots
    expected_outcome: str            # What should happen
    max_duration: int               # Timeout in seconds

class TestStep(BaseModel):
    action: str                      # "click", "type", "wait", "screenshot"
    target: str                      # UI element description
    value: Optional[str]             # For "type" action
```

**Tasks**:
- [ ] Add TestScenario model to database
- [ ] Create test scenario CRUD endpoints
- [ ] Update agent to parse scenarios into actions
- [ ] Add validation for step sequences

**Deliverable**: Structured test scenario support

### 2.2 Visual Screenshot Storage & Comparison
**Current State**: Screenshots are captured but not persistently compared
**Target**: Visual regression detection

```python
class ScreenshotComparison:
    baseline_path: str
    current_path: str
    diff_percentage: float           # 0.0 to 100.0
    diff_image_path: str            # Visual diff overlay
    changed_regions: List[Region]    # Areas that changed
    status: str                      # "pass", "fail", "regression"
```

**Tasks**:
- [ ] Add screenshot storage to database/disk
- [ ] Implement visual diff algorithm (use pixelmatch or similar)
- [ ] Create diff image generation
- [ ] Add threshold configuration (e.g., 2% diff = pass)
- [ ] Store comparison results

**Deliverable**: Visual regression detection working

### 2.3 Test Execution State Machine
**Current State**: Message -> Agent -> Response
**Target**: Test lifecycle management

```
States:
  PENDING -> RUNNING -> CAPTURING -> COMPARING -> COMPLETED
           -> FAILED (at any step)
           -> TIMEOUT
```

**Tasks**:
- [ ] Add TestRun model with state tracking
- [ ] Update agent service to track state
- [ ] Add timeout handling
- [ ] Implement retry logic for flaky tests
- [ ] Add test cancellation support

**Deliverable**: Robust test lifecycle management

---

## Phase 3: Frontend for Test Management (Week 3-4)

### 3.1 Test Definition UI
React component for creating/editing test scenarios:
- [ ] Form to enter app path
- [ ] Step builder UI (add steps, drag to reorder)
- [ ] Action selector (click/type/wait/screenshot)
- [ ] Target specification (by UI description)
- [ ] Save/load scenarios

**Deliverable**: Functional test scenario editor

### 3.2 Test Execution Dashboard
React dashboard for running tests:
- [ ] Display list of test scenarios
- [ ] Run/pause/cancel buttons
- [ ] Real-time progress indicator
- [ ] Live screenshot viewer
- [ ] Event stream display

**Deliverable**: Dashboard to manage test execution

### 3.3 Test Results Viewer
React component for viewing test results:
- [ ] Timeline of screenshots
- [ ] Visual diff viewer (before/after with overlay)
- [ ] Test execution summary
- [ ] Pass/fail indicators
- [ ] Detailed event log

**Deliverable**: Results visualization

---

## Phase 4: Advanced Features (Week 4-5)

### 4.1 Visual Baseline Management
- [ ] UI to review and approve baselines
- [ ] Bulk baseline updates
- [ ] Baseline versioning
- [ ] Rollback to previous baseline

### 4.2 Test History & Analytics
- [ ] Historical trend tracking
- [ ] Flaky test detection (passes/fails randomly)
- [ ] Regression analysis
- [ ] Test execution time metrics
- [ ] Pass rate trending

### 4.3 CI/CD Integration
- [ ] GitHub Actions workflow
- [ ] JUnit XML test report generation
- [ ] Artifact upload (screenshots, diffs)
- [ ] GitHub check status updates
- [ ] Slack/email notifications

### 4.4 Multi-App Support
- [ ] Support for testing multiple app variants
- [ ] Configuration per app (timeouts, resolution)
- [ ] App-specific baselines
- [ ] Parallel test execution across apps

---

## Phase 5: Polish & Production (Week 5-6)

### 5.1 Error Handling & Resilience
- [ ] Better error messages for failures
- [ ] Graceful fallbacks when app crashes
- [ ] Timeout handling improvements
- [ ] Retry with exponential backoff
- [ ] Dead letter queue for failed tests

### 5.2 Monitoring & Observability
- [ ] Structured logging
- [ ] Test execution metrics (Prometheus)
- [ ] Performance monitoring
- [ ] Error tracking
- [ ] Debug mode for troubleshooting

### 5.3 Documentation & Examples
- [ ] Tutorial: "Test your first Electron app"
- [ ] Example test scenarios (calculator, text editor, etc)
- [ ] Video walkthrough
- [ ] Troubleshooting guide
- [ ] FAQ

### 5.4 Deployment
- [ ] Docker image optimization
- [ ] Helm chart for Kubernetes
- [ ] Environment-specific configs
- [ ] Database migration scripts
- [ ] Backup/restore procedures

---

## Technical Decisions

### Architecture

**Backend**: FastAPI + SQLAlchemy (async)
- Non-blocking concurrent execution ✅
- Real-time SSE streaming ✅
- Persistent storage ✅

**Frontend**: React + TypeScript
- Component-based UI
- Real-time updates via SSE
- Screenshot viewer with diff overlay

**Agent**: Anthropic's Claude + computer-use-demo
- Vision capabilities (screenshot analysis)
- Action execution (click, type, etc)
- Reasoning (when to take screenshot, what to do next)

**Storage**:
- SQLite for dev (can scale to PostgreSQL)
- Disk storage for screenshots (S3 for production)
- Database for metadata & test results

### Concurrency Model

**Multi-app Testing**: Each test scenario runs on isolated X11 display (:2, :3, :4, etc)
- Independent Xvfb process per test
- Independent VNC server per test
- Independent agent thread per test
- Thread-safe display registry prevents conflicts

**Non-blocking**: All I/O operations use async/await
- Agent execution runs in thread pool
- Event streaming doesn't block other sessions
- Database operations are non-blocking

---

## MVP (Minimum Viable Product)

**Scope for MVP** (Weeks 1-3):
1. ✅ Backend: Working (from master branch)
2. ✅ Agent: Working (from master branch)
3. [ ] Test scenario model + CRUD
4. [ ] Screenshot storage + visual diff
5. [ ] Basic React dashboard
6. [ ] Test results viewer
7. [ ] Documentation

**MVP Out of Scope**:
- CI/CD integration
- Advanced analytics
- Multi-app support
- Slack notifications
- Kubernetes deployment

**MVP Success Criteria**:
- [ ] User can create test scenario via API
- [ ] Agent executes scenario and captures screenshots
- [ ] Visual diff detects intentional UI changes
- [ ] React dashboard shows execution in real-time
- [ ] Test results display correctly

---

## Technical Debt to Address

1. **Database**: Switch to PostgreSQL for production
2. **File Storage**: Use S3/cloud storage instead of disk
3. **Agent Reliability**: Better error recovery when app crashes
4. **Frontend**: Replace basic HTML with React components
5. **Testing**: Add E2E tests for full workflows

---

## Success Metrics

**By End of Month 1**:
- [ ] MVP deployed locally
- [ ] Can test simple Electron app successfully
- [ ] Visual regression detection works
- [ ] 5 example test scenarios work end-to-end

**By End of Month 2**:
- [ ] Production-ready documentation
- [ ] GitHub Actions CI/CD working
- [ ] Flaky test detection implemented
- [ ] Performance optimized (< 30s per test)

**By Launch**:
- [ ] Open source and public
- [ ] 50+ GitHub stars
- [ ] First external user success
- [ ] Blog post published

---

## File Structure After Implementation

```
clicktest/
├── backend/
│   ├── app/
│   │   ├── agents/              # Agent orchestration
│   │   ├── api/                 # FastAPI endpoints
│   │   │   ├── sessions.py      # Test session management
│   │   │   ├── scenarios.py     # Test scenario CRUD (NEW)
│   │   │   └── results.py       # Test results viewer (NEW)
│   │   ├── models/              # Database models
│   │   │   ├── session.py       # Test session
│   │   │   ├── scenario.py      # Test scenario (NEW)
│   │   │   └── test_run.py      # Test execution (NEW)
│   │   ├── services/            # Business logic
│   │   │   ├── session_service.py
│   │   │   ├── scenario_service.py  # Test scenario logic (NEW)
│   │   │   └── screenshot_service.py # Visual diff (NEW)
│   │   └── ...
│   ├── tests/
│   │   ├── test_scenarios.py        # Scenario management tests (NEW)
│   │   ├── test_visual_regression.py # Screenshot comparison tests (NEW)
│   │   └── ...
│   └── ...
├── frontend/
│   ├── src/
│   │   ├── components/
│   │   │   ├── ScenarioEditor.tsx     # Create test scenarios (NEW)
│   │   │   ├── Dashboard.tsx          # Execution dashboard (NEW)
│   │   │   ├── ResultsViewer.tsx      # View results (NEW)
│   │   │   └── ScreenshotDiff.tsx     # Visual diff viewer (NEW)
│   │   ├── App.tsx
│   │   └── ...
│   └── ...
├── docs/
│   ├── API.md               # Full API documentation (NEW)
│   ├── ARCHITECTURE.md      # System design (NEW)
│   ├── SETUP.md            # Detailed setup guide (NEW)
│   └── EXAMPLES.md         # Example test scenarios (NEW)
├── README.md               # Project overview
├── IMPLEMENTATION_PLAN.md  # This file
└── ...
```

---

## Key Milestones

- **Week 1**: Foundation + core test scenario model
- **Week 2-3**: Visual regression detection working
- **Week 3-4**: React frontend dashboard functional
- **Week 4-5**: Advanced features + polish
- **Week 5-6**: Production ready, open source launch

---

## How to Track Progress

- Use GitHub Issues for tasks
- Create Projects board with "To Do", "In Progress", "Done"
- Weekly progress updates in CHANGELOG.md
- Mark completed items with ✅

---

## Open Questions & Decisions

**Q: How to handle app crashes?**
A: Implement timeout + auto-restart logic. Capture screenshot of crash state.

**Q: Visual diff sensitivity?**
A: Start with 2% threshold, make configurable per scenario.

**Q: Support only Linux or also macOS/Windows?**
A: Start with Linux in Docker, explain macOS/Windows limitations.

**Q: How to manage baselines?**
A: Git-based versioning - store baselines in repo, approve PRs for updates.

---

## Resources & References

- Anthropic Computer Use: https://github.com/anthropics/claude-quickstarts
- Visual Regression Tools: pixelmatch, pixelsmith, resemble.js
- Testing Best Practices: https://testing-library.com/docs
- Desktop Testing: Electron testing docs, Puppeteer
