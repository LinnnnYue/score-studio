#requires -Version 5.1
# Only run on a disposable x64 Windows VM without the system Visual C++ runtime.
# Run Baseline with the v0.3.17 installer, then Upgrade with v0.3.19 on the same VM.
[CmdletBinding()]
param(
    [ValidateSet('Baseline','Upgrade')][string]$PhaseName,
    [string]$SetupExe,
    [switch]$IsolatedGuest
)
$ErrorActionPreference = 'Stop'
if (!$IsolatedGuest -or !$PhaseName) { throw 'Specify -IsolatedGuest and -PhaseName in a disposable VM.' }
. (Join-Path $PSScriptRoot 'test_install_upgrade.ps1')
Assert-Administrator
$os = Assert-SupportedOs
$setup = Resolve-InstallerPath -Path $SetupExe -Label 'Setup'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$OutputEncoding = [Console]::OutputEncoding
$root = Join-Path $env:LOCALAPPDATA 'ScoreQA-Direct-019'
$dir = Join-Path $root '升级 验证#'
$inputPng = Join-Path $dir '单页.png'
$original = Join-Path $dir '保留.pdf'
$marker = Join-Path $root 'baseline.json'
$systemCrt = Join-Path $env:SystemRoot 'System32\msvcp140.dll'
if (Test-Path -LiteralPath $systemCrt) { throw 'Use a clean VM without system MSVCP140.dll. Do not remove system files.' }
Write-Host "OS=$($os.Build).$($os.Ubr) SYSTEM_CRT=absent PHASE=$PhaseName"
if ($PhaseName -eq 'Baseline') {
    if (@(Get-ScoreStudioUninstallEntries).Count -or (Test-Path -LiteralPath $root)) { throw 'Expected a clean snapshot' }
    Invoke-Installer -Path $setup -Arguments @('/S') -Label 'Baseline'
    Wait-ForInstallation -ExpectedVersion '0.3.17'
    $old = Assert-Installation '0.3.17' 'Baseline'
    [void](New-Item -ItemType Directory -Path $dir -Force)
    New-WhitePng $old.Python $inputPng
    $code = "import sys; from PIL import Image; Image.open(sys.argv[1]).save(sys.argv[2], 'PDF')"
    $fixture = Invoke-Native $old.Python @('-B','-X','utf8','-c',$code,$inputPng,$original)
    if ($fixture.ExitCode) { throw $fixture.Output }
    $broken = Invoke-Native $old.Python @('-B','-X','utf8',$old.SheetPipeline,'--input',$inputPng,'--output-dir',$dir,'--name','保留')
    if (!$broken.ExitCode -or $broken.Output -notmatch 'DLL|_extra|_mupdf' -or $broken.Output -notmatch 'pymupdf|fitz') {
        throw "Expected the old PDF binding to fail. Actual output: $($broken.Output)"
    }
    if (@(Get-ChildItem -LiteralPath $dir -Filter '*.pdf').Count -ne 1) { throw 'Old export left a partial PDF' }
    $hash = (Get-FileHash -LiteralPath $original).Hash
    @{directory=$old.Dir; hash=$hash} | ConvertTo-Json | Set-Content -LiteralPath $marker -Encoding UTF8
    Write-Host "REPRODUCED_MISSING_CRT old=0.3.17 hash=$hash"
    return
}
$state = Get-Content -LiteralPath $marker -Raw -Encoding UTF8 | ConvertFrom-Json
$before = Assert-Installation '0.3.17' 'Before'
if ($before.Dir -ne $state.directory) { throw 'Old installation changed' }
Invoke-Installer -Path $setup -Arguments @('/S','/UPDATE') -Label 'Direct upgrade'
Wait-ForInstallation -ExpectedVersion '0.3.19'
$new = Assert-Installation '0.3.19' 'After'
if ($new.Dir -ne $state.directory -or (Test-Path -LiteralPath $systemCrt)) { throw 'Installation scope changed' }
foreach ($dll in 'msvcp140.dll','msvcp140_1.dll','vcruntime140.dll','vcruntime140_1.dll') {
    [void](Assert-File $new.Dir "python_dist\$dll" $dll)
}
$export = Export-TestPdf $new.Python $new.SheetPipeline $inputPng $dir '保留' 'After'
if ($export.Path -eq $original -or $export.Pages -ne 1 -or (Get-FileHash -LiteralPath $original).Hash -ne $state.hash) {
    throw 'Original or new PDF did not pass verification'
}
[void](Assert-PdfReadable $new.Python $original 'Original')
Assert-Diagnose $new.Exe '0.3.19' $root
Write-Host "DIRECT_UPGRADE_OK new=0.3.19 system_crt=absent original=$($state.hash)"
