
frozenfiah@192 云枢智学 % make api
cd backend && uv run uvicorn app.entry.main:create_app --factory --host 127.0.0.1 --port 8000 --reload --no-proxy-headers
INFO:     Will watch for changes in these directories: ['/Users/frozenfiah/Desktop/ACER/Agent_Learning/ClaudeCode 2026-10-28/云枢智学/backend']
INFO:     Uvicorn running on http://127.0.0.1:8000 (Press CTRL+C to quit)
INFO:     Started reloader process [8966] using WatchFiles
INFO:     Started server process [8968]
INFO:     Waiting for application startup.
INFO:     Application startup complete.
INFO:     127.0.0.1:50816 - "GET /api/v1/admin/auth/session HTTP/1.1" 200 OK
request_failed request_id=8049c47f1b9c4b4baa31cccd93f878f5 type=OperationalError
INFO:     127.0.0.1:50818 - "GET /api/v1/admin/routes?deleted=false&keyword=&page_size=12&page=1 HTTP/1.1" 500 Internal Server Error
INFO:     127.0.0.1:50820 - "GET /api/v1/platform/settings HTTP/1.1" 200 OK
INFO:     127.0.0.1:50819 - "GET /api/v1/admin/route-options HTTP/1.1" 200 OK
INFO:     127.0.0.1:50823 - "GET /api/v1/platform/files/1 HTTP/1.1" 200 OK
INFO:     127.0.0.1:50824 - "GET /api/v1/platform/files/2 HTTP/1.1" 200 OK
INFO:     127.0.0.1:52789 - "GET /api/v1/admin/auth/session HTTP/1.1" 200 OK
INFO:     127.0.0.1:52792 - "GET /api/v1/platform/settings HTTP/1.1" 200 OK
request_failed request_id=aad3cf8507f9459aa2103194562ac370 type=OperationalError
INFO:     127.0.0.1:52790 - "GET /api/v1/admin/routes?deleted=false&keyword=&page_size=12&page=1 HTTP/1.1" 500 Internal Server Error
INFO:     127.0.0.1:52793 - "GET /api/v1/platform/files/1 HTTP/1.1" 200 OK
INFO:     127.0.0.1:52794 - "GET /api/v1/platform/files/2 HTTP/1.1" 200 OK
INFO:     127.0.0.1:52791 - "GET /api/v1/admin/route-options HTTP/1.1" 200 OK

