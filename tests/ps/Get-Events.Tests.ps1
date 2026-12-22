# Pester 3.4. The function is taken from crash_analyzer.ps1 without running the script; Get-WinEvent is replaced.
$source = Join-Path $PSScriptRoot '..\..\crash_analyzer.ps1'
$ast = [System.Management.Automation.Language.Parser]::ParseFile((Resolve-Path $source).Path, [ref]$null, [ref]$null)
$function = $ast.Find({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'Get-Events' }, $true)
. ([scriptblock]::Create($function.Extent.Text))

Describe 'Get-Events' {
  $filter = @{ LogName = 'System'; Id = 41 }
  function Get-WinEvent {
    [CmdletBinding()]param($FilterHashtable, $LogName, $MaxEvents)
    $outcome = if ($LogName) { $script:Plain } else { $script:Filtered }
    if ($outcome -is [string]) { Write-Error $outcome -ErrorId "$outcome,Microsoft.PowerShell.Commands.GetWinEventCommand" } else { $outcome }
  }
  function Start-Sleep { }
  BeforeEach { $EventReadErrors = @{}; $script:Plain = 1 }

  It 'returns the events found' {
    $script:Filtered = 1, 2
    @(Get-Events $filter).Count | Should Be 2
    $EventReadErrors.Count | Should Be 0
  }
  It 'treats no matching events as an empty result' {
    $script:Filtered = 'NoMatchingEventsFound'
    @(Get-Events $filter).Count | Should Be 0
    $EventReadErrors.Count | Should Be 0
  }
  It 'treats a missing provider as an empty result' {
    $script:Filtered = 'NoMatchingProvidersFound'
    @(Get-Events $filter).Count | Should Be 0
    $EventReadErrors.Count | Should Be 0
  }
  It 'records a read failure' {
    $script:Filtered = 'RpcUnavailable'
    @(Get-Events $filter).Count | Should Be 0
    $EventReadErrors['System'] | Should Match 'RpcUnavailable'
  }
  It 'reads again after a temporary failure' {
    $script:Reads = 0
    function Get-WinEvent {
      [CmdletBinding()]param($FilterHashtable, $LogName, $MaxEvents)
      if (++$script:Reads -eq 1) { Write-Error 'busy' -ErrorId 'Insufficient system resources,Microsoft.PowerShell.Commands.GetWinEventCommand' } else { 1, 2 }
    }
    @(Get-Events $filter).Count | Should Be 2
    $EventReadErrors.Count | Should Be 0
  }
  It 'says so when only a part of the events was read' {
    $script:Notes = @()
    function L($en, $it) { $en }
    function Add-ReadError($what, $failure) { $script:Notes += "${what}: $failure" }
    $script:Filtered = 1, 2
    @(Get-Events $filter 2).Count | Should Be 2
    ($script:Notes -join ';') | Should Match 'System.*newest 2 events'
  }
  It 'records a permission failure hidden behind no matching events' {
    $script:Filtered = 'NoMatchingEventsFound'; $script:Plain = 'Unauthorized'
    @(Get-Events $filter).Count | Should Be 0
    $EventReadErrors['System'] | Should Match 'Unauthorized'
  }
}
