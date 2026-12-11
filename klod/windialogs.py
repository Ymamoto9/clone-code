# -*- coding: utf-8 -*-
"""Системные диалоги Windows поверх окна Clone Code, с Unicode-путями."""
import os
import subprocess


def _run(script):
    prefix = ("[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false);"
              "$OutputEncoding = New-Object System.Text.UTF8Encoding($false);")
    r = subprocess.run(
        ["powershell", "-NoProfile", "-STA", "-Command", prefix + script],
        capture_output=True, encoding="utf-8", errors="replace", timeout=1200,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    if r.returncode:
        detail = (r.stderr or r.stdout or "неизвестная ошибка").strip().splitlines()
        raise RuntimeError("Windows не смог открыть диалог: " + (detail[-1] if detail else "ошибка"))
    return [line.strip() for line in (r.stdout or "").splitlines() if line.strip()]


def _owner():
    return ("$owner = New-Object System.Windows.Forms.Form;"
            "$owner.Text = 'Clone Code';"
            "$owner.StartPosition = 'CenterScreen';"
            "$owner.Width = 320; $owner.Height = 90;"
            "$owner.FormBorderStyle = 'FixedToolWindow';"
            "$owner.ShowInTaskbar = $false; $owner.TopMost = $true; $owner.Opacity = 0.01;"
            "$owner.Show(); $owner.Activate();")


def pick_folder(start=""):
    initial = str(start or "").replace("'", "''")
    script = ("Add-Type -AssemblyName System.Windows.Forms;" + _owner() +
              "$d = New-Object System.Windows.Forms.FolderBrowserDialog;"
              "$d.Description = 'Clone Code — выбери папку';"
              "$d.ShowNewFolderButton = $true;" +
              ("$d.SelectedPath = '%s';" % initial if initial and os.path.isdir(start) else "") +
              "try { if ($d.ShowDialog($owner) -eq 'OK') { Write-Output $d.SelectedPath } }"
              "finally { $owner.Dispose() }")
    lines = _run(script)
    return lines[-1] if lines and os.path.isdir(lines[-1]) else ""


def pick_files(start=""):
    initial = str(start or "").replace("'", "''")
    script = ("Add-Type -AssemblyName System.Windows.Forms;" + _owner() +
              "$d = New-Object System.Windows.Forms.OpenFileDialog;"
              "$d.Multiselect = $true; $d.RestoreDirectory = $true;"
              "$d.Filter = 'Фото и видео|*.jpg;*.jpeg;*.png;*.webp;*.bmp;*.tif;*.tiff;*.mp4;*.mov;*.webm;*.m4v|Все файлы|*.*';" +
              ("$d.InitialDirectory = '%s';" % initial if initial and os.path.isdir(start) else "") +
              "try { if ($d.ShowDialog($owner) -eq 'OK') { $d.FileNames | Write-Output } }"
              "finally { $owner.Dispose() }")
    return [line for line in _run(script) if os.path.isfile(line)]
