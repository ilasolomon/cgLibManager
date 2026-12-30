@echo off
rem Starts cgLib Manager on Windows, without a black window. Options are passed on; see Read me.txt
if not exist "%~dp0app\start.pyw" (echo The program files are missing. Extract the whole zip file first, then start it from the extracted folder. & pause & exit /b 1)
if exist "%~dp0python\pythonw.exe" (start "" "%~dp0python\pythonw.exe" "%~dp0app\start.pyw" %* & exit /b)
where pyw >nul 2>nul && (start "" pyw -3 "%~dp0app\start.pyw" %* & exit /b)
where pythonw >nul 2>nul && (start "" pythonw "%~dp0app\start.pyw" %* & exit /b)
echo Python was not found. Install Python 3.9 or newer from python.org, then try again.
pause
