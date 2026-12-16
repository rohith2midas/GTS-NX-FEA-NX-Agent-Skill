param([string]$Model, [int]$WaitOpen = 150, [switch]$Save, [string]$Exe = "C:Program FilesmidasGTS NXNXGTmain.exe")
# Open a scratch copy of a .gts in its own GTS NX process, report the window title and any dialogs,
# optionally send File > Save, then stop that process only.
Add-Type @"
using System;
using System.Text;
using System.Collections.Generic;
using System.Runtime.InteropServices;
public class W {
  public delegate bool EnumProc(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc cb, IntPtr l);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetClassName(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, uint msg, IntPtr w, IntPtr l);
  public static List<string> List(uint pid) {
    var r = new List<string>();
    EnumWindows((h, l) => { uint p; GetWindowThreadProcessId(h, out p);
      if (p == pid && IsWindowVisible(h)) { var t = new StringBuilder(512); var c = new StringBuilder(256);
        GetWindowText(h, t, 512); GetClassName(h, c, 256); r.Add(h.ToInt64() + "|" + c + "|" + t); }
      return true; }, IntPtr.Zero);
    return r;
  }
}
"@
$exe = $Exe
$p = Start-Process -FilePath $exe -ArgumentList ('"' + $Model + '"') -PassThru
"started PID $($p.Id)"
$name = [IO.Path]::GetFileNameWithoutExtension($Model)
$opened = $false; $main = [IntPtr]::Zero
for ($i = 0; $i -lt $WaitOpen; $i++) {
  Start-Sleep -Seconds 1
  if ($p.HasExited) { "process exited early, code $($p.ExitCode)"; break }
  $w = [W]::List([uint32]$p.Id)
  $dlg = $w | Where-Object { $_ -match '\|#32770\|' }
  if ($dlg) { "dialog after $i s: $($dlg -join ' ; ')"; break }
  $t = $w | Where-Object { $_ -match [regex]::Escape("GTS NX - [$name") }
  if ($t) { "opened after $i s: $t"; $opened = $true; $main = [IntPtr][int64]($t.Split('|')[0]); break }
}
if (-not $opened -and -not $p.HasExited) { "windows at end: $(([W]::List([uint32]$p.Id)) -join ' ; ')" }
if ($opened) {
  Start-Sleep -Seconds 8
  "windows 8 s after open: $(([W]::List([uint32]$p.Id)) -join ' ; ')"
  if ($Save) {
    $before = (Get-Item $Model).LastWriteTime
    [void][W]::PostMessage($main, 0x0111, [IntPtr]57603, [IntPtr]::Zero)
    for ($i = 0; $i -lt 90; $i++) { Start-Sleep -Seconds 1; if ((Get-Item $Model).LastWriteTime -ne $before) { "saved after $i s"; break } }
    Start-Sleep -Seconds 6
    "windows after save: $(([W]::List([uint32]$p.Id)) -join ' ; ')"
    "file now: $((Get-Item $Model).Length) bytes, $((Get-Item $Model).LastWriteTime)"
  }
}
if (-not $p.HasExited) { Stop-Process -Id $p.Id -Force; "stopped PID $($p.Id)" }
