# Network check: lists every connection from the prototype's processes to a NON-local address.
# Run in PowerShell while the demo is running:   powershell -ExecutionPolicy Bypass -File scripts\offline_check.ps1
# Optional: -Seconds 120 to watch for two minutes.
#
# Expected outside traffic in the cloud prototype: python -> Neon PostgreSQL and Neon Object Storage.
# Everything else (Ollama model, embeddings, OCR, UI) must stay on 127.0.0.1.
param([int]$Seconds = 60)

function Get-EnvValue($name) {
    if (-not (Test-Path ".env")) { return "" }
    $line = Get-Content ".env" | Where-Object { $_ -match "^\s*(export\s+)?$name\s*=" } | Select-Object -First 1
    if (-not $line) { return "" }
    return ($line -split "=", 2)[1].Trim().Trim("'").Trim('"')
}

# Hosts we expect: database (DATABASE_URL or PG_HOST, pooled and direct) and object storage
$hosts = @()
$dbUrl = Get-EnvValue "DATABASE_URL"
if ($dbUrl) { try { $hosts += ([Uri]($dbUrl -replace "^postgres(ql)?://", "http://")).Host } catch {} }
$pgHost = Get-EnvValue "PG_HOST"; if ($pgHost) { $hosts += $pgHost }
$s3 = Get-EnvValue "AWS_ENDPOINT_URL_S3"; if ($s3) { try { $hosts += ([Uri]$s3).Host } catch {} }
$hosts = @($hosts | Where-Object { $_ -and $_ -notmatch "^(127\.0\.0\.1|localhost|<)" })
$hosts = @(($hosts + @($hosts | ForEach-Object { $_ -replace "-pooler\.", "." })) | Sort-Object -Unique)
$expectedIps = @{}
foreach ($h in $hosts) {
    try { [System.Net.Dns]::GetHostAddresses($h) | ForEach-Object { $expectedIps[$_.IPAddressToString] = $h } } catch {}
}
Write-Host "Expected cloud hosts (prototype only):"
$hosts | ForEach-Object { Write-Host "  $_" }

$names = @("ollama", "ollama app", "postgres", "python", "pythonw", "streamlit", "tesseract")
$local = @("127.0.0.1", "::1", "0.0.0.0", "::")
$expected = @{}
$unexpected = @{}
$end = (Get-Date).AddSeconds($Seconds)
Write-Host "Watching connections for $Seconds seconds..."
while ((Get-Date) -lt $end) {
    Get-NetTCPConnection -ErrorAction SilentlyContinue | ForEach-Object {
        $p = Get-Process -Id $_.OwningProcess -ErrorAction SilentlyContinue
        if ($p -and ($names -contains $p.ProcessName.ToLower()) -and -not ($local -contains $_.RemoteAddress)) {
            $key = "$($p.ProcessName) -> $($_.RemoteAddress):$($_.RemotePort)"
            $known = $expectedIps.ContainsKey($_.RemoteAddress) -or (($_.RemotePort -eq 5432) -and $hosts.Count -gt 0)
            if ($known -and $p.ProcessName -like "python*") {
                $label = if ($expectedIps.ContainsKey($_.RemoteAddress)) { $expectedIps[$_.RemoteAddress] } else { "database port 5432" }
                if (-not $expected.ContainsKey($key)) { $expected[$key] = $label; Write-Host "  expected (Neon, TLS): $key  [$label]" -ForegroundColor Yellow }
            } elseif (-not $unexpected.ContainsKey($key)) {
                $unexpected[$key] = 1; Write-Host "  UNEXPECTED: $key" -ForegroundColor Red
            }
        }
    }
    Start-Sleep -Milliseconds 500
}
Write-Host ""
if ($unexpected.Count -eq 0) {
    if ($hosts.Count -gt 0) {
        Write-Host "RESULT: only traffic to the Neon database/storage was observed. The model, embeddings, OCR and UI made no outside connections." -ForegroundColor Green
    } else {
        Write-Host "RESULT: no non-local connections observed from prototype processes." -ForegroundColor Green
    }
} else {
    Write-Host "RESULT: $($unexpected.Count) unexpected outside connection(s) - investigate." -ForegroundColor Red
}
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
New-Item -ItemType Directory -Force -Path "evidence" | Out-Null
$out = "evidence\network_check_$stamp.txt"
"Expected cloud hosts: $($hosts -join ', ')" | Out-File $out
"Expected connections:" | Out-File -Append $out
$expected.GetEnumerator() | ForEach-Object { "$($_.Key)  [$($_.Value)]" } | Out-File -Append $out
"Unexpected connections:" | Out-File -Append $out
$unexpected.Keys | Out-File -Append $out
Write-Host "Saved $out"
