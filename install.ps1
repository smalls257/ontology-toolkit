[CmdletBinding()]
param(
    [switch]$Local,
    [string]$Repo = "",
    [string]$Ref = "main"
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path

if ($PSBoundParameters.ContainsKey("Ref") -and [string]::IsNullOrWhiteSpace($Repo)) {
    Write-Error "-Ref requires -Repo."
    exit 1
}

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Error "'uv' is required but not found on PATH. Install uv from https://docs.astral.sh/uv/"
    exit 1
}

if ([string]::IsNullOrWhiteSpace($Repo) -or $Local) {
    Write-Host "Installing ontology-toolkit from local checkout: $ScriptDir"
    uv tool install --force $ScriptDir
    $MarketplaceSrc = $ScriptDir
} else {
    $InstallSpec = if ($Repo.StartsWith("git+")) { "${Repo}@${Ref}" } else { "git+${Repo}@${Ref}" }
    Write-Host "Installing ontology-toolkit from git: $InstallSpec"
    uv tool install --force $InstallSpec
    $MarketplaceSrc = $Repo -replace '^git\+', ''
}

try {
    uv tool update-shell | Out-Null
} catch {
    # Non-fatal if shell profile is already configured
}

$LocalBin = Join-Path $env:USERPROFILE ".local\bin"
if (Test-Path $LocalBin) {
    $env:PATH = "$LocalBin;$env:PATH"
}

$OntCmd = Get-Command ont -ErrorAction SilentlyContinue
$McpCmd = Get-Command ontology-mcp -ErrorAction SilentlyContinue

if (-not $OntCmd) {
    Write-Error "'ont' was not found on PATH after installation (checked $LocalBin)."
    exit 1
}
if (-not $McpCmd) {
    Write-Error "'ontology-mcp' was not found on PATH after installation (checked $LocalBin)."
    exit 1
}

Write-Host "Verified binaries:"
Write-Host "  ont:          $($OntCmd.Source)"
Write-Host "  ontology-mcp: $($McpCmd.Source)"

Write-Host "Verifying/fetching SHA256-pinned TLC jar into ~/.ontology-toolkit/tools/..."
try {
    & $OntCmd.Source setup --fetch-tlc | Out-Null
    if ($LASTEXITCODE -ne 0) {
        Write-Warning "TLC jar fetch/verify failed; BFS engine still works without Java/TLC."
    }
} catch {
    Write-Warning "TLC jar fetch/verify failed; BFS engine still works without Java/TLC."
}

Write-Host ""
Write-Host "Installation complete!"
Write-Host ""
Write-Host "Add the marketplace and install the plugin in Claude Code:"
Write-Host "  /plugin marketplace add $MarketplaceSrc"
Write-Host "  /plugin install ontology@ontology-toolkit"
Write-Host ""
Write-Host "(For architecture/elicitation sessions, also install:)"
Write-Host "  /plugin install ontology-architect@ontology-toolkit"
Write-Host ""
Write-Host "Or load directly for local testing without marketplace registration:"
Write-Host "  claude --plugin-dir $ScriptDir\plugin\ontology"
