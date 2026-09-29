import uuid
from fastapi import FastAPI, Request
from app.api.routes.health import router as health_router
from app.core.error_handlers import register_error_handlers

app = FastAPI(
    title="GoCars API",
    description="Mobility and car rental platform",
    version="1.0.0"
)


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    req_id = request.headers.get("X-Request-ID", f"req_{uuid.uuid4().hex[:8]}")
    request.state.request_id = req_id
    response = await call_next(request)
    response.headers["X-Request-ID"] = req_id
    return response


# Register centralized exception handlers
register_error_handlers(app)

app.include_router(health_router)


@app.get("/")
def root():
    return {"message": "Welcome to GoCars API"}