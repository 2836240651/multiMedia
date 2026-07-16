Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")

If WScript.Arguments.Count < 1 Then
  WScript.Quit 1
End If

url = WScript.Arguments(0)
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
root = fso.GetParentFolderName(scriptDir)
bat = root & "\scripts\start-login-agent.bat"
urlFile = sh.ExpandEnvironmentStrings("%TEMP%\automedia-agent-open.url")
logFile = sh.ExpandEnvironmentStrings("%TEMP%\automedia-agent.log")

' 写入文件，避免 cmd 解析 %2F / %3A
Set out = fso.CreateTextFile(urlFile, True)
out.Write url
out.Close

sh.CurrentDirectory = root
cmd = "cmd /c (call """ & bat & """ --open-file """ & urlFile & """) >> """ & logFile & """ 2>&1"
sh.Run cmd, 1, False
