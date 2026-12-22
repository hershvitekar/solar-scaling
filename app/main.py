from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy.orm import Session

from . import config
from .database import get_db, init_db
from .providers import Provider, ProviderError, get_provider
from .schemas import EstimateRequest, EstimateResponse
from .services.pipeline import EstimateError, run_estimate

init_db()

app = FastAPI(title="Solar Rooftop Pre-Screening API", version="1.1.0")


def provider_dependency() -> Provider:
    try:
        return get_provider()
    except ProviderError as e:
        raise HTTPException(status_code=503, detail=str(e))


@app.post("/estimate", response_model=EstimateResponse)
def estimate_solar(request: EstimateRequest, db: Session = Depends(get_db),
                   provider: Provider = Depends(provider_dependency)):
    try:
        return run_estimate(request, db, provider)
    except EstimateError as e:
        raise HTTPException(status_code=e.status_code, detail=e.detail)


@app.get("/")
def health_check():
    return {"status": "healthy", "service": "Solar Scaling API", "provider": config.SOLAR_PROVIDER}
