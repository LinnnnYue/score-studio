#requires -Version 5.1
<#
.SYNOPSIS
  Score Studio NSIS 新装/升级验收（仅限干净、可丢弃的 Windows 10/11 x64 虚拟机）。

.DESCRIPTION
  Fresh   : 在空白 VM 上静默安装 Candidate（v0.3.18）并验收。
  Upgrade : 先静默安装 Previous（v0.3.17），导出旧 PDF 并记录 SHA-256；
            再以 /S /UPDATE 静默升级 Candidate（v0.3.18），核对旧 PDF 哈希未变。
  脚本只读注册表查找卸载项与安装目录，不写注册表、不卸载、不删除安装。
  仅调用安装器、内置 Python、内置 Node、sheet_pipeline.py 与 score-studio.exe --diagnose。

.PARAMETER Previous
  已校验的 v0.3.17 x64 安装 EXE 绝对路径。

.PARAMETER Candidate
  已校验的 v0.3.18 x64 安装 EXE 绝对路径。

.PARAMETER Scenario
  Fresh 或 Upgrade。

.PARAMETER DisposableVM
  必须显式传入，确认当前是空白、可丢弃的 Windows 10/11 虚拟机。

.EXAMPLE
  .\tests\test_install_upgrade.ps1 -Previous C:\pkg\v0.3.17.exe -Candidate C:\pkg\v0.3.18.exe -Scenario Upgrade -DisposableVM
#>
[CmdletBinding()]
param(
    [string]$Previous = '',
    [string]$Candidate = '',
    [string]$Scenario = '',
    [switch]$DisposableVM
)

$script:ExpectedPreviousVersion = '0.3.17'
$script:ExpectedCandidateVersion = '0.3.18'
$script:UninstallRoots = @(
    [pscustomobject]@{ Hive = 'HKLM'; View = '64'; Path = 'Registry::HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall' },
    [pscustomobject]@{ Hive = 'HKLM'; View = '32'; Path = 'Registry::HKEY_LOCAL_MACHINE\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall' },
    [pscustomobject]@{ Hive = 'HKCU'; View = '64'; Path = 'Registry::HKEY_CURRENT_USER\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall' },
    [pscustomobject]@{ Hive = 'HKCU'; View = '32'; Path = 'Registry::HKEY_CURRENT_USER\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall' }
)

function Write-Step {
    param([string]$Message)
    Write-Host "[STEP] $Message"
}

function Write-Info {
    param([string]$Message)
    Write-Host "[INFO] $Message"
}

function Resolve-InstallerPath {
    param([string]$Path, [string]$Label)
    if ([string]::IsNullOrWhiteSpace($Path)) {
        throw "$Label 路径为空；请传入已校验安装 EXE 的绝对路径。"
    }
    if (-not [System.IO.Path]::IsPathRooted($Path)) {
        throw "$Label 必须是绝对路径: $Path"
    }
    if ([System.IO.Path]::GetExtension($Path).ToLowerInvariant() -ne '.exe') {
        throw "$Label 必须是 .exe: $Path"
    }
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw "$Label 不存在或不是文件: $Path"
    }
    return [System.IO.Path]::GetFullPath($Path)
}

function Assert-Administrator {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object Security.Principal.WindowsPrincipal -ArgumentList $identity
    if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw '必须以管理员身份运行（NSIS perMachine 安装需要管理员权限）。'
    }
}

function Assert-SupportedOs {
    if (-not [Environment]::Is64BitOperatingSystem) {
        throw '仅支持 64 位 Windows 10/11。'
    }
    if (-not [Environment]::Is64BitProcess) {
        throw '请使用 64 位 PowerShell 运行（不要使用 SysWOW64 下的 32 位 PowerShell）。'
    }
    $cv = Get-ItemProperty -LiteralPath 'Registry::HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Windows NT\CurrentVersion' -ErrorAction Stop
    $build = 0
    [void][int]::TryParse([string]$cv.CurrentBuildNumber, [ref]$build)
    $installationType = [string]$cv.InstallationType
    if ($installationType -ne 'Client') {
        throw "仅支持 Windows 10/11 客户端，当前 InstallationType=$installationType。"
    }
    if ($build -lt 10240) {
        throw "仅支持 Windows 10/11（Build >= 10240），当前 Build=$build。"
    }
    return [pscustomobject]@{
        ProductName = [string]$cv.ProductName
        DisplayVersion = [string]$cv.DisplayVersion
        Build = $build
        Ubr = [string]$cv.UBR
        VersionString = [System.Environment]::OSVersion.VersionString
    }
}

function Get-ScoreStudioUninstallEntries {
    $found = New-Object System.Collections.ArrayList
    foreach ($root in $script:UninstallRoots) {
        if (-not (Test-Path -LiteralPath $root.Path)) { continue }
        $children = Get-ChildItem -LiteralPath $root.Path -ErrorAction SilentlyContinue
        foreach ($child in $children) {
            $props = Get-ItemProperty -LiteralPath $child.PSPath -ErrorAction SilentlyContinue
            if ($null -eq $props) { continue }
            $displayName = $props.PSObject.Properties['DisplayName']
            if ($null -eq $displayName -or [string]$displayName.Value -ne 'Score Studio') { continue }
            [void]$found.Add([pscustomobject]@{
                Hive = $root.Hive
                View = $root.View
                KeyPath = $child.PSPath
                DisplayName = [string]$displayName.Value
                DisplayVersion = [string]$props.DisplayVersion
                InstallLocation = [string]$props.InstallLocation
                DisplayIcon = [string]$props.DisplayIcon
                UninstallString = [string]$props.UninstallString
            })
        }
    }
    return $found.ToArray()
}

function Get-SingleUninstallEntry {
    $entries = @(Get-ScoreStudioUninstallEntries)
    if ($entries.Count -eq 0) {
        throw '未找到 DisplayName=Score Studio 的卸载项。'
    }
    if ($entries.Count -gt 1) {
        $locations = ($entries | ForEach-Object { "$($_.Hive) $($_.View)位 $($_.KeyPath)" }) -join '; '
        throw "找到多个 Score Studio 卸载项（$($entries.Count) 个）: $locations"
    }
    return $entries[0]
}

function ConvertTo-NormalizedVersion {
    param([string]$Text)
    if ([string]::IsNullOrWhiteSpace($Text)) { return $null }
    $match = [regex]::Match($Text, '\d+(?:\.\d+){1,3}')
    if (-not $match.Success) { return $null }
    try { return [version]$match.Value } catch { return $null }
}

function Assert-VersionEquals {
    param([string]$Actual, [string]$Expected, [string]$Label)
    $a = ConvertTo-NormalizedVersion $Actual
    $e = ConvertTo-NormalizedVersion $Expected
    if ($null -eq $a -or $null -eq $e) {
        throw "$Label 版本无法解析: 实际 '$Actual'，期望 '$Expected'。"
    }
    if ($a.Major -ne $e.Major -or $a.Minor -ne $e.Minor -or $a.Build -ne $e.Build) {
        throw "$Label 版本不符: 实际 '$Actual'，期望 '$Expected'。"
    }
}

function Get-InstallDirectory {
    param($Entry)
    $rawValues = @($Entry.InstallLocation, $Entry.DisplayIcon, $Entry.UninstallString)
    foreach ($raw in $rawValues) {
        if ([string]::IsNullOrWhiteSpace([string]$raw)) { continue }
        $text = ([string]$raw).Trim()
        if ($text.StartsWith('"')) {
            $end = $text.IndexOf('"', 1)
            if ($end -gt 1) { $text = $text.Substring(1, $end - 1) }
        } else {
            $match = [regex]::Match($text, '^(.*\.exe)')
            if ($match.Success) { $text = $match.Groups[1].Value }
        }
        $dir = $null
        if ($text -match '\.exe$') {
            $dir = Split-Path -Parent $text
        } else {
            $dir = $text
        }
        if (-not [string]::IsNullOrWhiteSpace($dir) -and (Test-Path -LiteralPath $dir -PathType Container)) {
            return (Resolve-Path -LiteralPath $dir).ProviderPath
        }
    }
    throw '无法从卸载项解析安装目录（InstallLocation/DisplayIcon/UninstallString 均无效）。'
}

function Assert-File {
    param([string]$Root, [string]$RelativePath, [string]$Label)
    $full = Join-Path $Root $RelativePath
    if (-not (Test-Path -LiteralPath $full -PathType Leaf)) {
        throw "缺少 ${Label}: $full"
    }
    $item = Get-Item -LiteralPath $full
    if ($item.Length -le 0) {
        throw "$Label 为空文件: $full"
    }
    return $item.FullName
}

function Invoke-Native {
    param([string]$FilePath, [string[]]$Arguments)
    $old = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $lines = & $FilePath @Arguments 2>&1 | ForEach-Object { "$_" }
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $old
    }
    return [pscustomobject]@{
        ExitCode = $code
        Output = (@($lines) -join [Environment]::NewLine)
    }
}

function Invoke-Installer {
    param([string]$Path, [string[]]$Arguments, [string]$Label)
    Write-Step ("{0}: {1} {2}" -f $Label, $Path, ($Arguments -join ' '))
    $process = Start-Process -FilePath $Path -ArgumentList $Arguments -Wait -PassThru -WindowStyle Hidden -ErrorAction Stop
    if ($null -ne $process) { $process.WaitForExit() }
    if ($null -eq $process -or $null -eq $process.ExitCode -or $process.ExitCode -ne 0) {
        $code = if ($null -ne $process) { $process.ExitCode } else { 'null' }
        throw "$Label 失败，安装器退出码 $code（期望 0）。"
    }
    Write-Info "$Label 完成，退出码 0。"
}

function Wait-ForInstallation {
    param([string]$ExpectedVersion, [int]$TimeoutSeconds = 30)
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    $lastError = ''
    do {
        try {
            $entry = Get-SingleUninstallEntry
            $actual = ConvertTo-NormalizedVersion $entry.DisplayVersion
            $expected = ConvertTo-NormalizedVersion $ExpectedVersion
            if ($null -ne $actual -and $null -ne $expected -and $actual.Major -eq $expected.Major -and $actual.Minor -eq $expected.Minor -and $actual.Build -eq $expected.Build) {
                $dir = Get-InstallDirectory $entry
                $exe = Join-Path $dir 'score-studio.exe'
                if (Test-Path -LiteralPath $exe -PathType Leaf) { return }
                $lastError = "主程序尚未就绪: $exe"
            } else {
                $lastError = "卸载项版本仍为 $($entry.DisplayVersion)，等待 $ExpectedVersion"
            }
        } catch {
            $lastError = $_.Exception.Message
        }
        Start-Sleep -Seconds 1
    } while ((Get-Date) -lt $deadline)
    throw "等待安装结果超时（$TimeoutSeconds 秒）: $lastError"
}

function Assert-Installation {
    param([string]$ExpectedVersion, [string]$Phase)
    Write-Step "$Phase 核对安装结果"
    $entry = Get-SingleUninstallEntry
    Assert-VersionEquals $entry.DisplayVersion $ExpectedVersion "$Phase 卸载项 DisplayVersion"
    $dir = Get-InstallDirectory $entry
    Write-Info "$Phase 卸载项: $($entry.Hive) $($entry.View)位 $($entry.KeyPath)"
    Write-Info "$Phase 安装目录: $dir"

    $exe = Assert-File $dir 'score-studio.exe' '主程序'
    $versionInfo = (Get-Item -LiteralPath $exe).VersionInfo
    Assert-VersionEquals $versionInfo.FileVersion $ExpectedVersion "$Phase 主程序 FileVersion"
    Assert-VersionEquals $versionInfo.ProductVersion $ExpectedVersion "$Phase 主程序 ProductVersion"
    Write-Info "$Phase 主程序版本: FileVersion=$($versionInfo.FileVersion), ProductVersion=$($versionInfo.ProductVersion)"

    $python = Assert-File $dir 'python_dist\python.exe' '内置 Python'
    $node = Assert-File $dir 'ccmz-engine\node.exe' '内置 Node.js'
    foreach ($scriptName in @('sheet_pipeline.py', 'library_ops.py', 'jianpu_render.py', 'chord_diagram.py')) {
        [void](Assert-File $dir $scriptName "脚本 $scriptName")
    }

    $pyResult = Invoke-Native -FilePath $python -Arguments @('--version')
    $pythonVersion = $pyResult.Output.Trim()
    if ($pyResult.ExitCode -ne 0 -or $pythonVersion -notmatch 'Python\s+\d') {
        throw "$Phase 内置 Python 无法运行（退出码 $($pyResult.ExitCode)）: $pythonVersion"
    }
    $nodeResult = Invoke-Native -FilePath $node -Arguments @('--version')
    $nodeVersion = $nodeResult.Output.Trim()
    if ($nodeResult.ExitCode -ne 0 -or $nodeVersion -notmatch '^v\d') {
        throw "$Phase 内置 Node 无法运行（退出码 $($nodeResult.ExitCode)）: $nodeVersion"
    }
    Write-Info "$Phase 内置 Python: $pythonVersion; 内置 Node: $nodeVersion"

    return [pscustomobject]@{
        Entry = $entry
        Dir = $dir
        Exe = $exe
        Python = $python
        Node = $node
        SheetPipeline = (Join-Path $dir 'sheet_pipeline.py')
    }
}

function New-WhitePng {
    param([string]$Python, [string]$Path)
    $code = "import sys; from PIL import Image; Image.new('RGB', (120, 160), 'white').save(sys.argv[1], 'PNG')"
    $result = Invoke-Native -FilePath $Python -Arguments @('-B', '-X', 'utf8', '-c', $code, $Path)
    if ($result.ExitCode -ne 0) {
        throw "内置 Python 创建白图失败（退出码 $($result.ExitCode)）: $($result.Output)"
    }
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw "白图未生成: $Path"
    }
}

function Assert-PdfReadable {
    param([string]$Python, [string]$Pdf, [string]$Label)
    $code = "import sys, fitz; d = fitz.open(sys.argv[1]); n = d.page_count; d.close(); print(n)"
    $result = Invoke-Native -FilePath $Python -Arguments @('-B', '-X', 'utf8', '-c', $code, $Pdf)
    if ($result.ExitCode -ne 0) {
        throw "$Label 无法读取（退出码 $($result.ExitCode)）: $($result.Output)"
    }
    $last = ($result.Output -split '\r?\n' | Where-Object { $_.Trim() -ne '' } | Select-Object -Last 1)
    $pages = 0
    if (-not [int]::TryParse(([string]$last).Trim(), [ref]$pages) -or $pages -lt 1) {
        throw "$Label 页数无效: $($result.Output)"
    }
    return $pages
}

function Export-TestPdf {
    param(
        [string]$Python,
        [string]$SheetPipeline,
        [string]$Png,
        [string]$OutDir,
        [string]$Name,
        [string]$Phase
    )
    $result = Invoke-Native -FilePath $Python -Arguments @('-B', '-X', 'utf8', $SheetPipeline, '--input', $Png, '--output-dir', $OutDir, '--name', $Name)
    if ($result.ExitCode -ne 0) {
        throw "$Phase 导出 PDF 失败（退出码 $($result.ExitCode)）: $($result.Output)"
    }
    $line = ($result.Output -split '\r?\n' | Where-Object { $_ -like 'SCORE_RESULT=*' } | Select-Object -Last 1)
    if ([string]::IsNullOrWhiteSpace($line)) {
        throw "$Phase 未输出 SCORE_RESULT=: $($result.Output)"
    }
    $jsonText = $line.Substring('SCORE_RESULT='.Length)
    try {
        $parsed = $jsonText | ConvertFrom-Json
    } catch {
        throw "$Phase SCORE_RESULT JSON 无效: $line"
    }
    $pdf = [string]$parsed.path
    if ([string]::IsNullOrWhiteSpace($pdf) -or -not (Test-Path -LiteralPath $pdf -PathType Leaf)) {
        throw "$Phase 输出 PDF 不存在: $pdf"
    }
    $pdf = (Resolve-Path -LiteralPath $pdf).ProviderPath
    $expectedParent = (Resolve-Path -LiteralPath $OutDir).ProviderPath
    if ((Split-Path -Parent $pdf) -ne $expectedParent) {
        throw "$Phase 输出 PDF 不在指定中文目录: $pdf"
    }
    if ([System.IO.Path]::GetExtension($pdf).ToLowerInvariant() -ne '.pdf') {
        throw "$Phase 输出不是 PDF: $pdf"
    }
    $pages = Assert-PdfReadable $Python $pdf "$Phase PDF"
    $hash = (Get-FileHash -LiteralPath $pdf -Algorithm SHA256).Hash
    Write-Info "$Phase PDF 可读: $pdf（$pages 页，SHA-256=$hash）"
    return [pscustomobject]@{ Path = $pdf; Hash = $hash; Pages = $pages }
}

function Assert-Diagnose {
    param([string]$Exe, [string]$ExpectedVersion, [string]$WorkDir)
    Write-Step '运行 --diagnose'
    $stdout = Join-Path $WorkDir 'diagnose.stdout.json'
    $stderr = Join-Path $WorkDir 'diagnose.stderr.txt'
    $process = Start-Process -FilePath $Exe -ArgumentList '--diagnose' -Wait -PassThru -WindowStyle Hidden -RedirectStandardOutput $stdout -RedirectStandardError $stderr -ErrorAction Stop
    if ($null -ne $process) { $process.WaitForExit() }
    $raw = ''
    if (Test-Path -LiteralPath $stdout) {
        $raw = [string](Get-Content -LiteralPath $stdout -Raw -Encoding UTF8 -ErrorAction SilentlyContinue)
    }
    $err = ''
    if (Test-Path -LiteralPath $stderr) {
        $err = [string](Get-Content -LiteralPath $stderr -Raw -Encoding UTF8 -ErrorAction SilentlyContinue)
    }
    if ($null -eq $process -or $null -eq $process.ExitCode -or $process.ExitCode -ne 0) {
        $code = if ($null -ne $process) { $process.ExitCode } else { 'null' }
        throw "--diagnose 退出码 $code（期望 0）。stdout: $raw stderr: $err"
    }
    $line = ($raw -split '\r?\n' | Where-Object { $_.Trim().StartsWith('{') } | Select-Object -Last 1)
    if ([string]::IsNullOrWhiteSpace($line)) {
        throw "--diagnose 未输出 JSON。stdout: $raw stderr: $err"
    }
    try {
        $data = $line | ConvertFrom-Json
    } catch {
        throw "--diagnose JSON 无法解析: $line"
    }
    if ($data.ok -ne $true) {
        throw "--diagnose ok 不为 true: $line"
    }
    Assert-VersionEquals ([string]$data.version) $ExpectedVersion '--diagnose version'
    if ($null -ne $data.missing -and @($data.missing).Count -gt 0) {
        throw "--diagnose missing 非空: $($data.missing -join ', ')"
    }
    foreach ($checkId in @('python', 'ccmz_engine')) {
        $status = [string]$data.checks.$checkId
        if ($status -ne 'ok') {
            throw "--diagnose checks.$checkId=$status（期望 ok）: $line"
        }
    }
    Write-Info "--diagnose 通过: version=$($data.version), ok=$($data.ok), webview2=$($data.webview2)"
}

function Invoke-Acceptance {
    param(
        [string]$Previous,
        [string]$Candidate,
        [string]$Scenario,
        [bool]$DisposableVM
    )
    $ErrorActionPreference = 'Stop'
    $utf8 = New-Object System.Text.UTF8Encoding($false)
    [Console]::OutputEncoding = $utf8
    $OutputEncoding = $utf8

    try {
        if (-not $DisposableVM) {
            throw '必须显式传入 -DisposableVM，确认当前是空白、可丢弃的 Windows 10/11 虚拟机。'
        }
        if ($Scenario -notin @('Fresh', 'Upgrade')) {
            throw "必须指定 -Scenario Fresh 或 Upgrade，当前 '$Scenario'。"
        }
        Assert-Administrator
        $os = Assert-SupportedOs
        $previousPath = Resolve-InstallerPath -Path $Previous -Label 'Previous'
        $candidatePath = Resolve-InstallerPath -Path $Candidate -Label 'Candidate'

        Write-Info "OS: $($os.ProductName) $($os.DisplayVersion) Build $($os.Build).$($os.Ubr) ($($os.VersionString))"
        Write-Info "场景: $Scenario"
        Write-Info "Previous: $previousPath"
        Write-Info "Candidate: $candidatePath"
        Write-Info '仅限空白、可丢弃的 Windows 10/11 x64 虚拟机；不卸载、不删除安装、不写注册表。'

        $existing = @(Get-ScoreStudioUninstallEntries)
        if ($existing.Count -gt 0) {
            $locations = ($existing | ForEach-Object { "$($_.Hive) $($_.View)位 $($_.KeyPath)" }) -join '; '
            throw "检测到已存在的 Score Studio 卸载项，拒绝在非空白环境继续: $locations"
        }
        Write-Info '已确认 HKLM/HKCU 的 32/64 位卸载项中均无 Score Studio。'

        $work = Join-Path ([System.IO.Path]::GetTempPath()) ("ScoreStudio-验收-" + [guid]::NewGuid().ToString('N'))
        New-Item -ItemType Directory -Path $work -Force | Out-Null
        Write-Info "临时工作目录: $work"

        if ($Scenario -eq 'Fresh') {
            Invoke-Installer -Path $candidatePath -Arguments @('/S') -Label '安装 Candidate v0.3.18'
            Wait-ForInstallation -ExpectedVersion $script:ExpectedCandidateVersion
            $state = Assert-Installation -ExpectedVersion $script:ExpectedCandidateVersion -Phase 'Fresh'
            $roundDir = Join-Path $work 'fresh'
            New-Item -ItemType Directory -Path $roundDir -Force | Out-Null
            $outDir = Join-Path $roundDir '输出 曲谱#验收'
            New-Item -ItemType Directory -Path $outDir -Force | Out-Null
            $png = Join-Path $roundDir '纯白 图片#输入.png'
            New-WhitePng -Python $state.Python -Path $png
            [void](Export-TestPdf -Python $state.Python -SheetPipeline $state.SheetPipeline -Png $png -OutDir $outDir -Name '新装验收 曲谱' -Phase 'Fresh')
            Assert-Diagnose -Exe $state.Exe -ExpectedVersion $script:ExpectedCandidateVersion -WorkDir $roundDir
        } else {
            Invoke-Installer -Path $previousPath -Arguments @('/S') -Label '安装 Previous v0.3.17'
            Wait-ForInstallation -ExpectedVersion $script:ExpectedPreviousVersion
            $before = Assert-Installation -ExpectedVersion $script:ExpectedPreviousVersion -Phase 'Upgrade-第一轮'
            $round1 = Join-Path $work 'upgrade-before'
            New-Item -ItemType Directory -Path $round1 -Force | Out-Null
            $outDir1 = Join-Path $round1 '输出 曲谱#验收'
            New-Item -ItemType Directory -Path $outDir1 -Force | Out-Null
            $png1 = Join-Path $round1 '纯白 图片#输入.png'
            New-WhitePng -Python $before.Python -Path $png1
            $oldPdf = Export-TestPdf -Python $before.Python -SheetPipeline $before.SheetPipeline -Png $png1 -OutDir $outDir1 -Name '升级前 曲谱' -Phase 'Upgrade-第一轮'

            Invoke-Installer -Path $candidatePath -Arguments @('/S', '/UPDATE') -Label '升级 Candidate v0.3.18'
            Wait-ForInstallation -ExpectedVersion $script:ExpectedCandidateVersion
            $after = Assert-Installation -ExpectedVersion $script:ExpectedCandidateVersion -Phase 'Upgrade-第二轮'
            if ($before.Dir -ne $after.Dir) {
                throw "升级前后安装目录不一致: $($before.Dir) -> $($after.Dir)"
            }
            Write-Info "升级前后安装目录一致: $($after.Dir)"

            if (-not (Test-Path -LiteralPath $oldPdf.Path -PathType Leaf)) {
                throw "升级后旧 PDF 不存在: $($oldPdf.Path)"
            }
            $oldHashAfter = (Get-FileHash -LiteralPath $oldPdf.Path -Algorithm SHA256).Hash
            if ($oldHashAfter -ne $oldPdf.Hash) {
                throw "旧 PDF 内容哈希在升级后发生变化: $($oldPdf.Hash) -> $oldHashAfter"
            }
            [void](Assert-PdfReadable -Python $after.Python -Pdf $oldPdf.Path -Label '升级后旧 PDF')
            Write-Info "旧 PDF 哈希未变: $oldHashAfter"

            $round2 = Join-Path $work 'upgrade-after'
            New-Item -ItemType Directory -Path $round2 -Force | Out-Null
            $outDir2 = Join-Path $round2 '输出 曲谱#验收'
            New-Item -ItemType Directory -Path $outDir2 -Force | Out-Null
            $png2 = Join-Path $round2 '纯白 图片#输入.png'
            New-WhitePng -Python $after.Python -Path $png2
            [void](Export-TestPdf -Python $after.Python -SheetPipeline $after.SheetPipeline -Png $png2 -OutDir $outDir2 -Name '升级后 曲谱' -Phase 'Upgrade-第二轮')

            Assert-Diagnose -Exe $after.Exe -ExpectedVersion $script:ExpectedCandidateVersion -WorkDir $round2
        }

        Write-Host "[OK] 验收通过：场景 $Scenario，最终版本 $($script:ExpectedCandidateVersion)。"
        return 0
    } catch {
        Write-Host "[FAIL] $($_.Exception.Message)" -ForegroundColor Red
        return 1
    }
}

if ($MyInvocation.InvocationName -ne '.') {
    exit (Invoke-Acceptance -Previous $Previous -Candidate $Candidate -Scenario $Scenario -DisposableVM ([bool]$DisposableVM))
}
