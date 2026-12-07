from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from routes import auth_routes
from routes import interview_routes
from routes import profile_routes
from routes import resume_routes

from core.config import ALLOWED_ORIGINS
from db.database import engine
from db.models import Base


app = FastAPI()

# Phase 0: CORS now uses an explicit allow-list from ALLOWED_ORIGINS (env
# var), instead of a wildcard combined with allow_credentials=True — that
# combination is both spec-invalid and unsafe (any site could make
# credentialed requests against this API).
if not ALLOWED_ORIGINS:
    raise RuntimeError(
        "ALLOWED_ORIGINS is empty. Set it in your .env, e.g. "
        "ALLOWED_ORIGINS=http://localhost:3000"
    )

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

Base.metadata.create_all(bind=engine)

app.include_router(auth_routes.router)
app.include_router(interview_routes.router)
app.include_router(profile_routes.router)
app.include_router(resume_routes.router)


@app.get("/")
def home():
    return {"message": "PlacementSuite AI backend running"}