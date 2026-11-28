[CmdletBinding()]
param(
    [string]$JavaPath, [string]$PythonPath, [string]$TerraformPath, [string]$ToolsPath,
    [string]$ControllerHome, [string]$EnvironmentRoot,
    [ValidateRange(1024, 65535)][int]$Port = 8181,
    [switch]$Check
)
$ErrorActionPreference = 'Stop'
$env:CHECKPOINT_DISABLE = '1'
$project = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
if (-not $ToolsPath) { $ToolsPath = Join-Path $project '.tools' }
if (-not $ControllerHome) { $ControllerHome = Join-Path $env:LOCALAPPDATA 'SettlementReleaseDesk/jenkins' }
if (-not $EnvironmentRoot) { $EnvironmentRoot = Join-Path $project '.runtime/jenkins-environments' }
if (-not $TerraformPath) {
    $TerraformPath = Join-Path $ToolsPath 'terraform.exe'
    if (-not (Test-Path -LiteralPath $TerraformPath)) {
        $TerraformPath = (Get-Command terraform -ErrorAction SilentlyContinue).Source
    }
}
$war = Join-Path $ToolsPath 'jenkins/jenkins.war'
$pluginSource = Join-Path $ToolsPath 'jenkins/plugins'
if (-not (Test-Path -LiteralPath $war -PathType Leaf) -or
    -not (Test-Path -LiteralPath $pluginSource -PathType Container) -or
    -not $TerraformPath -or -not (Test-Path -LiteralPath $TerraformPath -PathType Leaf)) {
    throw 'Install Jenkins, its Pipeline plugins and Terraform using ci/README.md.'
}
$plugins = @(Get-ChildItem -LiteralPath $pluginSource -File -Filter '*.jpi')
foreach ($required in 'workflow-job', 'workflow-cps', 'workflow-multibranch', 'workflow-durable-task-step', 'workflow-basic-steps', 'pipeline-stage-step') {
    if ($required -notin $plugins.BaseName) { throw "Missing plugin $required. See ci/README.md." }
}
$candidates = @($JavaPath)
if (-not $JavaPath) {
    if ($env:JAVA_HOME) { $candidates += Join-Path $env:JAVA_HOME 'bin/java.exe' }
    $candidates += (Get-Command java -ErrorAction SilentlyContinue).Source
    foreach ($location in ('JetBrains', 'Eclipse Adoptium')) {
        foreach ($install in (Get-ChildItem -LiteralPath (Join-Path $env:ProgramFiles $location) -Directory -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending)) {
            $candidates += Join-Path $install.FullName 'jbr/bin/java.exe'
            $candidates += Join-Path $install.FullName 'bin/java.exe'
        }
    }
}
$java = $null
foreach ($candidate in $candidates) {
    if ($candidate -and (Test-Path -LiteralPath $candidate -PathType Leaf)) {
        $version = ((& $candidate -version 2>&1) | Out-String)
        if ($version -match 'version "(21|25)[."]') { $java = $candidate; break }
    }
}
if (-not $java) { throw 'Supply -JavaPath with a supported Java 21 or 25 executable.' }
if (-not $PythonPath -and (Get-Command uv -ErrorAction SilentlyContinue)) {
    $PythonPath = & uv python find 3.12 --no-cache --no-python-downloads 2>$null
}
if (-not $PythonPath -and (Get-Command py -ErrorAction SilentlyContinue)) {
    $PythonPath = & py -3 -c 'import sys; print(sys.executable)'
}
if (-not $PythonPath) { $PythonPath = (Get-Command python -ErrorAction SilentlyContinue).Source }
if ($PythonPath -and $PythonPath -match '\\Microsoft\\WindowsApps\\python(?:3)?\.exe$') { $PythonPath = $null }
if (-not $PythonPath -or -not (Test-Path -LiteralPath $PythonPath -PathType Leaf)) { throw 'Supply -PythonPath to a Python 3.11+ interpreter.' }
& $PythonPath -c 'import sys; sys.exit(sys.version_info < (3,11))'
if ($LASTEXITCODE -ne 0) { throw 'Python 3.11 or newer is required.' }
& $TerraformPath version
if ($LASTEXITCODE -ne 0) { throw 'Could not start Terraform.' }
if ($Check) { Write-Host "Jenkins prerequisites found. Java executable: $java"; return }

$ControllerHome = [IO.Path]::GetFullPath($ControllerHome)
$EnvironmentRoot = [IO.Path]::GetFullPath($EnvironmentRoot)
$marker = Join-Path $ControllerHome '.settlement-release-controller'
if ((Test-Path -LiteralPath $ControllerHome) -and -not (Test-Path -LiteralPath $marker) -and
    @(Get-ChildItem -LiteralPath $ControllerHome -Force).Count) {
    throw 'Choose an empty controller directory or use the existing dedicated Settlement Release controller.'
}
$probe = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, $Port)
try { $probe.Start() } catch { throw "Port $Port is in use. Stop the existing controller or select a different -Port." } finally { $probe.Stop() }
$installedPlugins = Join-Path $ControllerHome 'plugins'
$null = New-Item -ItemType Directory -Force -Path $installedPlugins
$lockPath = Join-Path $ControllerHome '.settlement-release.lock'
try { $controllerLock = [IO.File]::Open($lockPath, 'OpenOrCreate', 'ReadWrite', 'None') }
catch { throw 'This dedicated Jenkins home is already running or unavailable.' }
try {
    if (-not (Test-Path -LiteralPath $marker)) { [IO.File]::WriteAllText($marker, 'Settlement Release Desk local controller') }
    foreach ($plugin in $plugins) {
        $dest = Join-Path $installedPlugins $plugin.Name
        if (-not (Test-Path -LiteralPath $dest)) { Copy-Item -LiteralPath $plugin.FullName -Destination $dest }
    }
    if (-not (Test-Path -LiteralPath (Join-Path $ControllerHome 'jobs/Settlement-Release/config.xml'))) {
        & $PythonPath (Join-Path $PSScriptRoot 'prepare_local_job.py') --jenkins-home $ControllerHome
        if ($LASTEXITCODE -ne 0) { throw 'Job preparation failed.' }
    }
    $env:JENKINS_HOME = $ControllerHome
    $env:RELEASE_LAB_HOME = $EnvironmentRoot
    $env:RELEASE_LOCAL_SOURCE = $project
    $env:RELEASE_PYTHON = (Resolve-Path -LiteralPath $PythonPath).Path
    $env:RELEASE_TERRAFORM = (Resolve-Path -LiteralPath $TerraformPath).Path
    $mirror = Join-Path $ToolsPath 'provider-mirror'
    if (Test-Path -LiteralPath $mirror -PathType Container) {
        $mirrorPath = (Resolve-Path -LiteralPath $mirror).Path.Replace('\', '/') | ConvertTo-Json -Compress
        $cliConfig = Join-Path $ControllerHome 'settlement-provider.tfrc'
        [IO.File]::WriteAllText($cliConfig, "provider_installation {`n  filesystem_mirror {`n    path = $mirrorPath`n  }`n}`n")
        $env:TF_CLI_CONFIG_FILE = $cliConfig
    }
    Write-Host "Open http://127.0.0.1:$Port/ and select Settlement-Release. Ctrl+C stops the controller."
    Write-Host "First-time setup uses Jenkins' unlock file in $ControllerHome\secrets\initialAdminPassword."
    & $java -jar $war --httpListenAddress=127.0.0.1 "--httpPort=$Port"
    if ($LASTEXITCODE -ne 0) { throw "Jenkins exited with code $LASTEXITCODE." }
} finally {
    $controllerLock.Dispose()
}
