Option Explicit
Dim shell, files, folder, command, result, selector, osVersion
Set shell = CreateObject("WScript.Shell")
Set files = CreateObject("Scripting.FileSystemObject")
folder = files.GetParentFolderName(WScript.ScriptFullName)
selector = "-3"
On Error Resume Next
osVersion = shell.RegRead("HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion\CurrentVersion")
If Err.Number <> 0 Then
    MsgBox "Windows surumu okunamadi. start.cmd ile Python surumunu kontrol edin.", 16, "XRAS Windows Player"
    WScript.Quit 1
End If
On Error GoTo 0
If osVersion = "6.1" Then selector = "-3.8"
command = "pyw " & selector & " " & Chr(34) & folder & "\player.py" & Chr(34)
On Error Resume Next
result = shell.Run(command, 0, False)
If Err.Number <> 0 Then
    MsgBox "XRAS Player baslatilamadi. Windows 7 icin Python 3.8 ve Windows Python Launcher gerekir. Windows 10/11 icin mevcut Python kurulumunu kontrol edin. Gelistirme: start.cmd.", 16, "XRAS Windows Player"
End If
