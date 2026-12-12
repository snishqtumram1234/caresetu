from fastapi import FastAPI

app = FastAPI(title="CareSetu")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
