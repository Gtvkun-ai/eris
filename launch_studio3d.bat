@echo off
setlocal
set "GODOT=D:\Application\Godot_v4.7.2-stable_mono_win64\Godot_v4.7.2-stable_mono_win64_console.exe"
if not exist "%GODOT%" (
    echo [ERROR] Khong tim thay Godot tai: %GODOT%
    echo Hay mo project trong Godot Editor va chay scene res://src/studio/Studio3D.tscn
    pause
    exit /b 1
)
echo [Studio3D] Dang khoi chay Eris 3D Philosophy Studio...
"%GODOT%" --path "%~dp0." "res://src/studio/Studio3D.tscn"
endlocal
