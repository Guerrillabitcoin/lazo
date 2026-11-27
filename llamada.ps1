# LaZoo 0.80: detecta una llamada en este PC (ventanas y sesiones de audio).
# Solo lectura: no pausa nada, no cambia el volumen, no trae ventanas al frente.
# Una línea JSON cada 400 ms; se cierra si LaZoo se cierra.
param([int]$Parent = 0, [int]$Ms = 400)
$ErrorActionPreference = 'Continue'
[Console]::OutputEncoding = [Text.Encoding]::UTF8

$audioOk = $false
try {
  Add-Type @"
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Runtime.InteropServices;

public static class LazoAudio {
  public const int eRender = 0, eCapture = 1, eAll = 2;
  public const int DEVICE_STATE_ACTIVE = 1;
  public const int CLSCTX_ALL = 23;

  [ComImport, Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IMMDeviceEnumerator {
    int EnumAudioEndpoints(int dataFlow, int stateMask, out IMMDeviceCollection devices);
    int GetDefaultAudioEndpoint(int dataFlow, int role, out IMMDevice device);
    int GetDevice([MarshalAs(UnmanagedType.LPWStr)] string id, out IMMDevice device);
    int RegisterEndpointNotificationCallback(IntPtr client);
    int UnregisterEndpointNotificationCallback(IntPtr client);
  }

  [ComImport, Guid("0BD7A1BE-7A1A-44DB-8397-CC5392387C5E"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IMMDeviceCollection {
    int GetCount(out int count);
    int Item(int index, out IMMDevice device);
  }

  [ComImport, Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IMMDevice {
    int Activate(ref Guid iid, int clsCtx, IntPtr parms, [MarshalAs(UnmanagedType.IUnknown)] out object iface);
    int OpenPropertyStore(int access, out IntPtr store);
    int GetId(out IntPtr id);
    int GetState(out int state);
  }

  [ComImport, Guid("77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IAudioSessionManager2 {
    int GetAudioSessionControl(IntPtr guid, int flags, out IntPtr control);
    int GetSimpleAudioVolume(IntPtr guid, int flags, out IntPtr volume);
    int GetSessionEnumerator(out IAudioSessionEnumerator enumerator);
    int RegisterSessionNotification(IntPtr n);
    int UnregisterSessionNotification(IntPtr n);
    int RegisterDuckNotification([MarshalAs(UnmanagedType.LPWStr)] string id, IntPtr n);
    int UnregisterDuckNotification(IntPtr n);
  }

  [ComImport, Guid("E2F5BB11-0570-40CA-ACDD-3AA01277DEE8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IAudioSessionEnumerator {
    int GetCount(out int count);
    int GetSession(int index, out IAudioSessionControl control);
  }

  [ComImport, Guid("F4B1A599-7266-4319-A8BA-D2B174FD73EC"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IAudioSessionControl {
    int GetState(out int state);
    int GetDisplayName(out IntPtr name);
    int SetDisplayName(IntPtr n, IntPtr ev);
    int GetIconPath(out IntPtr path);
    int SetIconPath(IntPtr n, IntPtr ev);
    int GetGroupingParam(out Guid g);
    int SetGroupingParam(ref Guid g, IntPtr ev);
    int RegisterAudioSessionNotification(IntPtr n);
    int UnregisterAudioSessionNotification(IntPtr n);
  }

  [ComImport, Guid("BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IAudioSessionControl2 {
    int GetState(out int state);
    int GetDisplayName(out IntPtr name);
    int SetDisplayName(IntPtr n, IntPtr ev);
    int GetIconPath(out IntPtr path);
    int SetIconPath(IntPtr n, IntPtr ev);
    int GetGroupingParam(out Guid g);
    int SetGroupingParam(ref Guid g, IntPtr ev);
    int RegisterAudioSessionNotification(IntPtr n);
    int UnregisterAudioSessionNotification(IntPtr n);
    int GetSessionIdentifier(out IntPtr id);
    int GetSessionInstanceIdentifier(out IntPtr id);
    int GetProcessId(out uint pid);
    int IsSystemSoundsSession();
    int SetDuckingPreference(int prefer);
  }

  [ComImport, Guid("BCDE0395-E52F-467C-8E3D-C45792916946")]
  class MMDeviceEnumeratorCom {}

  static string ProcName(uint pid) {
    if (pid == 0) return "";
    try { return Process.GetProcessById((int)pid).ProcessName; }
    catch { return ""; }
  }

  static void AddActive(IMMDevice dev, int flow, List<string> acc) {
    if (dev == null) return;
    try {
      Guid iid = new Guid("77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F");
      object raw;
      if (dev.Activate(ref iid, CLSCTX_ALL, IntPtr.Zero, out raw) != 0 || raw == null) return;
      IAudioSessionManager2 mgr = (IAudioSessionManager2)raw;
      IAudioSessionEnumerator en;
      if (mgr.GetSessionEnumerator(out en) != 0 || en == null) return;
      int n;
      en.GetCount(out n);
      string tag = (flow == eCapture) ? "c" : "r";
      for (int i = 0; i < n; i++) {
        IAudioSessionControl ctl;
        if (en.GetSession(i, out ctl) != 0 || ctl == null) continue;
        IAudioSessionControl2 c2 = ctl as IAudioSessionControl2;
        if (c2 == null) continue;
        int state;
        if (c2.GetState(out state) != 0 || state != 1) continue; // Active
        if (c2.IsSystemSoundsSession() == 0) continue; // S_OK (0) => system sounds
        uint pid;
        if (c2.GetProcessId(out pid) != 0) continue;
        string name = ProcName(pid);
        if (!string.IsNullOrEmpty(name)) acc.Add(name + "\t" + tag);
      }
    } catch {}
  }

  public static string[] Listar() {
    List<string> acc = new List<string>();
    try {
      IMMDeviceEnumerator enumer = (IMMDeviceEnumerator)new MMDeviceEnumeratorCom();
      IMMDeviceCollection col;
      if (enumer.EnumAudioEndpoints(eAll, DEVICE_STATE_ACTIVE, out col) == 0 && col != null) {
        int n;
        col.GetCount(out n);
        for (int i = 0; i < n; i++) {
          IMMDevice d;
          if (col.Item(i, out d) != 0 || d == null) continue;
          // A device can be capture or render; try both session managers via Activate.
          AddActive(d, eRender, acc);
          AddActive(d, eCapture, acc);
        }
      }
      // Default endpoints (covers some devices the collection walk can miss).
      for (int flow = 0; flow <= 1; flow++) {
        for (int role = 0; role <= 2; role++) {
          try {
            IMMDevice d;
            if (enumer.GetDefaultAudioEndpoint(flow, role, out d) == 0 && d != null)
              AddActive(d, flow, acc);
          } catch {}
        }
      }
    } catch {}
    return acc.ToArray();
  }
}
"@
  $audioOk = $true
} catch {
  $audioOk = $false
}

function Get-Ventanas {
  $rows = @()
  try {
    Get-Process | Where-Object { $_.MainWindowTitle } | ForEach-Object {
      $rows += [pscustomobject]@{ app = [string]$_.ProcessName; titulo = [string]$_.MainWindowTitle }
    }
  } catch {}
  return @($rows)
}

function Get-Audio {
  $cap = New-Object System.Collections.Generic.List[string]
  $rec = New-Object System.Collections.Generic.List[string]
  if (-not $audioOk) { return @{ captura = @(); reproduccion = @() } }
  try {
    foreach ($line in [LazoAudio]::Listar()) {
      if (-not $line) { continue }
      $p = $line.Split("`t")
      if ($p.Length -lt 2) { continue }
      if ($p[1] -eq 'c') { [void]$cap.Add($p[0]) }
      else { [void]$rec.Add($p[0]) }
    }
  } catch {}
  return @{ captura = @($cap | Select-Object -Unique); reproduccion = @($rec | Select-Object -Unique) }
}

while ($true) {
  if ($Parent -and -not (Get-Process -Id $Parent -ErrorAction SilentlyContinue)) { exit 0 }
  $ventanas = Get-Ventanas
  $audio = Get-Audio
  $obj = [pscustomobject]@{
    ventanas = @($ventanas)
    captura = @($audio.captura)
    reproduccion = @($audio.reproduccion)
  }
  $json = ConvertTo-Json -Compress -InputObject $obj -Depth 4
  [Console]::Out.WriteLine($json)
  [Console]::Out.Flush()
  Start-Sleep -Milliseconds $Ms
}
