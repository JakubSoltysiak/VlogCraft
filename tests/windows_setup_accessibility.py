"""Inspect isolated Setup layout probes without changing desktop-wide Windows settings."""
import argparse
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import subprocess
import time

from windows_installer_welcome import capture, controls, key, user, wait_controls
from windows_development_install import CODE
from windows_release import related_products


PROBE = r'''
using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Windows.Forms;
using VlogCraft.Setup;

internal static class LayoutProbe
{
    [DllImport("user32.dll")]
    private static extern bool SetProcessDpiAwarenessContext(IntPtr context);
    [DllImport("user32.dll")]
    private static extern IntPtr SendMessageW(IntPtr window, int message, IntPtr value, ref Box area);
    [DllImport("user32.dll")]
    private static extern uint GetDpiForWindow(IntPtr window);

    [StructLayout(LayoutKind.Sequential)]
    private struct Box
    {
        internal int Left, Top, Right, Bottom;
    }

    private static void AccessibleControls(Control parent, List<string> names)
    {
        foreach (Control child in parent.Controls)
        {
            if (child.Visible && child.TabStop && child.Enabled && !String.IsNullOrEmpty(child.AccessibilityObject.Name))
                names.Add(child.AccessibilityObject.Name + "\t" + child.AccessibilityObject.Role);
            AccessibleControls(child, names);
        }
    }

    [STAThread]
    private static int Main(string[] args)
    {
        SetProcessDpiAwarenessContext(new IntPtr(-4));
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        int target = Int32.Parse(args[0]);
        var fixture = new Installation(BuildIdentity.Embedded());
        using (var wizard = new Wizard(fixture, null, null))
        using (var ready = new Timer { Interval = 500 })
        {
            ready.Tick += delegate
            {
                ready.Stop();
                if (target > 0)
                {
                    var lower = Screen.FromHandle(wizard.Handle).WorkingArea;
                    int width = Math.Min(544 * target / 96, lower.Width - 48);
                    int height = Math.Min(392 * target / 96, lower.Height - 72);
                    int left = lower.Left + (lower.Width - width) / 2;
                    int top = lower.Top + (lower.Height - height) / 2;
                    var bounds = new Box { Left = left, Top = top, Right = left + width, Bottom = top + height };
                    SendMessageW(wizard.Handle, 0x02e0, new IntPtr(target | target << 16), ref bounds);
                    wizard.SetBounds(left, top, width, height);
                }
                var names = new List<string>();
                AccessibleControls(wizard, names);
                File.WriteAllText(args[1], GetDpiForWindow(wizard.Handle) + "," + wizard.ClientSize.Width + "," +
                    wizard.ClientSize.Height + "," + Palette.HighContrast + "\n" + String.Join("\n", names));
            };
            wizard.Shown += delegate { ready.Start(); };
            Application.Run(wizard);
            return wizard.ExitCode;
        }
    }
}
'''


class GuiThreadInfo(ctypes.Structure):
    _fields_ = [('size', wintypes.DWORD), ('flags', wintypes.DWORD),
                *((name, wintypes.HWND) for name in ('active', 'focus', 'capture', 'menu', 'move', 'caret')),
                ('caret_rectangle', wintypes.RECT)]


def focus_text(window):
    state = GuiThreadInfo()
    state.size = ctypes.sizeof(state)
    thread = user.GetWindowThreadProcessId(window, None)
    if not user.GetGUIThreadInfo(thread, ctypes.byref(state)):
        raise ctypes.WinError(ctypes.get_last_error())
    return next((title for handle, _, title in controls(window) if state.focus == handle), '')


def accessibility_controls(window):
    script = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$form = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]([Int64]$env:VLOGCRAFT_PROBE_HWND))
$nodes = $form.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
$rows = @(
    for ($i=0; $i -lt $nodes.Count; $i++) {
        $current = $nodes[$i].Current
        if ($current.Name) {
            @{ name = $current.Name; role = $current.ControlType.ProgrammaticName; enabled = $current.IsEnabled }
        }
    }
)
ConvertTo-Json -InputObject $rows -Compress
"""
    raw = subprocess.check_output(['powershell', '-NoProfile', '-Command', script],
                                  env=dict(os.environ, VLOGCRAFT_PROBE_HWND=str(window)), timeout=20)
    parsed = json.loads(raw)
    return parsed if isinstance(parsed, list) else [parsed]


def probe_binary(repository, receipt, folder, high_contrast):
    identity = json.loads(receipt.read_bytes())
    (folder/'layout-identity.json').write_text(json.dumps(identity), encoding='utf-8')
    (folder/'LayoutProbe.cs').write_text(PROBE, encoding='utf-8')
    source = repository/'packaging'/'setup'
    wizard = source/'Wizard.cs'
    if high_contrast:
        original = wizard.read_text(encoding='utf-8')
        predicate = 'HighContrast = SystemInformation.HighContrast;'
        assert original.count(predicate) == 1
        wizard = folder/'HighContrastProbe.cs'
        wizard.write_text(original.replace(predicate, 'HighContrast = true;'), encoding='utf-8')
    target = folder/('setup-contrast-probe.exe' if high_contrast else 'setup-dpi-probe.exe')
    compiler = Path(os.environ['SystemRoot'])/'Microsoft.NET'/'Framework64'/'v4.0.30319'/'csc.exe'
    resources = {
        'setup.identity': folder/'layout-identity.json',
        'setup.logo': repository/'web'/'branding'/'vlogcraft-256.png',
        'setup.notice': repository/'packaging'/'notice.rtf',
        'setup.third-party': repository/'THIRD_PARTY.md',
    }
    subprocess.run([
        str(compiler), '/nologo', '/target:winexe', '/platform:x64', '/codepage:65001', '/main:LayoutProbe',
        '/out:'+str(target), '/win32manifest:'+str(source/'setup.manifest'), '/reference:System.Web.Extensions.dll',
        '/win32icon:'+str(repository/'web'/'branding'/'vlogcraft-approved.ico'),
        *(f'/resource:{path},{name}' for name, path in resources.items()),
        str(folder/'LayoutProbe.cs'), str(wizard), str(source/'Maintenance.cs'),
    ], check=True)
    return target


def layout(exe, folder, name, simulated_dpi):
    evidence_file = folder/f'{name}-probe.txt'
    proc = subprocess.Popen([str(exe), str(simulated_dpi), str(evidence_file)], cwd=folder)
    try:
        hwnd, _ = wait_controls(proc.pid, texts=('Welcome to Setup', 'Installation folder', 'Create a desktop shortcut'),
                                button='Install')
        deadline = time.monotonic()+10
        fields = []
        while time.monotonic() < deadline:
            if evidence_file.exists():
                lines = evidence_file.read_text(encoding='utf-8').splitlines()
                fields = lines[0].split(',') if lines else []
                if len(fields) == 4 and len(lines) > 1:
                    break
            time.sleep(.025)
        actual, width, height, system_colors = fields
        seen = []
        for _ in range(7):
            key(hwnd, 0x09)
            time.sleep(.05)
            seen.append(focus_text(hwnd))
        mandatory = {'Create a desktop shortcut', 'License and notices…', 'Third-party licenses…', 'Install', 'Cancel'}
        assert mandatory.issubset(seen), seen
        names = dict(row.split('\t', 1) for row in lines[1:] if '\t' in row)
        assert mandatory.issubset(names), names
        exposed = accessibility_controls(hwnd)
        shot = capture(hwnd, folder/f'{name}.png', check=None)
        key(hwnd, 0x1B)
        result = proc.wait(timeout=20)
        assert result == 1602
        return {**shot, 'simulated_dpi': simulated_dpi or None, 'monitor_dpi': int(actual),
                'probed_client': [int(width), int(height)], 'forced_system_palette': system_colors == 'True',
                'native_keyboard_focus_order': seen, 'native_accessible_roles': names,
                'ui_automation_named_controls': exposed, 'escape_exit': result}
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=10)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ('frozen_source', 'receipt', 'results'):
        parser.add_argument(argument, type=Path)
    args = parser.parse_args()
    folder = args.results.resolve()
    folder.mkdir(parents=True, exist_ok=False)
    repository = args.frozen_source.resolve(strict=True)
    identity = json.loads(args.receipt.read_bytes())
    assert identity['upgradeCode'] == CODE and not related_products(CODE), 'Use a clean Development channel'
    ordinary = probe_binary(repository, args.receipt, folder, False)
    contrast = probe_binary(repository, args.receipt, folder, True)
    reports = {
        'smaller_dpi_layout': layout(ordinary, folder, 'simulated-125-percent', 120),
        'larger_dpi_layout': layout(ordinary, folder, 'simulated-200-percent', 192),
        'system_color_fallback': layout(contrast, folder, 'system-color-probe', 0),
    }
    (folder/'accessibility.json').write_text(json.dumps(reports, indent=2), encoding='utf-8')
    print(json.dumps(reports, indent=2))
