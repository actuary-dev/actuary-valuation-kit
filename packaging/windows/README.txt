AVK Valuation Studio for Windows

Needs 64-bit Windows 10 or 11 and about 1.5 GB of free disk space while installing.
No administrator rights, Python or internet connection are needed.

INSTALL
1. Extract the whole zip file to a folder.
2. Open Install.cmd in that folder. Windows may warn that the publisher is unknown,
   because this package is not signed yet. Your IT team can check the SHA-256 of the zip
   file against the one published with it.
3. Open "AVK Valuation Studio" from the Start menu. The Studio opens in your browser, and
   a small window shows its address and a Quit button.

TRY IT
On Workspaces, choose "New demo book" and Generate. The data is invented. The first
valuation of each product prepares its formulas and can take a few minutes. Later ones
start at once.

WHERE YOUR WORK IS
Workspaces, runs and workbooks are kept in the folder avk-studio in your user folder.
Installing, upgrading, going back and removing never change it. The Studio answers only on
this computer.

UPGRADE
Quit the Studio, then open Install.cmd from the new package. If the new version does not
pass its checks, the one you have stays active.

GO BACK TO THE VERSION BEFORE
Quit the Studio, then run this in PowerShell:
  powershell -ExecutionPolicy Bypass -File "$env:LOCALAPPDATA\Programs\AVK Valuation Studio\rollback.ps1"

REMOVE
Windows Settings, Apps, Installed apps, AVK Valuation Studio, Uninstall. Your work stays.

IF SOMETHING FAILS
Send the message you saw, the file install.log from
%LOCALAPPDATA%\Programs\AVK Valuation Studio, and the newest file in avk-studio\logs.
Look through the log first. Do not send policy data or assumption tables.
