#!/usr/bin/env bash
set -euo pipefail

GREEN='\033[0;32m'
CYAN='\033[0;36m'
BOLD='\033[1m'
RESET='\033[0m'

BIN_DIR="${HOME}/.local/bin"

echo -e "${CYAN}${BOLD}Uninstalling login-tdata shortcuts...${RESET}"
rm -f "${BIN_DIR}/login" "${BIN_DIR}/login-tdata"
echo -e "  ${GREEN}✓${RESET} Removed ${BIN_DIR}/login and ${BIN_DIR}/login-tdata"
