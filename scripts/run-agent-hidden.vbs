Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
root = fso.GetParentFolderName(scriptDir)
bat = root & "\scripts\start-login-agent.bat"
log = sh.ExpandEnvironmentStrings("%TEMP%\automedia-agent.log")
cmd = "cmd /c ""cd /d """ & root & """ && call """ & bat & """ >> """ & log & """ 2>&1"""
sh.Run cmd, 7, False
