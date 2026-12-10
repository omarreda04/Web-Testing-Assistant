running website 
python -m uvicorn backend.main:app --reload --reload-dir backend

running test website v1
python practice_site/serve.py v1  

running test website v2
python practice_site/serve.py v2

start from an empty assistant (deletes all scans, plans, code, versions, runs, logs; asks first)
python reset_storage.py

same, but keep a copy in storage_backup_<date-time>/ instead of deleting
python reset_storage.py --backup
