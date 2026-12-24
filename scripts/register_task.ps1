# Starts the pipeline every 30 minutes while you are logged in. Run once from the project folder.
$root = Split-Path $PSScriptRoot -Parent
$action = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c `"`"$root\run_background.bat`"`"" -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(2) -RepetitionInterval (New-TimeSpan -Minutes 30)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 8) -AllowStartIfOnBatteries
Register-ScheduledTask -TaskName "TirvenamShorts" -Action $action -Trigger $trigger -Settings $settings -Force
