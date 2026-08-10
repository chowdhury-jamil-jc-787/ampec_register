from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
import httpx

app = FastAPI(
    title="Ampec Register API",
    description="Backend API for the Ampec Register Time & Guest Monitoring System",
    version="1.0.0",
)


# CORS configuration
# For initial development/testing only.
# Later, replace "*" with your actual Flutter/Web domains.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
async def root():
    return {
        "success": True,
        "project": "Ampec Register",
        "message": "Ampec Register API is running successfully",
        "version": "1.0.0",
    }


@app.get("/health")
async def health():
    return {
        "success": True,
        "status": "healthy",
        "service": "ampec-register-api",
    }


@app.get("/api/test")
async def api_test():
    return {
        "success": True,
        "message": "Ampec Register FastAPI backend is working correctly",
    }



@app.get("/api/package-test")
async def package_test():
    return {
        "success": True,
        "package": "httpx",
        "version": httpx.__version__,
        "message": "New Python package is installed and working",
    }