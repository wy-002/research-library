Option Explicit
Dim sh, app, fso
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
app = fso.GetParentFolderName(fso.GetParentFolderName(WScript.ScriptFullName))
sh.CurrentDirectory = app
sh.Run "cmd /c conda run --no-capture-output -n research-library python -B -X utf8 server.py --open", 0, False
