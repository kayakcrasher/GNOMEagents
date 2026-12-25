import os
import secrets
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException

from app.database import add_lead, get_leads, initialize_database
from app.leadkeeper import process_lead
from app.leads import Lead, LeadCreate, LeadkeeperResult

VERSION = "0.3.0"


@asynccontextmanager
async def lifespan(app: FastAPI):
    initialize_database()
    yield


app = FastAPI(
    title="GNOME Agents",
    description="Small helpers. Big business.",
    version=VERSION,
    lifespan=lifespan,
)


def require_api_key(
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
) -> None:
    """Protect the lead endpoints when GNOME_AGENTS_API_KEY is set.

    Callers send the key as `X-API-Key: <key>` or
    `Authorization: Bearer <key>`. With no key configured the API is open,
    which is only meant for local development.
    """

    expected = os.environ.get("GNOME_AGENTS_API_KEY")

    if not expected:
        return

    supplied = x_api_key

    if not supplied and authorization:
        scheme, _, value = authorization.partition(" ")
        if scheme.lower() == "bearer":
            supplied = value.strip()

    if not supplied or not secrets.compare_digest(
        supplied.encode(),
        expected.encode(),
    ):
        raise HTTPException(
            status_code=401,
            detail="Missing or wrong API key",
            headers={"WWW-Authenticate": "Bearer"},
        )


@app.get("/")
def home():
    return {
        "name": "GNOME Agents",
        "agent": "Leadkeeper",
        "version": VERSION,
        "status": "awake",
    }


@app.get("/health")
def health():
    return {"status": "green"}


@app.post(
    "/leads",
    response_model=Lead,
    status_code=201,
    dependencies=[Depends(require_api_key)],
)
def create_lead(lead: LeadCreate):
    return add_lead(lead)


@app.get(
    "/leads",
    response_model=list[Lead],
    dependencies=[Depends(require_api_key)],
)
def list_leads():
    return get_leads()


@app.post(
    "/leadkeeper/process",
    response_model=LeadkeeperResult,
    dependencies=[Depends(require_api_key)],
)
def leadkeeper_process(
    lead: LeadCreate,
    collection_id: str | None = None,
):
    """Process a lead using GNOMEdata knowledge."""

    return process_lead(
        lead,
        collection_id=collection_id,
    )
