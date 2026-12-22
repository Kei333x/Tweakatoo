# Pester 3.4. The functions are taken from crash_analyzer.ps1 without running the script.
$source = (Resolve-Path (Join-Path $PSScriptRoot '..\..\crash_analyzer.ps1')).Path
$parseErrors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile($source, [ref]$null, [ref]$parseErrors)
function Get-Part([scriptblock]$filter) { $ast.Find($filter, $true).Extent.Text }
foreach ($name in 'L', 'Iso', 'Warn', 'Add-ReadError', 'EvData', 'ToInt64', 'Clean-Lines', 'Invoke-Native', 'Find-Bug', 'Describe-Bug', 'Bug-Query', 'RowsOut') {
  . ([scriptblock]::Create((Get-Part { param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq $name })))
}
. ([scriptblock]::Create((Get-Part { param($n) $n -is [System.Management.Automation.Language.AssignmentStatementAst] -and "$($n.Left)" -eq '$BugDb' })))
$types = @($ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.StringConstantExpressionAst] -and $n.Value -match 'public static class (ChildJob|CrashTests)' }, $true) | ForEach-Object { $_.Value })
$Lang = 'en'

Describe 'crash_analyzer.ps1 file' {
  It 'parses, is UTF-8 with BOM and uses CRLF only' {
    @($parseErrors).Count | Should Be 0
    $bytes = [IO.File]::ReadAllBytes($source)
    ($bytes[0..2] -join ' ') | Should Be '239 187 191'
    [regex]::Matches([Text.Encoding]::UTF8.GetString($bytes), '(?<!\r)\n').Count | Should Be 0
  }
  It 'refuses a number of days out of range' {
    { & $source -Days -5 -Mode quick } | Should Throw
    { & $source -Days 5000 -Mode quick } | Should Throw
  }
}

Describe 'RowsOut in report.json' {
  $fields = [regex]::Matches([IO.File]::ReadAllText($source), '(gpuLinks|whea|disks|dumpFiles|windbg) = (@?\(RowsOut \$\w+\))')
  It 'covers the five tables' { $fields.Count | Should Be 5 }
  foreach ($n in 0, 1, 2) {
    It "writes a list with $n row(s)" {
      $rows = @(1..3 | Select-Object -First $n | ForEach-Object { [pscustomobject]@{ A = $_ } })
      foreach ($f in $fields) {
        $value = & ([scriptblock]::Create("[ordered]@{ x = $($f.Groups[2].Value -replace '\$\w+', '$rows') }"))
        (ConvertTo-Json $value -Depth 6 -Compress) | Should Match '^\{"x":\['
        @((ConvertTo-Json $value -Depth 6 | ConvertFrom-Json).x).Count | Should Be $n
      }
    }
  }
}

Describe 'Describe-Bug' {
  It 'knows an ordinary code' { (Describe-Bug 0x9F 0)[0] | Should Be 'DRIVER_POWER_STATE_FAILURE' }
  It 'handles codes above 0x7FFFFFFF' {
    (Describe-Bug 3221226010 0)[0] | Should Be 'STATUS_SYSTEM_PROCESS_TERMINATED'
    (Describe-Bug 4294967295 0)[1] | Should Be 'driver'
    Bug-Query 3221226010 0 | Should Match '0xC000021A STATUS_SYSTEM'
  }
}

Describe 'EvData' {
  Mock Write-Host { }
  BeforeEach { $ReadErrors = [ordered]@{} }
  It 'marks and records an event that cannot be read' {
    $e = [pscustomobject]@{ ProviderName = 'P' } | Add-Member ScriptMethod ToXml { throw 'damaged' } -PassThru
    (EvData $e).ReadFailed | Should Be $true
    $ReadErrors.Count | Should Be 1
  }
  It 'reads the named values' {
    $e = [pscustomobject]@{ ProviderName = 'P' } | Add-Member ScriptMethod ToXml { '<Event><EventData><Data Name="BugcheckCode">159</Data></EventData></Event>' } -PassThru
    (EvData $e).BugcheckCode | Should Be '159'
    $ReadErrors.Count | Should Be 0
  }
}

Describe 'Invoke-Native' {
  $cmd = "$([Environment]::SystemDirectory)\cmd.exe"
  It 'returns the exit code and the lines' {
    $r = Invoke-Native $cmd '/c', 'echo one& echo two& exit 5' 20
    $r.Code | Should Be 5
    ($r.Lines -join '|') | Should Be 'one|two'
  }
  It 'stops a program that takes too long' {
    $clock = [Diagnostics.Stopwatch]::StartNew()
    $r = Invoke-Native "$([Environment]::SystemDirectory)\ping.exe" '-n', '30', '127.0.0.1' 1
    ($null -eq $r.Code) | Should Be $true
    $r.Problem | Should Match 'stopped'
    $clock.Elapsed.TotalSeconds | Should BeLessThan 10
  }
  It 'reports a program that does not exist' {
    $r = Invoke-Native 'C:\missing\nothing.exe' '-x' 5
    ($null -eq $r.Code) | Should Be $true
    $r.Problem | Should Not BeNullOrEmpty
  }
}

Describe 'A stopped analysis leaves nothing behind' {
  # A separate process, killed as the dashboard does
  function Start-Victim([string]$body) {
    $script = Join-Path $TestDrive "victim-$([guid]::NewGuid().ToString('N')).ps1"
    $code = ($types | ForEach-Object { "Add-Type -TypeDefinition @'`r`n$_`r`n'@" }) -join "`r`n"
    [IO.File]::WriteAllText($script, "$code`r`n$body")
    Start-Process powershell.exe -ArgumentList '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$script`"" -WindowStyle Hidden -PassThru
  }
  function Wait-Until([scriptblock]$test) { foreach ($i in 1..450) { if (& $test) { return $true }; Start-Sleep -Milliseconds 100 }; $false }
  It 'closes the child programs' {
    $file = Join-Path $TestDrive 'child.txt'
    $p = Start-Victim "if ([ChildJob]::Start()) { `$c = Start-Process ping.exe '-n 60 127.0.0.1' -WindowStyle Hidden -PassThru; [IO.File]::WriteAllText('$file', `$c.Id); Start-Sleep 60 }"
    Wait-Until { (Test-Path $file) -and (Get-Item $file).Length } | Should Be $true
    $child = [int](Get-Content $file)
    (Get-Process -Id $child).ProcessName | Should Be 'ping'
    $p.Kill()
    Wait-Until { -not (Get-Process -Id $child -ErrorAction SilentlyContinue) } | Should Be $true
  }
  It 'removes the file of the disk test' {
    $file = Join-Path $TestDrive 'crashtest-tmp.bin'
    $p = Start-Victim "[CrashTests]::DiskTest('$file', 256, 1000)"
    Wait-Until { Test-Path $file } | Should Be $true
    $p.Kill()
    Wait-Until { -not (Test-Path $file) } | Should Be $true
  }
  It 'still completes the disk test' {
    if (-not ('CrashTests' -as [type])) { Add-Type -TypeDefinition ($types | Where-Object { $_ -match 'CrashTests' }) }
    $r = [CrashTests]::DiskTest((Join-Path $TestDrive 'ok.bin'), 16, 2)
    ($r[2], $r[5], $r[6]) -join ' ' | Should Be '0 0 0'
  }
}

Describe 'chkdsk, DISM and SFC' {
  # This part of the script runs with every program replaced
  $text = [IO.File]::ReadAllText($source)
  $start = $text.IndexOf('  # ---- chkdsk'); $end = $text.IndexOf('  # ---- RAM and disk tests')
  $part = [scriptblock]::Create($text.Substring($start, $end - $start))
  function Step { }
  function Out-File { }
  function Add-Finding($sev, $title) { [void]$found.Add($title) }
  $CatAction = @{ system = '' }; $RawDir = $TestDrive; $SysDir = 'S:'
  BeforeEach { $Tests = [ordered]@{}; $found = New-Object Collections.ArrayList; $script:Ran = 0 }
  function Invoke-Native($exe, $arguments, $seconds) { $script:Ran++; $script:Answer }

  It 'does not run them, and reports no damage, without administrator rights' {
    $AsAdmin = $false
    . $part
    $script:Ran | Should Be 0
    $found.Count | Should Be 0
    @($Tests.Values | Where-Object { $_ -match 'administrator rights' }).Count | Should Be 3
  }
  It 'does not report damage when they were stopped by the time limit' {
    $AsAdmin = $true; $script:Answer = @{ Code = $null; Lines = @(); Problem = 'stopped after 30 minutes' }
    . $part
    $found.Count | Should Be 0
    @($Tests.Values | Where-Object { $_ -match '^not run: stopped' }).Count | Should Be 3
  }
  It 'reports the errors found' {
    $AsAdmin = $true; $script:Answer = @{ Code = 3; Lines = @(); Problem = '' }
    . $part
    $found.Count | Should Be 2
  }
  It 'reports success' {
    $AsAdmin = $true; $script:Answer = @{ Code = 0; Lines = @(); Problem = '' }
    . $part
    $found.Count | Should Be 0
    @($Tests.Values | Where-Object { $_ -match '^OK' }).Count | Should Be 3
  }
}

Describe 'Drivers often involved in blue screens' {
  $pattern = [regex]::Match([IO.File]::ReadAllText($source), "drvText\) -match '([^']+)'").Groups[1].Value
  It 'recognizes the real ones' {
    foreach ($d in 'aswSP AVAST Software', 'WinRing0_1_2_0', 'RTCore64', 'cpuz155', 'EasyAntiCheat_EOS', 'CorsairLLAccess64', 'AsIO3', 'x Lian Li') { $d | Should Match $pattern }
  }
  It 'ignores words that only contain a name' {
    foreach ($d in 'usbreset Laura Italian Systems', 'Basio Audio', 'x Taiwan Triot') { $d | Should Not Match $pattern }
  }
}
