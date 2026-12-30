$ErrorActionPreference = 'Stop'
$base = 'http://127.0.0.1:5096/'
function Test-PanelTurnPreview {
    try {
        $page = Invoke-WebRequest -UseBasicParsing -Uri $base -TimeoutSec 2
        return ($page.Content.Contains('name="icon-server"') -and $page.Content.Contains('id="devicePack"') -or ($page.Content.Contains('name="icon-server"') -and $page.Content.Contains('PanelTURN-DevicePack-v1')))
    } catch { return $false }
}
if (-not (Test-PanelTurnPreview)) {
    $server = Start-Process -FilePath (Get-Command python).Source -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -ArgumentList 'icon_server.py' -PassThru
    Start-Sleep -Seconds 1
    if ($server.HasExited -or -not (Test-PanelTurnPreview)) { throw 'PanelTURN preview could not start on port 5096.' }
}
Start-Process -FilePath ($base + '#device-icons')
