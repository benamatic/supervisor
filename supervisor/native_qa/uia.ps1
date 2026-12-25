$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$request = [Console]::In.ReadToEnd() | ConvertFrom-Json
$action = $request.action
$root = [System.Windows.Automation.AutomationElement]::RootElement
$condition = New-Object System.Windows.Automation.PropertyCondition(
    [System.Windows.Automation.AutomationElement]::ProcessIdProperty, [int]$request.pid)
$windows = $root.FindAll([System.Windows.Automation.TreeScope]::Children, $condition)
if ($action.operation -eq 'windows' -or $action.operation -eq 'elements') {
    $names = @($windows | ForEach-Object { $_.Current.Name })
    @{passed = $true; output = ($names -join "`n")} | ConvertTo-Json -Compress
    exit
}
if ($action.operation -eq 'screenshot') {
    Add-Type -AssemblyName System.Windows.Forms
    Add-Type -AssemblyName System.Drawing
    $bounds = [System.Windows.Forms.SystemInformation]::VirtualScreen
    $bitmap = New-Object System.Drawing.Bitmap $bounds.Width, $bounds.Height
    $graphics = [System.Drawing.Graphics]::FromImage($bitmap)
    $graphics.CopyFromScreen($bounds.Left, $bounds.Top, 0, 0, $bitmap.Size)
    $stream = New-Object System.IO.MemoryStream
    $bitmap.Save($stream, [System.Drawing.Imaging.ImageFormat]::Png)
    @{passed = $true; png_base64 = [Convert]::ToBase64String($stream.ToArray())} | ConvertTo-Json -Compress
    $graphics.Dispose(); $bitmap.Dispose(); $stream.Dispose()
    exit
}
$matches = @()
foreach ($window in $windows) {
    $id = New-Object System.Windows.Automation.PropertyCondition(
        [System.Windows.Automation.AutomationElement]::AutomationIdProperty, [string]$action.selector)
    $matches += @($window.FindAll([System.Windows.Automation.TreeScope]::Descendants, $id))
}
if ($matches.Count -ne 1) { throw 'Selector must identify exactly one element' }
$element = $matches[0]
switch ($action.operation) {
    'click' {
        # Invoke can block on providers that synchronously dispatch to the UI.
        # Deliver a real click to the uniquely identified interactive control.
        Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class SupervisorMouse {
    [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
    [DllImport("user32.dll")] public static extern void mouse_event(uint flags, uint x, uint y, uint data, UIntPtr extra);
}
'@
        $element.SetFocus()
        $point = $element.GetClickablePoint()
        if (![SupervisorMouse]::SetCursorPos([int]$point.X, [int]$point.Y)) { throw 'Cannot position cursor' }
        [SupervisorMouse]::mouse_event(2, 0, 0, 0, [UIntPtr]::Zero)
        [SupervisorMouse]::mouse_event(4, 0, 0, 0, [UIntPtr]::Zero)
    }
    'type' {
        $pattern = $element.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)
        $pattern.SetValue([string]$action.text)
    }
    'scroll' {
        $pattern = $element.GetCurrentPattern([System.Windows.Automation.ScrollPattern]::Pattern)
        $none = [System.Windows.Automation.ScrollAmount]::NoAmount
        $small = [System.Windows.Automation.ScrollAmount]::SmallIncrement
        $back = [System.Windows.Automation.ScrollAmount]::SmallDecrement
        switch ($action.direction) {
            'up' { $pattern.Scroll($none, $back) }
            'down' { $pattern.Scroll($none, $small) }
            'left' { $pattern.Scroll($back, $none) }
            'right' { $pattern.Scroll($small, $none) }
        }
    }
    'state' { @{passed = $true; output = $element.Current.Name} | ConvertTo-Json -Compress; exit }
    'assert' {
        $actual = [string]$element.Current.Name
        $expected = [string]$action.expected
        $passed = switch ($action.operator) {
            'equal' { $actual -ceq $expected }
            'contains' { $actual.Contains($expected) }
            'not_equal' { $actual -cne $expected }
        }
        @{passed = $passed; actual = $actual} | ConvertTo-Json -Compress
        exit
    }
    default { throw 'Unsupported action' }
}
@{passed = $true} | ConvertTo-Json -Compress
