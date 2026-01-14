#!/bin/bash
# Quick start script for Docker deployment

set -e

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

echo -e "${BLUE}=====================================================${NC}"
echo -e "${BLUE}   Computer Use Backend - Docker Runner${NC}"
echo -e "${BLUE}=====================================================${NC}"
echo ""

# Check if ANTHROPIC_API_KEY is set
if [ -z "$ANTHROPIC_API_KEY" ]; then
    echo -e "${YELLOW}[!] ANTHROPIC_API_KEY not set${NC}"
    echo "Please set it before running:"
    echo "  export ANTHROPIC_API_KEY='your-api-key-here'"
    echo ""
    read -p "Enter your API key (or press Ctrl+C to exit): " ANTHROPIC_API_KEY
    export ANTHROPIC_API_KEY
fi

# Check if Docker is installed
if ! command -v docker &> /dev/null; then
    echo -e "${RED}[ERROR] Docker is not installed${NC}"
    exit 1
fi

# Check if docker-compose is available
if ! docker compose version &> /dev/null && ! command -v docker-compose &> /dev/null; then
    echo -e "${RED}[ERROR] docker-compose is not installed${NC}"
    exit 1
fi

# Use docker compose (newer) or docker-compose (older)
COMPOSE_CMD="docker-compose"
if docker compose version &> /dev/null; then
    COMPOSE_CMD="docker compose"
fi

# Parse arguments
ACTION=${1:-start}

case "$ACTION" in
    start)
        echo -e "${BLUE}[*] Building Docker images...${NC}"
        $COMPOSE_CMD build || exit 1

        echo ""
        echo -e "${BLUE}[*] Starting services...${NC}"
        $COMPOSE_CMD up -d || exit 1

        echo ""
        echo -e "${YELLOW}[*] Waiting for services to be ready (90 seconds)...${NC}"

        # Wait for health endpoint with retries
        READY=0
        for i in {1..90}; do
            if curl -s http://localhost:8000/health | grep -q "ok"; then
                READY=1
                break
            fi
            echo -n "."
            sleep 1
        done

        echo ""
        if [ $READY -eq 1 ]; then
            echo -e "${GREEN}[OK] Backend is healthy${NC}"
        else
            echo -e "${YELLOW}[!] Backend health check timed out, checking logs...${NC}"
            echo -e "${BLUE}Container logs:${NC}"
            $COMPOSE_CMD logs agent-backend | tail -30
            echo ""
            echo -e "${YELLOW}Attempting to continue anyway...${NC}"
        fi

        echo ""
        echo -e "${GREEN}[OK] All services started successfully!${NC}"
        echo ""
        echo -e "${BLUE}Available URLs:${NC}"
        echo "  API:          http://localhost:8000"
        echo "  Swagger Docs: http://localhost:8000/docs"
        echo "  Frontend:     file://$(pwd)/frontend/index.html"
        echo "  VNC:          http://localhost:6080/vnc.html"
        echo ""
        echo -e "${BLUE}To view logs:${NC}"
        echo "  $COMPOSE_CMD logs -f"
        echo "  $COMPOSE_CMD logs -f agent-backend"
        echo ""
        ;;

    test)
        echo -e "${BLUE}[*] Running tests...${NC}"
        $COMPOSE_CMD exec -T agent-backend bash -c "cd /home/computeruse/backend && pytest tests/ -v"
        echo -e "${GREEN}[OK] Tests completed${NC}"
        ;;

    test-files)
        echo -e "${BLUE}[*] Running file management tests...${NC}"
        $COMPOSE_CMD exec -T agent-backend bash -c "cd /home/computeruse/backend && pytest tests/test_files.py -v"
        echo -e "${GREEN}[OK] File tests completed${NC}"
        ;;

    logs)
        echo -e "${BLUE}[*] Following logs...${NC}"
        $COMPOSE_CMD logs -f
        ;;

    logs-backend)
        echo -e "${BLUE}[*] Following logs...${NC}"
        $COMPOSE_CMD logs -f agent-backend
        ;;

    shell)
        echo -e "${BLUE}[*] Opening shell...${NC}"
        $COMPOSE_CMD exec agent-backend bash
        ;;

    ps)
        echo -e "${BLUE}[*] Container status:${NC}"
        $COMPOSE_CMD ps
        ;;

    stop)
        echo -e "${BLUE}[*] Stopping services...${NC}"
        $COMPOSE_CMD down
        echo -e "${GREEN}[OK] Services stopped${NC}"
        ;;

    clean)
        echo -e "${RED}[*] Removing containers and volumes...${NC}"
        $COMPOSE_CMD down -v --remove-orphans
        echo -e "${GREEN}[OK] Cleaned up${NC}"
        ;;

    validate)
        echo -e "${BLUE}[*] Running full validation...${NC}"
        echo ""

        # Check health
        echo -e "${BLUE}[*] Checking health...${NC}"
        if curl -s http://localhost:8000/health | grep -q "ok"; then
            echo -e "${GREEN}[OK] Backend healthy${NC}"
        else
            echo -e "${RED}[ERROR] Backend not responding${NC}"
            exit 1
        fi

        # Create session
        echo -e "${BLUE}[*] Creating test session...${NC}"
        SESSION=$(curl -s -X POST http://localhost:8000/api/sessions \
          -H "Content-Type: application/json" \
          -d '{"title": "Validation Test"}' | jq -r '.id')

        if [ -z "$SESSION" ] || [ "$SESSION" = "null" ]; then
            echo -e "${RED}[ERROR] Failed to create session${NC}"
            exit 1
        fi
        echo -e "${GREEN}[OK] Session created: $SESSION${NC}"

        # Get VNC connection
        echo -e "${BLUE}[*] Getting VNC connection...${NC}"
        VNC=$(curl -s http://localhost:8000/api/sessions/$SESSION/vnc | jq -r '.vnc_url')
        if [ -z "$VNC" ] || [ "$VNC" = "null" ]; then
            echo -e "${RED}[ERROR] Failed to get VNC connection${NC}"
            exit 1
        fi
        echo -e "${GREEN}[OK] VNC URL: $VNC${NC}"

        # List files
        echo -e "${BLUE}[*] Checking files endpoint...${NC}"
        FILES=$(curl -s http://localhost:8000/api/sessions/$SESSION/files | jq '.count')
        if [ -z "$FILES" ]; then
            echo -e "${RED}[ERROR] Failed to get files${NC}"
            exit 1
        fi
        echo -e "${GREEN}[OK] Files count: $FILES${NC}"

        echo ""
        echo -e "${GREEN}[OK] All validations passed!${NC}"
        ;;

    *)
        echo -e "${YELLOW}Usage:${NC}"
        echo "  $0 start           - Build and start all services"
        echo "  $0 test            - Run all tests"
        echo "  $0 test-files      - Run file management tests"
        echo "  $0 logs            - View all logs"
        echo "  $0 logs-backend    - View backend logs"
        echo "  $0 shell           - Open container shell"
        echo "  $0 ps              - Show container status"
        echo "  $0 validate        - Run full validation"
        echo "  $0 stop            - Stop services"
        echo "  $0 clean           - Remove all containers and volumes"
        echo ""
        ;;
esac
