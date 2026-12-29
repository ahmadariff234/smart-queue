# Smart Queue System with AI Seat Detection

A clinic queue prototype for Kolej Vokasional Setapak. Visitors register on a phone, track their ticket and enable sound for call alerts. Staff manage the queue from a separate dashboard. The camera module uses OpenCV and the supplied YOLO weights to estimate available seating.

## Run locally on Windows

From the repository root in Command Prompt, run

```bat
python -m venv .venv
.venv\Scripts\activate
cd WEBSITE
python -m pip install -r requirements.txt
python app.py --local-only
```

Choose an admin password at first launch. Open [registration](http://127.0.0.1:5000/), [admin](http://127.0.0.1:5000/admin/home) (username `admin`) and [TV display](http://127.0.0.1:5000/public-display). Register a fictional visitor, allow sound, then call the next ticket and check both displays.

Keep best.pt one level above WEBSITE. Give the app camera access and check seat counts against the room. Occlusion may affect estimates.

## Optional features

Copy WEBSITE/.env.telegram.example to WEBSITE/.env.telegram and enter your own bot token and chat ID locally. Restart the server. Leave the file absent to disable notifications.

Local mode does not expose a phone-accessible public URL. The optional Windows tunnel requires cloudflared.exe in WEBSITE and running without --local-only. Test locally with dummy information before enabling sharing. The database, credentials, tunnel binary and generated registration links are excluded.
