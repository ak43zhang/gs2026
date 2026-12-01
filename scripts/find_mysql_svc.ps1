Get-CimInstance Win32_Service | Where-Object { $_.Name -like "*mysql*" } | Select-Object Name, State, PathName | Format-List
