$ErrorActionPreference = "Stop"
$homeDir = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME ".codex" }
foreach ($name in @('research-library','paper-download')) {
$source = Join-Path $PSScriptRoot "skills\$name" 
$parent = Join-Path $homeDir "skills"
$dest = Join-Path $parent $name
New-Item -ItemType Directory -Force -Path $parent | Out-Null
if (Test-Path -LiteralPath $dest) {
    if ((Get-Item -LiteralPath $dest).Target -ne $source) { throw "Existing skill at $dest. Check its target before installing." }
} else {
    New-Item -ItemType Junction -Path $dest -Target $source | Out-Null
}
Write-Output "Skill ready at $dest -> $source"
}

