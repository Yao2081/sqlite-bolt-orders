$ErrorActionPreference = "Stop"
$containerArgs = $args
Push-Location -LiteralPath $PSScriptRoot
try {
    $null = Get-Command docker -ErrorAction Stop
    $file = "sqlite-bolt-amd64.tar.gz"
    $expected = (Get-Content -LiteralPath "image.sha256" -TotalCount 1).Split(" ")[0]
    if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $expected) {
        throw "Docker archive checksum mismatch."
    }
    docker image load -i $file
    if ($LASTEXITCODE -ne 0) { throw "Image load failed. Check Docker Desktop and Linux container mode." }
    $out = (New-Item -ItemType Directory -Path "rerun" -Force).FullName
    docker run --rm --network none -v "$($out):/results" sqlite-bolt:1.0 @containerArgs
    if ($LASTEXITCODE -ne 0) { throw "Container failed with exit code $LASTEXITCODE" }
} finally {
    Pop-Location
}
