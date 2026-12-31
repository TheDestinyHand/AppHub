param(
    [string]$OutDir = ".\dist\export_clean",
    [switch]$MakeZip,
    [string[]]$ExtraBlockTerms = @(),
    [string]$AllowRepoSlug = "",
    [string]$Channel = ""
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$Root = (Get-Location).Path
$OutFull = [System.IO.Path]::GetFullPath((Join-Path $Root $OutDir))

if (Test-Path $OutFull) {
    Remove-Item -Path $OutFull -Recurse -Force
}
New-Item -ItemType Directory -Path $OutFull -Force | Out-Null

# File singoli da includere dalla root
$RootFiles = @(
    "*.py",
    "presets.json",
    "version.json",
    "starter_feeds.json",
    "registry.example.json",
    "blueprints.example.json",
    "config.example.json",
    ".gitignore",
    "LICENSE",
    "README.md",
    "CONTRIBUTING.md",
    "start.sh"
)
foreach ($pat in $RootFiles) {
    Get-ChildItem -Path $Root -Filter $pat -File -ErrorAction SilentlyContinue | ForEach-Object {
        Copy-Item -Path $_.FullName -Destination (Join-Path $OutFull $_.Name) -Force
    }
}

# Cartelle sorgente pulite
$CopyDirs = @("web", "plugins", "morning_modules", "PLUGIN_TEMPLATE", "docs", "store", "catalog_packs", "themes")
foreach ($d in $CopyDirs) {
    $src = Join-Path $Root $d
    if (-not (Test-Path $src)) { continue }
    Get-ChildItem -Path $src -Recurse -File | ForEach-Object {
        $rel = $_.FullName.Substring($Root.Length).TrimStart('\', '/')
        if ($rel -match '(__pycache__|armadio_media|media_cache|vision_queue_tmp|models_decider|laya_cache|laya_venv|models_gguf|\.gguf$|\.bin$|\.safetensors$|\.onnx$|\.pt$|\.pth$|\.db($|-)|token|api_key|local\.properties|\.bak$|tmp_)') { return }
        $dst = Join-Path $OutFull $rel
        $dstDir = Split-Path $dst -Parent
        if (-not (Test-Path $dstDir)) { New-Item -ItemType Directory -Path $dstDir -Force | Out-Null }
        Copy-Item -Path $_.FullName -Destination $dst -Force
    }
}

# Copia solo script generici in scripts/
$scriptsSrc = Join-Path $Root "scripts"
if (Test-Path $scriptsSrc) {
    $scriptsDst = Join-Path $OutFull "scripts"
    New-Item -ItemType Directory -Path $scriptsDst -Force | Out-Null
    foreach ($sn in @("export_clean_repo.ps1", "termux_llama_ondemand.py", "termux_start_hub.sh", "termux_install.sh", "build_plugin_registry.py", "termux_setup_profile.py", "bench_algo_vs_llm.py")) {
        $sf = Join-Path $scriptsSrc $sn
        if (Test-Path $sf) { Copy-Item -Path $sf -Destination (Join-Path $scriptsDst $sn) -Force }
    }
}

# Leak-scanner dinamico in memoria (non stampa mai i valori segreti)
$DynamicTerms = [System.Collections.Generic.List[string]]::new()
$cfgReal = Join-Path $Root "config.json"
if (Test-Path $cfgReal) {
    try {
        $cObj = Get-Content $cfgReal -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($cObj.integrations.ntfy.topic -and $cObj.integrations.ntfy.topic.Length -ge 8) {
            $DynamicTerms.Add([string]$cObj.integrations.ntfy.topic)
        }
        if ($cObj.meteo.location_name -and $cObj.meteo.location_name.Length -ge 6) {
            $DynamicTerms.Add([string]$cObj.meteo.location_name)
        }
    } catch {}
}
foreach ($et in $ExtraBlockTerms) {
    if ($et -and $et.Trim().Length -ge 3) { $DynamicTerms.Add($et.Trim()) }
}

$RegexRules = @(
    @{ Name = "win_user_path"; Pattern = 'C:\\Users\\[^\\"'']+' },
    @{ Name = "tailscale_domain"; Pattern = '[a-zA-Z0-9-]+\.ts\.net' },
    @{ Name = "github_token"; Pattern = 'ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}' },
    @{ Name = "openai_key"; Pattern = 'sk-[A-Za-z0-9]{20,}' },
    @{ Name = "google_key"; Pattern = 'AIza[0-9A-Za-z_-]{30,}' },
    @{ Name = "ntfy_topic_url"; Pattern = 'ntfy\.sh/[A-Za-z0-9_-]{8,}' },
    @{ Name = "lan_ip"; Pattern = '192\.168\.\d+\.\d+' }
)

$TextExts = @(".py", ".js", ".json", ".css", ".html", ".md", ".sh", ".ps1", ".svg", ".txt")
$Leaks = 0
$ExportedFiles = Get-ChildItem -Path $OutFull -Recurse -File
foreach ($f in $ExportedFiles) {
    if ($TextExts -notcontains $f.Extension.ToLower()) { continue }
    $rel = $f.FullName.Substring($OutFull.Length).TrimStart('\', '/')
    # Evita falsi positivi dentro lo scanner stesso
    if ($rel -eq "scripts\export_clean_repo.ps1") { continue }
    $lines = Get-Content -Path $f.FullName -Encoding UTF8 -ErrorAction SilentlyContinue
    if (-not $lines) { continue }
    for ($i = 0; $i -lt $lines.Count; $i++) {
        $line = [string]$lines[$i]
        if ($AllowRepoSlug -and ($rel -in @("README.md", "LICENSE", "CONTRIBUTING.md")) -and $line.Contains($AllowRepoSlug)) {
            $line = $line.Replace($AllowRepoSlug, "")
        }
        foreach ($r in $RegexRules) {
            if ($line -match $r.Pattern) {
                Write-Host ("LEAK {0}:{1} -> {2}" -f $rel, ($i + 1), $r.Name)
                $Leaks++
            }
        }
        foreach ($dt in $DynamicTerms) {
            if ($line.Contains($dt)) {
                Write-Host ("LEAK {0}:{1} -> dynamic_sensitive_term" -f $rel, ($i + 1))
                $Leaks++
            }
        }
    }
}

if ($Leaks -gt 0) {
    Write-Host ("[FAIL] Rilevati " + $Leaks + " potenziali leak.")
    exit 1
}

Write-Host ("[OK] Nessun dato personale rilevato. File esportati: " + $ExportedFiles.Count)

if ($MakeZip) {
    $distDir = Split-Path $OutFull -Parent
    $zipPath = Join-Path $distDir "PersonalHub-clean.zip"
    if (Test-Path $zipPath) { Remove-Item -Path $zipPath -Force }
    Compress-Archive -Path (Join-Path $OutFull "*") -DestinationPath $zipPath -CompressionLevel Optimal
    $kb = [math]::Round((Get-Item $zipPath).Length / 1024, 1)
    Write-Host ("[ZIP] " + $zipPath + " (" + $kb + " KB)")
}

# Smoke test isolato sulla copia esportata (porta 8799)
$tmpData = Join-Path $env:TEMP ("mai_clean_smoke_" + (Get-Random))
New-Item -ItemType Directory -Path $tmpData -Force | Out-Null
Copy-Item (Join-Path $OutFull "config.example.json") (Join-Path $tmpData "config.json")
$proc = Start-Process -FilePath "python" -ArgumentList @((Join-Path $OutFull "start.py"), "--data-dir", $tmpData, "--port", "8799") -PassThru -WindowStyle Hidden
try {
    $ok = $false
    for ($k = 0; $k -lt 20; $k++) {
        Start-Sleep -Milliseconds 300
        if ($proc.HasExited) { break }
        try {
            $h = Invoke-RestMethod -Uri "http://127.0.0.1:8799/api/v1/health" -TimeoutSec 2
            $p = Invoke-RestMethod -Uri "http://127.0.0.1:8799/api/v1/profile" -TimeoutSec 2
            Write-Host ("[SMOKE] health=" + $h.status + " onboarding_completed=" + $p.onboarding_completed)
            $ok = $true
            break
        } catch {}
    }
    if (-not $ok) { throw "Smoke test sulla copia esportata fallito." }
} finally {
    if ($proc -and -not $proc.HasExited) { Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue }
    Start-Sleep -Milliseconds 250
    Remove-Item -Path $tmpData -Recurse -Force -ErrorAction SilentlyContinue
}
