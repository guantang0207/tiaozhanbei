import uvicorn
from threading import Thread

from app.worker import run_forever


if __name__ == "__main__":
    worker = Thread(target=run_forever, name="algorithm-worker", daemon=True)
    worker.start()
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=False)
