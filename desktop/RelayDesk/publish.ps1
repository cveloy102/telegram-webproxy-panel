param([switch]$NoRestore)
$ErrorActionPreference='Stop'
Push-Location $PSScriptRoot
try {
    if (!$NoRestore) {
        dotnet restore App -r win-x64 -p:PublishSingleFile=true
        if ($LASTEXITCODE) {throw 'Restore failed'}
    }
    $version=([xml](Get-Content -LiteralPath 'App/RelayDesk.csproj' -Raw)).Project.PropertyGroup.Version
    $portable="out/$version/AutoTurnRelay.exe"
    dotnet publish App --no-restore -c Release -r win-x64 --self-contained -p:PublishSingleFile=true -p:IncludeNativeLibrariesForSelfExtract=true -p:EnableCompressionInSingleFile=true -p:DebugType=None -o "out/$version"
    if ($LASTEXITCODE) {throw 'Build failed'}
    $setup="out/AutoTurnRelay-$version-win-x64-Setup.exe"
    Copy-Item -LiteralPath $portable -Destination $setup -Force
    Get-FileHash -LiteralPath $setup,$portable | Format-Table -AutoSize
} finally {
    Pop-Location
}
