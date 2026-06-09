@echo off
echo ================================
echo   AI Project Manager
echo ================================
echo.
echo Make sure .env has LINEAR_API_KEY and LINEAR_TEAM_ID set.
echo.
wsl -e bash -c "cd /mnt/c/Users/PC/Desktop/Projects/linear_AI_Project && source .venv/bin/activate && echo Starting server at http://localhost:8000 && uvicorn main:app --host 0.0.0.0 --port 8000"
pause