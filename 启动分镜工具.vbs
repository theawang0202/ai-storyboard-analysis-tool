Set shell = CreateObject("WScript.Shell")
projectDir = "D:\AIproduct\AIPM_PROJECT_03_v2"
launcher = projectDir & "\start_storyboard_tool.py"
pythonw = "C:\Users\wangx\AppData\Local\Programs\Python\Python312\pythonw.exe"
shell.Run Chr(34) & pythonw & Chr(34) & " " & Chr(34) & launcher & Chr(34), 0, False
