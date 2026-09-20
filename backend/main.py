from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from routes import auth_routes
from routes import interview_routes
from routes import profile_routes
from routes import resume_routes



from db.database import engine
from db.models import Base


app = FastAPI()

# 🔥 CORS FIX
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # development ke liye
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