@echo off
rem The avk command of the installed package, for example: avk.cmd --help
"%~dp0python\python.exe" -I -X utf8 -c "import sys; from avk.cli import main; sys.exit(main())" %*
