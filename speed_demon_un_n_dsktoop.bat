@echo off
echo Starting MainFile.bat
echo Current directory: %CD%

:: Call another file with arguments
@echo off
call python "%~dp0\proxy.py" 
:: call python "%~dp0\llama_desktop.py" "%CD%" "data"
call python "%~dp0\llama_desktop.py"
@echo off
call "%~dp0\context_king.bat"
