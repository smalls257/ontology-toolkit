@echo off
setlocal enabledelayedexpansion

if not defined USERPROFILE set "USERPROFILE=%HOME%"
if defined USERPROFILE (
  set "PATH=%USERPROFILE%\.local\bin;%PATH%"
)

set "PROJECT_DIR=%CD%"
if defined CLAUDE_PROJECT_DIR (
  set "PROJECT_DIR=%CLAUDE_PROJECT_DIR%"
)

where ontology-mcp >nul 2>&1
if errorlevel 1 (
  echo {"systemMessage": "ontology-toolkit: ontology-mcp is not installed on PATH. Install it with: uv tool install /path/or/git-url (or run install.ps1)."}
  exit /b 0
)

if exist "%PROJECT_DIR%\.ontology\config.yaml" (
  echo {"systemMessage": "ontology-toolkit: .ontology/ is active in this project. Call get_domain_slice before planning or making cross-context edits."}
  exit /b 0
)

exit /b 0
